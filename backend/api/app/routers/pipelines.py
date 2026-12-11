"""Pipelines declarativos: cadastro, validação, grafo, execução e histórico."""
from __future__ import annotations

import threading

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from lakecore import audit, catalog as cat_mod, pipelines
from lakecore.config import get_settings
from lakecore.conventions import normalize_cron
from lakecore.db import SessionLocal
from lakecore.models import Connector, Pipeline, PipelineRun, User
from lakecore.permissions import Principal

from ..deps import get_db, require, save_version

router = APIRouter(prefix="/api/pipelines", tags=["pipelines"])

EXAMPLE = """-- Pipeline declarativo: a plataforma descobre a ordem, roda só o que mudou e mede a qualidade.
-- Nomes sem catálogo usam o catálogo do pipeline; sem schema, o schema de destino.

CREATE STREAMING TABLE silver.eventos (
  CONSTRAINT host_preenchido EXPECT (host IS NOT NULL) ON VIOLATION DROP ROW
)
COMMENT 'eventos novos do bronze, sem host vazio'
AS SELECT * FROM STREAM(bronze_fonte.eventos);

CREATE MATERIALIZED VIEW gold.eventos_por_host (
  CONSTRAINT total_positivo EXPECT (total > 0)
)
AS SELECT host, count(*) AS total FROM silver.eventos GROUP BY host;
"""


def run_out(r: PipelineRun | None) -> dict | None:
    if r is None:
        return None
    return {"id": r.id, "status": r.status, "trigger": r.trigger, "requested_by": r.requested_by,
            "full_refresh": r.full_refresh, "only": r.only, "stats": r.stats or {}, "error": r.error, "log": r.log,
            "created_at": r.created_at, "started_at": r.started_at, "finished_at": r.finished_at}


def _last_run(db: Session, pid: int) -> PipelineRun | None:
    return db.execute(select(PipelineRun).where(PipelineRun.pipeline_id == pid)
                      .order_by(desc(PipelineRun.id)).limit(1)).scalar()


def pl_out(db: Session, pl: Pipeline) -> dict:
    owner = db.get(User, pl.owner_id) if pl.owner_id else None
    return {"id": pl.id, "name": pl.name, "description": pl.description, "catalog": pl.catalog,
            "target_schema": pl.target_schema, "definition": pl.definition, "schedule_cron": pl.schedule_cron,
            "trigger_connector_ids": pl.trigger_connector_ids or [], "quarantine": pl.quarantine, "enabled": pl.enabled,
            "owner": owner.username if owner else None, "version": pl.version, "updated_at": pl.updated_at,
            "last_run": run_out(_last_run(db, pl.id))}


@router.get("")
def list_pipelines(db: Session = Depends(get_db), _: Principal = Depends(require("sql_read"))):
    return [pl_out(db, p) for p in db.execute(select(Pipeline).order_by(Pipeline.name)).scalars()]


@router.get("/example")
def example(_: Principal = Depends(require("sql_read"))):
    return {"definition": EXAMPLE}


class PipelineIn(BaseModel):
    name: str
    description: str | None = None
    catalog: str
    target_schema: str
    definition: str
    schedule_cron: str | None = None
    trigger_connector_ids: list[int] = []
    quarantine: bool = False
    enabled: bool = True


class ValidateIn(BaseModel):
    definition: str
    catalog: str
    target_schema: str


@router.post("/validate")
def validate(body: ValidateIn, _: Principal = Depends(require("sql_read"))):
    tmp = Pipeline(name="_", catalog=body.catalog.lower(), target_schema=body.target_schema.lower(),
                   definition=body.definition)
    return pipelines.graph(tmp)


def _check(db: Session, body: PipelineIn) -> PipelineIn:
    body.name = cat_mod.norm_ident(body.name, "nome do pipeline")
    body.catalog, body.target_schema = body.catalog.strip().lower(), body.target_schema.strip().lower()
    if cat_mod.get_catalog(db, body.catalog) is None:
        raise HTTPException(400, f"o catálogo {body.catalog} não existe")
    try:
        pipelines.parse(body.definition, body.catalog, body.target_schema)
    except pipelines.PipelineError as e:
        raise HTTPException(400, str(e))
    if body.schedule_cron:
        try:
            body.schedule_cron = normalize_cron(body.schedule_cron)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not croniter.is_valid(body.schedule_cron):
            raise HTTPException(400, "agenda (cron) inválida")
    for cid in body.trigger_connector_ids:
        if db.get(Connector, cid) is None:
            raise HTTPException(400, f"conector {cid} não existe")
    return body


def _can_edit(p: Principal, pl: Pipeline) -> bool:
    return p.is_admin or pl.owner_id == p.user_id


@router.post("")
def create(body: PipelineIn, db: Session = Depends(get_db), p: Principal = Depends(require("sql_ddl"))):
    body = _check(db, body)
    if db.execute(select(Pipeline).where(Pipeline.name == body.name)).scalar():
        raise HTTPException(409, "já existe um pipeline com esse nome")
    pl = Pipeline(**body.model_dump(), owner_id=p.user_id)
    db.add(pl)
    db.flush()
    save_version(db, "pipeline", pl.id, body.model_dump(), p.username)
    db.commit()
    audit.record(db, category="structure", action="pipeline_created", username=p.username, ip=p.ip,
                 object_type="pipeline", object_name=pl.name)
    return pl_out(db, pl)


@router.put("/{pid}")
def update(pid: int, body: PipelineIn, db: Session = Depends(get_db), p: Principal = Depends(require("sql_ddl"))):
    pl = db.get(Pipeline, pid)
    if pl is None:
        raise HTTPException(404)
    if not _can_edit(p, pl):
        raise HTTPException(403, "só o dono do pipeline ou um administrador altera")
    body = _check(db, body)
    for k, v in body.model_dump().items():
        setattr(pl, k, v)
    pl.version += 1
    save_version(db, "pipeline", pl.id, body.model_dump(), p.username)
    db.commit()
    audit.record(db, category="structure", action="pipeline_updated", username=p.username, ip=p.ip,
                 object_type="pipeline", object_name=pl.name, detail={"version": pl.version})
    return pl_out(db, pl)


@router.delete("/{pid}")
def remove(pid: int, db: Session = Depends(get_db), p: Principal = Depends(require("sql_ddl"))):
    pl = db.get(Pipeline, pid)
    if pl is None:
        raise HTTPException(404)
    if not _can_edit(p, pl):
        raise HTTPException(403, "só o dono do pipeline ou um administrador remove")
    name = pl.name
    db.delete(pl)
    db.commit()
    audit.record(db, category="structure", action="pipeline_deleted", username=p.username, ip=p.ip,
                 object_type="pipeline", object_name=name,
                 detail={"nota": "as tabelas criadas pelo pipeline continuam no catálogo"})
    return {"ok": True}


@router.get("/{pid}/graph")
def get_graph(pid: int, db: Session = Depends(get_db), _: Principal = Depends(require("sql_read"))):
    pl = db.get(Pipeline, pid)
    if pl is None:
        raise HTTPException(404)
    last = _last_run(db, pid)
    return pipelines.graph(pl, last.stats if last else None)


def _inline(run_id: int) -> None:
    db = SessionLocal()
    try:
        pipelines.run_pipeline(db, run_id)
    finally:
        db.close()


class RunIn(BaseModel):
    full_refresh: bool = False  # recalcula tudo e zera as marcas das streaming tables
    only: str | None = None     # "atualizar a partir daqui": o dataset e os que dependem dele


@router.post("/{pid}/run")
def run(pid: int, body: RunIn | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("sql_write"))):
    pl = db.get(Pipeline, pid)
    if pl is None:
        raise HTTPException(404)
    body = body or RunIn()
    r = pipelines.queue(db, pl, trigger="manual", requested_by=p.username, full_refresh=body.full_refresh, only=body.only)
    audit.record(db, category="connector", action="pipeline_run_requested", username=p.username, ip=p.ip,
                 object_type="pipeline", object_name=pl.name,
                 detail={"run_id": r.id, "full_refresh": body.full_refresh, "only": body.only})
    if get_settings().inline_runner and r.status == "queued":
        threading.Thread(target=_inline, args=(r.id,), daemon=True).start()
    return run_out(r)


@router.get("/{pid}/runs")
def runs(pid: int, limit: int = 30, db: Session = Depends(get_db), _: Principal = Depends(require("sql_read"))):
    rows = db.execute(select(PipelineRun).where(PipelineRun.pipeline_id == pid).order_by(desc(PipelineRun.id))
                      .limit(min(limit, 200))).scalars()
    return [run_out(r) for r in rows]


@router.get("/{pid}/quality")
def quality(pid: int, limit: int = 30, db: Session = Depends(get_db), _: Principal = Depends(require("sql_read"))):
    """Histórico das expectativas: % de linhas aprovadas por regra em cada execução."""
    out: dict[str, list] = {}
    rows = list(db.execute(select(PipelineRun).where(PipelineRun.pipeline_id == pid, PipelineRun.finished_at.isnot(None))
                           .order_by(desc(PipelineRun.id)).limit(min(limit, 200))).scalars())
    for r in reversed(rows):
        for ds, st in ((r.stats or {}).get("datasets") or {}).items():
            for e in st.get("expectations") or []:
                out.setdefault(f"{ds} · {e['name']}", []).append({"run_id": r.id, "at": r.finished_at, **e})
    return out


class ResetIn(BaseModel):
    dataset: str


@router.post("/{pid}/reset")
def reset(pid: int, body: ResetIn, db: Session = Depends(get_db), p: Principal = Depends(require("sql_ddl"))):
    """Zera a marca d'água de uma streaming table: a próxima execução relê toda a origem."""
    pl = db.get(Pipeline, pid)
    if pl is None:
        raise HTTPException(404)
    if not _can_edit(p, pl):
        raise HTTPException(403)
    state = dict(pl.state or {})
    state.pop(body.dataset.lower(), None)
    pl.state = state
    db.commit()
    audit.record(db, category="connector", action="pipeline_state_reset", username=p.username, ip=p.ip,
                 object_type="pipeline", object_name=pl.name, detail={"dataset": body.dataset})
    return {"ok": True}
