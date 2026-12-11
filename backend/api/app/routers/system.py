"""Auditoria, configurações, notebooks e visão geral."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

from croniter import croniter

from lakecore.conventions import normalize_cron
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from lakecore import audit, runtime
from lakecore.config import get_settings
from lakecore.models import (AuditEvent, ConfigVersion, Connector, ConnectorRun, Credential, Dashboard, NotebookJob,
                             QueryHistory, Setting, Storage, Table, User, Vault)
from lakecore.permissions import Principal
from lakecore.security import create_access_token

from ..deps import current_principal, get_db, require, save_version

router = APIRouter(prefix="/api", tags=["system"])


# ----------------------------------------------------------------------------- auditoria
def _audit_query(category, username, action, q, since, until):
    stmt = select(AuditEvent)
    if category:
        stmt = stmt.where(AuditEvent.category == category)
    if username:
        stmt = stmt.where(AuditEvent.username.ilike(f"%{username}%"))
    if action:
        stmt = stmt.where(AuditEvent.action.ilike(f"%{action}%"))
    if q:
        stmt = stmt.where(AuditEvent.object_name.ilike(f"%{q}%"))
    if since:
        stmt = stmt.where(AuditEvent.ts >= since)
    if until:
        stmt = stmt.where(AuditEvent.ts <= until)
    return stmt


def ev_out(e: AuditEvent) -> dict:
    return {"id": e.id, "ts": e.ts, "username": e.username, "groups": e.groups, "ip": e.ip, "category": e.category,
            "action": e.action, "object_type": e.object_type, "object_name": e.object_name, "result": e.result,
            "detail": e.detail, "hash": e.hash[:12]}


@router.get("/audit")
def list_audit(category: str | None = None, username: str | None = None, action: str | None = None,
               q: str | None = None, since: datetime | None = None, until: datetime | None = None,
               limit: int = 200, offset: int = 0, db: Session = Depends(get_db), p: Principal = Depends(require("audit_read"))):
    stmt = _audit_query(category, username, action, q, since, until)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar()
    rows = db.execute(stmt.order_by(desc(AuditEvent.id)).limit(min(limit, 1000)).offset(offset)).scalars()
    return {"total": total, "events": [ev_out(e) for e in rows]}


@router.get("/audit/export")
def export_audit(category: str | None = None, username: str | None = None, action: str | None = None,
                 q: str | None = None, since: datetime | None = None, until: datetime | None = None,
                 db: Session = Depends(get_db), p: Principal = Depends(require("audit_read"))):
    stmt = _audit_query(category, username, action, q, since, until).order_by(AuditEvent.id).limit(200000)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["id", "ts", "username", "ip", "category", "action", "object_type", "object_name", "result", "hash"])
    for e in db.execute(stmt).scalars():
        w.writerow([e.id, e.ts.isoformat(), e.username, e.ip, e.category, e.action, e.object_type, e.object_name, e.result, e.hash])
    audit.record(db, category="export", action="audit_export", username=p.username, ip=p.ip)
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=auditoria.csv"})


@router.get("/audit/verify")
def verify_audit(db: Session = Depends(get_db), p: Principal = Depends(require("audit_read"))):
    res = audit.verify_chain(db)
    audit.record(db, category="governance", action="audit_chain_verified", username=p.username,
                 result="success" if res["ok"] else "error", detail=res)
    return res


@router.get("/audit/reports/{name}")
def audit_report(name: str, days: int = 30, db: Session = Depends(get_db), _: Principal = Depends(require("audit_read"))):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    if name == "logins":
        q = (select(AuditEvent.username, AuditEvent.action, func.count()).where(AuditEvent.category == "access",
             AuditEvent.ts >= since).group_by(AuditEvent.username, AuditEvent.action).order_by(desc(func.count())))
        return [{"username": u, "action": a, "count": c} for u, a, c in db.execute(q)]
    if name == "off_hours":
        rows = db.execute(select(AuditEvent).where(AuditEvent.category == "data", AuditEvent.ts >= since)
                          .order_by(desc(AuditEvent.id)).limit(5000)).scalars()
        return [ev_out(e) for e in rows if e.ts.astimezone().hour < 7 or e.ts.astimezone().hour >= 20][:500]
    if name == "exports":
        rows = db.execute(select(AuditEvent).where(AuditEvent.category == "export", AuditEvent.ts >= since)
                          .order_by(desc(AuditEvent.id)).limit(500)).scalars()
        return [ev_out(e) for e in rows]
    if name == "denied":
        rows = db.execute(select(AuditEvent).where(AuditEvent.result == "denied", AuditEvent.ts >= since)
                          .order_by(desc(AuditEvent.id)).limit(500)).scalars()
        return [ev_out(e) for e in rows]
    raise HTTPException(404, "relatório desconhecido")


# ----------------------------------------------------------------------------- configurações
SECTIONS = {"security", "oidc", "notifications", "cluster", "retention", "network", "appearance"}


def _validate_setting(key: str, value: dict) -> dict:
    """Confere os valores antes de salvar: um endereço ou host errado pode tirar a plataforma do ar."""
    from urllib.parse import urlsplit
    v = dict(value)
    if key == "network":
        for f in ("public_url", "jupyterhub_url"):
            url = str(v.get(f) or "").strip().rstrip("/")
            if url:
                parts = urlsplit(url)
                if parts.scheme not in ("http", "https") or not parts.hostname:
                    raise HTTPException(400, f"{f}: use um endereço completo, ex.: https://lakehouse.empresa.com.br")
                if parts.path not in ("", "/") or parts.query or parts.fragment:
                    raise HTTPException(400, f"{f}: informe só o endereço, sem caminho (a plataforma fica na raiz)")
            v[f] = url
        hosts = v.get("allowed_hosts") or []
        if isinstance(hosts, str):
            hosts = [h for h in hosts.replace(",", "\n").splitlines()]
        clean = []
        for h in hosts:
            h = str(h).strip().lower()
            if not h:
                continue
            if any(c in h for c in "/ @") or len(h) > 255:
                raise HTTPException(400, f"host inválido: {h} (use só o nome, ex.: lakehouse.empresa.com.br)")
            clean.append(h)
        v["allowed_hosts"] = clean
        v["trusted_proxies"] = max(0, min(int(v.get("trusted_proxies") or 0), 5))
        if v.get("force_https") and not str(v.get("public_url", "")).startswith("https://"):
            raise HTTPException(400, "para forçar HTTPS, o endereço público precisa começar com https://")
        if v.get("hsts") and not v.get("force_https"):
            raise HTTPException(400, "HSTS só pode ser ligado junto com 'forçar HTTPS'")
    if key == "security":
        ints = {"session_minutes": (5, 720), "max_session_hours": (1, 168), "idle_minutes": (0, 480),
                "max_failed_logins": (3, 20), "lockout_minutes": (1, 1440), "login_attempts_per_ip": (0, 1000),
                "password_min_length": (8, 64), "password_expiry_days": (0, 730)}
        for f, (lo, hi) in ints.items():
            if f in v and v[f] is not None:
                n = int(v[f])
                if not lo <= n <= hi:
                    raise HTTPException(400, f"{f}: use um valor entre {lo} e {hi}")
                v[f] = n
    if key == "appearance":
        v["platform_name"] = str(v.get("platform_name") or "Lakehouse").strip()[:40] or "Lakehouse"
        v["default_theme"] = str(v.get("default_theme") or "azul-claro")[:40]
    return v


@router.get("/settings")
def get_settings_all(db: Session = Depends(get_db), _: Principal = Depends(require("manage_settings"))):
    out = {s.key: s.value for s in db.execute(select(Setting)).scalars()}
    # chaves criadas em versões novas aparecem com o valor padrão em bancos antigos
    for key, defaults in runtime._DEFAULTS.items():
        out[key] = {**defaults, **{k: v for k, v in (out.get(key) or {}).items() if v is not None}}
    return out


@router.put("/settings/{key}")
def put_setting(key: str, value: dict, db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    if key not in SECTIONS:
        raise HTTPException(400, "seção desconhecida")
    value = _validate_setting(key, value)
    s = db.get(Setting, key) or Setting(key=key)
    s.value, s.updated_by = value, p.username
    db.add(s)
    save_version(db, "setting", key, value, p.username)
    db.commit()
    runtime.invalidate(key)
    audit.record(db, category="config", action="settings_updated", username=p.username, ip=p.ip, object_type="setting",
                 object_name=key, detail=value)
    return {"ok": True, "value": value}


@router.get("/security/check")
def security_check(db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    from lakecore.security_check import run_checks
    out = run_checks(db)
    audit.record(db, category="config", action="security_check", username=p.username, ip=p.ip,
                 detail={"resumo": out["summary"]})
    return out


@router.get("/network/detect")
def network_detect(request: Request, p: Principal = Depends(require("manage_settings"))):
    """Mostra como o servidor está vendo esta requisição: ajuda a preencher o endereço e os proxies."""
    h = request.headers
    return {"host": h.get("host"), "scheme": request.url.scheme, "x_forwarded_for": h.get("x-forwarded-for"),
            "x_forwarded_proto": h.get("x-forwarded-proto"), "x_forwarded_host": h.get("x-forwarded-host"),
            "client_direct": request.client.host if request.client else None, "client_ip_used": p.ip,
            "public_url_in_use": runtime.public_url(), "jupyterhub_url_in_use": runtime.jupyterhub_url(),
            "env_public_url": get_settings().public_url}


@router.get("/config-versions")
def config_versions(object_type: str | None = None, object_id: str | None = None, db: Session = Depends(get_db),
                    _: Principal = Depends(require("manage_settings"))):
    q = select(ConfigVersion).order_by(desc(ConfigVersion.id)).limit(200)
    if object_type:
        q = q.where(ConfigVersion.object_type == object_type)
    if object_id:
        q = q.where(ConfigVersion.object_id == object_id)
    return [{"id": v.id, "object_type": v.object_type, "object_id": v.object_id, "snapshot": v.snapshot,
             "changed_by": v.changed_by, "changed_at": v.changed_at} for v in db.execute(q).scalars()]


@router.post("/config-versions/{vid}/revert")
def revert_setting(vid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    v = db.get(ConfigVersion, vid)
    if v is None or v.object_type != "setting":
        raise HTTPException(400, "só configurações gerais são revertidas aqui; conectores têm reversão própria")
    return put_setting(v.object_id, v.snapshot, db, p)


@router.get("/config/export")
def export_config(db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    """Exporta configuração para outro ambiente (dev → hml → prod). Nunca inclui segredos."""
    def strip(d):
        return {k: v for k, v in (d or {}).items() if not k.endswith("_enc")}
    data = {
        "exported_at": datetime.now(timezone.utc).isoformat(), "exported_by": p.username,
        "settings": {s.key: s.value for s in db.execute(select(Setting)).scalars()},
        "vaults": [{"name": v.name, "provider": v.provider, "config": strip(v.config)} for v in db.execute(select(Vault)).scalars()],
        "credentials": [{"name": c.name, "vault": c.vault.name, "secret_name": c.secret_name, "kind": c.kind,
                         "description": c.description} for c in db.execute(select(Credential)).scalars()],
        "storages": [{"name": s.name, "kind": s.kind, "config": s.config} for s in db.execute(select(Storage)).scalars()],
        "connectors": [{"name": c.name, "kind": c.kind, "template": c.template, "config": c.config,
                        "credential": c.credential.name if c.credential else None, "target_catalog": c.target_catalog,
                        "target_schema": c.target_schema, "table_prefix": c.table_prefix, "write_mode": c.write_mode,
                        "schedule_cron": c.schedule_cron} for c in db.execute(select(Connector)).scalars()],
    }
    audit.record(db, category="export", action="config_export", username=p.username, ip=p.ip)
    return data


@router.post("/config/import")
def import_config(data: dict, db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    """Importa conectores e credenciais (referências) de outro ambiente. Os segredos ficam no cofre de cada ambiente."""
    created = {"credentials": 0, "connectors": 0}
    vaults = {v.name: v for v in db.execute(select(Vault)).scalars()}
    for c in data.get("credentials", []):
        if db.execute(select(Credential).where(Credential.name == c["name"])).scalar():
            continue
        v = vaults.get(c["vault"])
        if v is None:
            continue
        db.add(Credential(name=c["name"], vault_id=v.id, secret_name=c["secret_name"], kind=c["kind"],
                          description=c.get("description"), created_by=p.username))
        created["credentials"] += 1
    db.flush()
    creds = {c.name: c for c in db.execute(select(Credential)).scalars()}
    for c in data.get("connectors", []):
        if db.execute(select(Connector).where(Connector.name == c["name"])).scalar():
            continue
        cred = creds.get(c.get("credential"))
        db.add(Connector(name=c["name"], kind=c["kind"], template=c.get("template"), config=c["config"],
                         credential_id=cred.id if cred else None, target_catalog=c["target_catalog"],
                         target_schema=c["target_schema"], table_prefix=c.get("table_prefix"),
                         write_mode=c.get("write_mode", "append"), schedule_cron=c.get("schedule_cron"),
                         enabled=False, created_by=p.username))
        created["connectors"] += 1
    db.commit()
    audit.record(db, category="config", action="config_import", username=p.username, ip=p.ip, detail=created)
    return {"ok": True, "created": created, "note": "conectores importados chegam desativados"}


# ----------------------------------------------------------------------------- notebooks
@router.get("/notebooks/session")
def notebook_session(p: Principal = Depends(require("notebooks"))):
    """URL do JupyterHub com token curto: o hub valida e abre o servidor do usuário embutido na tela.
    `hub_url` vai separado para a tela trocar "localhost" pelo nome que o navegador usou (acesso pela rede)."""
    token = create_access_token(p.username, p.profile, minutes=2, extra={"aud_hub": True, "typ": "hub"})
    hub = runtime.jupyterhub_url()
    return {"url": f"{hub}/hub/lake-login?token={token}&next=/hub/spawn", "hub_url": hub,
            "path": f"/hub/lake-login?token={token}&next=/hub/spawn",
            "configured": bool((runtime.setting("network").get("jupyterhub_url") or "").strip())}


def _hub_api(method: str, path: str):
    import httpx
    s = get_settings()
    base = (s.jupyterhub_internal_url or runtime.jupyterhub_url()).rstrip("/")
    headers = {"Authorization": f"token {s.hub_api_token}"} if s.hub_api_token else {}
    return httpx.request(method, f"{base}/hub/api{path}", headers=headers, timeout=10)


@router.get("/notebooks/status")
def notebook_status(p: Principal = Depends(require("notebooks"))):
    """Diagnóstico visto pelo servidor: o hub responde? o servidor de notebook desta pessoa está de pé?"""
    import httpx
    from urllib.parse import quote
    out: dict = {"hub": "fora_do_ar", "server": None, "can_restart": bool(get_settings().hub_api_token)}
    try:
        r = _hub_api("GET", "/")
        out["hub"] = "ok" if r.status_code < 500 else "erro"
        out["hub_version"] = (r.json() or {}).get("version") if r.status_code == 200 else None
    except httpx.HTTPError as e:
        out["detail"] = f"o JupyterHub não respondeu ({type(e).__name__}); confira se o serviço jupyterhub está rodando"
        return out
    if out["can_restart"]:
        try:
            r = _hub_api("GET", f"/users/{quote(p.username)}")
            if r.status_code == 404:
                out["server"] = "nunca_aberto"
            elif r.status_code == 200:
                srv = (r.json().get("servers") or {}).get("")
                out["server"] = "parado" if not srv else ("pronto" if srv.get("ready") else (srv.get("pending") or "subindo"))
                out["last_activity"] = r.json().get("last_activity")
        except httpx.HTTPError:
            pass
    return out


@router.post("/notebooks/restart")
def notebook_restart(p: Principal = Depends(require("notebooks")), db: Session = Depends(get_db)):
    """Para o servidor de notebook da pessoa (o próximo acesso sobe um novo). Os arquivos continuam."""
    import httpx
    from urllib.parse import quote
    if not get_settings().hub_api_token:
        raise HTTPException(400, "LAKE_HUB_API_TOKEN não configurado; rode ./iniciar.sh atualizar para gerá-lo")
    try:
        r = _hub_api("DELETE", f"/users/{quote(p.username)}/server")
    except httpx.HTTPError as e:
        raise HTTPException(502, f"o JupyterHub não respondeu: {type(e).__name__}")
    if r.status_code not in (202, 204, 400, 404):
        raise HTTPException(502, f"o JupyterHub recusou o reinício (HTTP {r.status_code}): {r.text[:200]}")
    audit.record(db, category="config", action="notebook_server_restart", username=p.username, ip=p.ip)
    return {"ok": True}


class NotebookJobIn(BaseModel):
    name: str
    path: str
    parameters: dict = {}
    schedule_cron: str | None = None
    enabled: bool = True


@router.get("/notebooks/jobs")
def list_jobs(db: Session = Depends(get_db), p: Principal = Depends(require("notebooks"))):
    q = select(NotebookJob).order_by(NotebookJob.name)
    if not p.is_admin:
        q = q.where(NotebookJob.owner == p.username)
    return [{"id": j.id, "name": j.name, "owner": j.owner, "path": j.path, "parameters": j.parameters,
             "schedule_cron": j.schedule_cron, "enabled": j.enabled, "last_run_at": j.last_run_at,
             "last_status": j.last_status} for j in db.execute(q).scalars()]


@router.post("/notebooks/jobs")
def save_job(body: NotebookJobIn, jid: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("notebooks"))):
    if body.schedule_cron:
        try:
            body.schedule_cron = normalize_cron(body.schedule_cron)  # aceita também o cron do Elastic (Quartz)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if body.schedule_cron and not croniter.is_valid(body.schedule_cron):
        raise HTTPException(400, "agenda inválida")
    j = db.get(NotebookJob, jid) if jid else NotebookJob(owner=p.username)
    if j is None or (j.owner != p.username and not p.is_admin):
        raise HTTPException(403)
    for k, v in body.model_dump().items():
        setattr(j, k, v)
    db.add(j)
    db.commit()
    audit.record(db, category="config", action="notebook_job_saved", username=p.username, object_name=j.name)
    return {"id": j.id}


@router.delete("/notebooks/jobs/{jid}")
def delete_job(jid: int, db: Session = Depends(get_db), p: Principal = Depends(require("notebooks"))):
    j = db.get(NotebookJob, jid)
    if j is None or (j.owner != p.username and not p.is_admin):
        raise HTTPException(403)
    db.delete(j)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- visão geral
@router.get("/overview")
def overview(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    day = datetime.now(timezone.utc) - timedelta(days=1)
    runs = list(db.execute(select(ConnectorRun).where(ConnectorRun.created_at >= day)).scalars())
    recent = db.execute(select(ConnectorRun, Connector.name).join(Connector).order_by(desc(ConnectorRun.id)).limit(8)).all()
    dayexpr = func.date_trunc("day", QueryHistory.created_at)
    by_day = db.execute(select(dayexpr, func.count())
                        .where(QueryHistory.created_at >= datetime.now(timezone.utc) - timedelta(days=14))
                        .group_by(dayexpr).order_by(dayexpr)).all() if db.bind.dialect.name == "postgresql" else []
    return {
        "tables": db.execute(select(func.count()).select_from(Table).where(Table.dropped.is_(False))).scalar(),
        "connectors": db.execute(select(func.count()).select_from(Connector)).scalar(),
        "connectors_enabled": db.execute(select(func.count()).select_from(Connector).where(Connector.enabled.is_(True))).scalar(),
        "users": db.execute(select(func.count()).select_from(User).where(User.is_active.is_(True))).scalar(),
        "dashboards": db.execute(select(func.count()).select_from(Dashboard)).scalar(),
        "runs_24h": len(runs), "failed_24h": sum(1 for r in runs if r.status == "failed"),
        "rows_24h": sum(r.rows or 0 for r in runs),
        "queries_by_day": [{"day": d.date().isoformat(), "count": c} for d, c in by_day],
        "recent_runs": [{"id": r.id, "connector": n, "status": r.status, "rows": r.rows, "created_at": r.created_at,
                         "finished_at": r.finished_at} for r, n in recent],
    }


# ----------------------------------------------------------------------------- desempenho e manutenção
@router.get("/performance/accelerator")
def accelerator_status(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore import accelerator
    from lakecore.spark import get_spark
    try:
        return accelerator.detect(get_spark(db, key=f"bench:{p.user_id}"))
    except Exception as e:  # noqa: BLE001
        return {"kind": "desconhecido", "enabled": False, "error": str(e)[:300]}


class BenchIn(BaseModel):
    sql: str
    repeats: int = 3
    catalog: str | None = None
    schema_: str | None = None


@router.post("/performance/benchmark")
def run_benchmark(body: BenchIn, db: Session = Depends(get_db), p: Principal = Depends(require("sql_read"))):
    from lakecore import accelerator
    from lakecore.permissions import PermissionDenied
    from lakecore.sqlgateway import GatewayError
    try:
        r = accelerator.benchmark(db, p, body.sql, repeats=body.repeats, default_catalog=body.catalog,
                                  default_schema=body.schema_)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    except GatewayError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"falha ao executar: {str(e)[:500]}")
    audit.record(db, category="data", action="benchmark", username=p.username, object_type="table",
                 object_name=", ".join(r.get("tables") or [])[:2000] or None,
                 detail={"speedup": r.get("speedup"), "accelerator": r["accelerator"].get("kind")})
    return r


class MaintenanceIn(BaseModel):
    targets: str = "*,-system.*"
    vacuum_hours: int = 168
    zorder: bool = True


@router.get("/performance/maintenance")
def maintenance_get(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore.systables import MAINTENANCE_DEFAULTS, maintenance_plan
    st = db.get(Setting, "maintenance")
    cfg = {**MAINTENANCE_DEFAULTS, **(st.value if st else {})}
    try:
        plan = maintenance_plan(db)
    except ValueError as e:
        plan, cfg["error"] = [], str(e)
    return {"config": cfg, "plan": [{"table": x["table"], "clustering": x["clustering"]} for x in plan]}


@router.put("/performance/maintenance")
def maintenance_put(body: MaintenanceIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    from lakecore.conventions import multi_target
    if body.vacuum_hours < 168:
        raise HTTPException(400, "VACUUM com menos de 168 horas (7 dias) pode quebrar leituras e a viagem no tempo")
    try:
        multi_target(["a.b.c"], body.targets, include_hidden=True)
    except ValueError as e:
        raise HTTPException(400, f"alvos: {e}")
    st = db.get(Setting, "maintenance") or Setting(key="maintenance")
    st.value = body.model_dump()
    db.add(st)
    db.commit()
    audit.record(db, category="config", action="maintenance_updated", username=p.username, detail=body.model_dump())
    return maintenance_get(db, p)
