"""Conectores de API e de bancos: cadastro pela tela, teste, execução, histórico e versões."""
from __future__ import annotations

import threading

from croniter import croniter

from lakecore.permissions import PermissionDenied
from lakecore.conventions import normalize_cron
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from lakecore import audit, catalog as cat_mod
from lakecore.config import get_settings
from lakecore.connectors import AUTH_TYPES, PAGINATION_TYPES, list_templates
from lakecore.connectors import runner
from lakecore.connectors.writer import WRITE_MODES
from lakecore.db import SessionLocal
from lakecore.ingest import control
from lakecore.ingest.config import DEFAULTS as EXECUTION_DEFAULTS, LIMITS as EXECUTION_LIMITS
from lakecore.ingest.config import execution, tool_key, validate as validate_execution
from lakecore.models import Connector, ConnectorRun, ConnectorState, ConnectorVersion, Credential
from lakecore.permissions import Principal
from lakecore.vault import read_credential

from ..deps import current_principal, get_db, require

router = APIRouter(prefix="/api/connectors", tags=["connectors"])


def conn_out(c: Connector, last_run: ConnectorRun | None = None) -> dict:
    return {"id": c.id, "name": c.name, "kind": c.kind, "template": c.template, "description": c.description,
            "config": c.config, "credential_id": c.credential_id,
            "credential_name": c.credential.name if c.credential else None,
            "target_catalog": c.target_catalog, "target_schema": c.target_schema, "table_prefix": c.table_prefix,
            "write_mode": c.write_mode, "schedule_cron": c.schedule_cron, "enabled": c.enabled, "version": c.version,
            "updated_at": c.updated_at, "created_by": c.created_by,
            "execution": execution(c), "tool": tool_key(c),
            "last_run": run_out(last_run) if last_run else None}


def run_out(r: ConnectorRun, with_log: bool = False, db: Session | None = None) -> dict:
    d = {"id": r.id, "connector_id": r.connector_id, "status": r.status, "trigger": r.trigger,
         "requested_by": r.requested_by, "created_at": r.created_at, "started_at": r.started_at,
         "finished_at": r.finished_at, "rows": r.rows, "pages": r.pages, "error": r.error, "stats": r.stats,
         "control": r.control, "attempt": r.attempt or 0, "not_before": r.not_before, "worker": r.worker,
         "heartbeat_at": r.heartbeat_at, "progress": r.progress or {}}
    if db is not None:
        d["actions"] = control.actions(db, r)
    if with_log:
        d["log"] = r.log
    return d


@router.get("/meta")
def meta(_: Principal = Depends(current_principal)):
    return {"auth_types": AUTH_TYPES, "pagination_types": PAGINATION_TYPES, "templates": list_templates(),
            "execution_defaults": EXECUTION_DEFAULTS,
            "execution_limits": {k: {"min": lo, "max": hi} for k, (lo, hi) in EXECUTION_LIMITS.items()},
            "write_modes": {"append": "Acrescentar", "merge": "Atualizar por chave (upsert)",
                            "snapshot": "Foto diária", "overwrite": "Substituir tudo"},
            "write_mode_help": WRITE_MODES}


@router.get("")
def list_connectors(kind: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    q = select(Connector).order_by(Connector.name)
    if kind:
        q = q.where(Connector.kind == kind)
    out = []
    for c in db.execute(q).scalars():
        last = db.execute(select(ConnectorRun).where(ConnectorRun.connector_id == c.id)
                          .order_by(desc(ConnectorRun.id)).limit(1)).scalar()
        out.append(conn_out(c, last))
    return out


class ConnectorIn(BaseModel):
    name: str
    kind: str = "http"
    template: str | None = None
    description: str | None = None
    config: dict
    credential_id: int | None = None
    target_catalog: str
    target_schema: str
    table_prefix: str | None = None
    write_mode: str = "append"
    schedule_cron: str | None = None
    enabled: bool = True


def _validate(db: Session, body: ConnectorIn, p: Principal) -> None:
    if body.kind not in {"http", "jdbc", "files", "events"}:
        raise HTTPException(400, "tipo deve ser http, jdbc, files ou events")
    if body.write_mode not in WRITE_MODES:
        raise HTTPException(400, "modo de escrita inválido")
    default_keys = body.config.get("merge_keys")
    streams = body.config.get("endpoints") if body.kind == "http" else body.config.get("tables")
    for st in streams or []:
        mode = st.get("write_mode") or body.write_mode
        if mode not in WRITE_MODES:
            raise HTTPException(400, f"{st.get('name')}: modo de escrita inválido")
        if mode == "merge" and not (st.get("merge_keys") or (default_keys if body.kind == "http" else None)):
            raise HTTPException(400, f"{st.get('name') or st.get('target_table')}: 'atualizar por chave' precisa das chaves")
    if body.schedule_cron:
        try:
            body.schedule_cron = normalize_cron(body.schedule_cron)  # aceita também o cron do Elastic (Quartz)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if body.schedule_cron and not croniter.is_valid(body.schedule_cron):
        raise HTTPException(400, "agenda (cron) inválida")
    try:
        cat_mod.norm_ident(body.target_catalog, "catálogo")
        cat_mod.norm_ident(body.target_schema, "schema")
    except cat_mod.CatalogError as e:
        raise HTTPException(400, str(e))
    if body.kind == "http":
        eps = body.config.get("endpoints") or []
        if not body.config.get("base_url") or not eps:
            raise HTTPException(400, "informe a URL base e ao menos um endpoint")
        for ep in eps:
            if not ep.get("name") or not ep.get("path"):
                raise HTTPException(400, "todo endpoint precisa de nome e caminho")
        if (body.config.get("auth") or {}).get("type", "none") not in AUTH_TYPES:
            raise HTTPException(400, "tipo de autenticação inválido")
    elif body.kind == "files":
        from lakecore import files as files_mod
        from lakecore.connectors.file_source import FILE_FORMATS
        if (body.config.get("format") or "json") not in FILE_FORMATS:
            raise HTTPException(400, "formato de arquivo inválido")
        if body.write_mode == "merge" and not body.config.get("merge_keys"):
            raise HTTPException(400, "'atualizar por chave' precisa das chaves")
        try:  # quem salva precisa poder ler a pasta (o conector depois lê como serviço)
            files_mod.resolve(db, p, body.config.get("source") or "")
        except (files_mod.FileError, PermissionDenied) as e:
            raise HTTPException(400, f"pasta de origem: {e}")
        if body.config.get("target_table"):
            try:
                cat_mod.norm_ident(body.config["target_table"], "tabela")
            except cat_mod.CatalogError as e:
                raise HTTPException(400, str(e))
    elif body.kind == "events":
        if not body.config.get("bootstrap_servers") or not body.config.get("topic"):
            raise HTTPException(400, "informe o servidor (bootstrap) e o tópico")
        if body.config.get("source_type", "kafka") not in {"kafka", "eventhubs"}:
            raise HTTPException(400, "origem de eventos: kafka ou eventhubs")
    else:
        if not body.config.get("engine") or not (body.config.get("host") or body.config.get("jdbc_url")):
            raise HTTPException(400, "informe o banco e o host")
    if body.credential_id:
        cred = db.get(Credential, body.credential_id)
        if cred is None:
            raise HTTPException(400, "credencial não existe")
        if cred.allowed_group_ids and not (set(cred.allowed_group_ids) & p.group_ids) and not p.is_admin:
            raise HTTPException(403, "seu grupo não pode usar esta credencial")


def _snapshot(c: Connector) -> dict:
    d = conn_out(c)
    d.pop("last_run", None)
    d.pop("updated_at", None)
    return d


@router.post("")
def create(body: ConnectorIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    _validate(db, body, p)
    if db.execute(select(Connector).where(Connector.name == body.name)).scalar():
        raise HTTPException(409, "já existe um conector com esse nome")
    c = Connector(**body.model_dump(), created_by=p.username)
    db.add(c)
    db.flush()
    db.add(ConnectorVersion(connector_id=c.id, version=1, snapshot=_snapshot(c), changed_by=p.username))
    db.commit()
    audit.record(db, category="connector", action="connector_created", username=p.username, ip=p.ip,
                 object_type="connector", object_name=c.name, detail={"kind": c.kind, "template": c.template})
    return conn_out(c)


@router.get("/{cid}")
def get(cid: int, db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    c = db.get(Connector, cid)
    if c is None:
        raise HTTPException(404)
    d = conn_out(c)
    d["state"] = [{"stream": s.stream, "watermark": s.watermark, "updated_at": s.updated_at}
                  for s in db.execute(select(ConnectorState).where(ConnectorState.connector_id == cid)).scalars()]
    return d


@router.put("/{cid}")
def update(cid: int, body: ConnectorIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    c = db.get(Connector, cid)
    if c is None:
        raise HTTPException(404)
    _validate(db, body, p)
    if "execution" not in (body.config or {}) and (c.config or {}).get("execution"):
        body.config = {**body.config, "execution": c.config["execution"]}  # aba Execução é salva à parte
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    c.version += 1
    db.add(ConnectorVersion(connector_id=c.id, version=c.version, snapshot=_snapshot(c), changed_by=p.username))
    db.commit()
    audit.record(db, category="connector", action="connector_updated", username=p.username, ip=p.ip,
                 object_type="connector", object_name=c.name, detail={"version": c.version})
    return conn_out(c)


@router.delete("/{cid}")
def delete(cid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    c = db.get(Connector, cid)
    if c is None:
        raise HTTPException(404)
    db.delete(c)
    db.commit()
    audit.record(db, category="connector", action="connector_deleted", username=p.username, object_type="connector", object_name=c.name)
    return {"ok": True}


@router.get("/{cid}/versions")
def versions(cid: int, db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    q = select(ConnectorVersion).where(ConnectorVersion.connector_id == cid).order_by(desc(ConnectorVersion.version))
    return [{"version": v.version, "changed_by": v.changed_by, "changed_at": v.changed_at, "snapshot": v.snapshot}
            for v in db.execute(q).scalars()]


@router.post("/{cid}/revert/{version}")
def revert(cid: int, version: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    c = db.get(Connector, cid)
    v = db.execute(select(ConnectorVersion).where(ConnectorVersion.connector_id == cid, ConnectorVersion.version == version)).scalar()
    if c is None or v is None:
        raise HTTPException(404)
    s = v.snapshot
    for k in ("description", "config", "credential_id", "target_catalog", "target_schema", "table_prefix", "write_mode",
              "schedule_cron", "enabled"):
        setattr(c, k, s.get(k))
    c.version += 1
    db.add(ConnectorVersion(connector_id=c.id, version=c.version, snapshot=_snapshot(c), changed_by=p.username))
    db.commit()
    audit.record(db, category="connector", action="connector_reverted", username=p.username, object_name=c.name,
                 detail={"to_version": version})
    return conn_out(c)


class TestIn(BaseModel):
    kind: str = "http"
    config: dict
    credential_id: int | None = None
    endpoint: str | None = None


@router.post("/test")
def test(body: TestIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    secret = {}
    if body.credential_id:
        cred = db.get(Credential, body.credential_id)
        if cred is None:
            raise HTTPException(400, "credencial não existe")
        try:
            secret = read_credential(db, cred)
        except Exception as e:
            return {"ok": False, "error": f"não foi possível ler a credencial no cofre: {e}"}
        audit.record(db, category="connector", action="secret_read", username=p.username, object_type="credential",
                     object_name=cred.name, detail={"purpose": "teste de conector"})
    try:
        if body.kind == "jdbc":
            return runner.test_jdbc(db, body.config, secret)
        if body.kind == "files":
            from lakecore import files as files_mod
            r = files_mod.resolve(db, p, body.config.get("source") or "")
            ents = [e for e in files_mod.list_dir(db, r, recursive=bool(body.config.get("recursive", True)), limit=2000)
                    if not e.is_dir]
            import fnmatch
            pat = body.config.get("pattern")
            if pat:
                ents = [e for e in ents if fnmatch.fnmatch(e.name.rsplit("/", 1)[-1], pat)]
            return {"ok": True, "files": len(ents), "sample": [{"name": e.name, "size": e.size} for e in ents[:20]],
                    "message": f"{len(ents)} arquivo(s) encontrados em {r.display}"}
        if body.kind == "events":
            return {"ok": True, "message": "configuração válida; a conexão com o tópico é verificada na primeira execução"}
        return runner.test_http(body.config, secret, body.endpoint)
    except Exception as e:
        return {"ok": False, "error": str(e)[:2000]}


def _inline(run_id: int) -> None:
    db = SessionLocal()
    try:
        runner.run_connector(db, run_id)
    finally:
        db.close()


class RunIn(BaseModel):
    full_refresh: bool = False  # ignora a marca d'água nesta execução (recarrega tudo da fonte)
    # quais endpoints executar, na sintaxe multi-alvo do Elastic: "hosts*,-hosts_antigos" (vazio = todos)
    streams: str | None = None


@router.post("/{cid}/run")
def run_now(cid: int, body: RunIn | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("run_connectors"))):
    c = db.get(Connector, cid)
    if c is None:
        raise HTTPException(404)
    full = bool(body and body.full_refresh)
    streams = (body.streams or "").strip() if body else ""
    if streams:
        from lakecore.conventions import multi_target
        names = [e.get("name") for e in (c.config.get("endpoints") or c.config.get("tables") or []) if e.get("name")]
        try:
            chosen = multi_target(names, streams, include_hidden=True)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not chosen:
            raise HTTPException(400, f"nenhum endpoint corresponde a '{streams}' (disponíveis: {', '.join(names)})")
    r = runner.queue_run(db, c, trigger="manual", requested_by=p.username, full_refresh=full, streams=streams or None)
    audit.record(db, category="connector", action="connector_run_requested", username=p.username,
                 object_type="connector", object_name=c.name, detail={"run_id": r.id, "full_refresh": full})
    if get_settings().inline_runner and r.status == "queued":
        threading.Thread(target=_inline, args=(r.id,), daemon=True).start()
    return run_out(r)


@router.get("/{cid}/runs")
def runs(cid: int, limit: int = 50, db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    q = select(ConnectorRun).where(ConnectorRun.connector_id == cid).order_by(desc(ConnectorRun.id)).limit(min(limit, 500))
    return [run_out(r, db=db) for r in db.execute(q).scalars()]


@router.get("/runs/{rid}")
def run_detail(rid: int, db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    r = db.get(ConnectorRun, rid)
    if r is None:
        raise HTTPException(404)
    return run_out(r, with_log=True, db=db)


@router.get("/runs/{rid}/streams")
def run_streams(rid: int, db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    """Checkpoint por endpoint: páginas salvas, bytes, registros extraídos e carregados, onde continua."""
    from lakecore.models import IngestPage, IngestStream
    from sqlalchemy import func
    out = []
    for s in db.execute(select(IngestStream).where(IngestStream.run_id == rid).order_by(IngestStream.id)).scalars():
        by_status = dict(db.execute(select(IngestPage.status, func.count()).where(
            IngestPage.run_id == rid, IngestPage.stream == s.stream).group_by(IngestPage.status)).all())
        out.append({"stream": s.stream, "table": s.table_name, "mode": s.mode, "status": s.status,
                    "extract_done": s.extract_done, "pages": s.pages, "records": s.records,
                    "raw_bytes": s.raw_bytes, "stored_bytes": s.stored_bytes, "loaded_records": s.loaded_records,
                    "watermark": s.watermark, "pages_by_status": by_status, "updated_at": s.updated_at})
    return out


ACTIONS = {"pause": "pausar", "continue": "continuar", "cancel": "cancelar", "resume": "retomar do checkpoint",
           "reprocess": "reprocessar das páginas salvas"}


@router.post("/runs/{rid}/{action}")
def run_action(rid: int, action: str, db: Session = Depends(get_db), p: Principal = Depends(require("run_connectors"))):
    r = db.get(ConnectorRun, rid)
    if r is None:
        raise HTTPException(404)
    if action not in ACTIONS:
        raise HTTPException(400, f"ação desconhecida: {action}")
    conn = db.get(Connector, r.connector_id)
    try:
        if action == "pause":
            out = control.pause(db, r)
        elif action == "continue":
            out = control.continue_(db, r)
        elif action == "cancel":
            out = control.cancel(db, r)
        elif action == "resume":
            out = control.resume(db, r)
        else:
            out = control.reprocess(db, r, p.username)
    except control.ControlError as e:
        raise HTTPException(409, str(e))
    audit.record(db, category="connector", action=f"connector_run_{action}", username=p.username, ip=p.ip,
                 object_type="connector", object_name=conn.name if conn else str(r.connector_id),
                 detail={"run_id": rid, "new_run_id": out.id if out.id != rid else None})
    if get_settings().inline_runner and out.status == "queued":
        threading.Thread(target=_inline, args=(out.id,), daemon=True).start()
    return run_out(out, db=db)


@router.put("/{cid}/execution")
def set_execution(cid: int, body: dict, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    """Aba Execução: memória/CPU do extrator, tamanho do lote, execuções simultâneas da ferramenta, retenção."""
    c = db.get(Connector, cid)
    if c is None:
        raise HTTPException(404)
    try:
        values = validate_execution(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    old = execution(c)
    keep = {k: v for k, v in ((c.config or {}).get("execution") or {}).items() if k not in EXECUTION_DEFAULTS}
    c.config = {**(c.config or {}), "execution": {**keep, **values}}
    c.version += 1
    db.add(ConnectorVersion(connector_id=c.id, version=c.version, snapshot=_snapshot(c), changed_by=p.username))
    db.commit()
    audit.record(db, category="connector", action="connector_execution_set", username=p.username, ip=p.ip,
                 object_type="connector", object_name=c.name,
                 detail={"from": {k: old[k] for k in values}, "to": values})
    return conn_out(c)


class StateIn(BaseModel):
    stream: str
    watermark: str | None = None


@router.put("/{cid}/state")
def set_state(cid: int, body: StateIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    """Ajusta a marca d'água de um endpoint (ex.: reprocessar desde uma data). Vazio = próxima execução traz tudo."""
    st = db.get(ConnectorState, (cid, body.stream)) or ConnectorState(connector_id=cid, stream=body.stream)
    old = st.watermark
    st.watermark = body.watermark or None
    db.add(st)
    db.commit()
    audit.record(db, category="connector", action="connector_watermark_set", username=p.username, object_name=str(cid),
                 detail={"stream": body.stream, "from": old, "to": st.watermark})
    return {"ok": True}


@router.post("/{cid}/reset-state")
def reset_state(cid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    for s in db.execute(select(ConnectorState).where(ConnectorState.connector_id == cid)).scalars():
        db.delete(s)
    db.commit()
    audit.record(db, category="connector", action="connector_state_reset", username=p.username, object_name=str(cid))
    return {"ok": True}


@router.get("/{cid}/files")
def ingested_files(cid: int, status: str | None = None, limit: int = 500, db: Session = Depends(get_db),
                   _: Principal = Depends(require("run_connectors"))):
    """Manifesto da ingestão de arquivos: o que já entrou, o que falhou (e quantas tentativas)."""
    from lakecore.models import IngestedFile
    q = select(IngestedFile).where(IngestedFile.connector_id == cid)
    if status:
        q = q.where(IngestedFile.status == status)
    rows = db.execute(q.order_by(desc(IngestedFile.id)).limit(min(limit, 5000))).scalars()
    return [{"path": f.path, "size": f.size, "status": f.status, "attempts": f.attempts, "error": f.error,
             "modified_at": f.modified_at, "ingested_at": f.ingested_at, "run_id": f.run_id} for f in rows]


@router.post("/{cid}/files/retry")
def retry_failed(cid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_connectors"))):
    """Zera as tentativas dos arquivos que falharam: entram de novo na próxima execução."""
    from lakecore.models import IngestedFile
    n = 0
    for f in db.execute(select(IngestedFile).where(IngestedFile.connector_id == cid, IngestedFile.status == "failed")).scalars():
        f.attempts, n = 0, n + 1
    db.commit()
    audit.record(db, category="connector", action="files_retry", username=p.username, detail={"connector_id": cid, "files": n})
    return {"files": n}
