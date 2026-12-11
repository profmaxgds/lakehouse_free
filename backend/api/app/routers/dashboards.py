"""Módulo de painéis: camada semântica (métricas), painéis, dados dos widgets e alertas."""
from __future__ import annotations

import re

from croniter import croniter

from lakecore.conventions import normalize_cron
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit
from lakecore.executor import run_sql
from lakecore.models import Alert, Dashboard, Metric
from lakecore.permissions import PermissionDenied, Principal
from lakecore.sqlgateway import GatewayError, is_read_only

from ..deps import current_principal, get_db, require

router = APIRouter(prefix="/api", tags=["dashboards"])

_PARAM = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


def apply_params(sql: str, params: dict[str, str]) -> str:
    """Substitui {{filtro}} por literal SQL escapado (filtros globais do painel)."""
    def rep(m):
        v = params.get(m.group(1))
        if v is None or v == "":
            return "NULL"
        if isinstance(v, (int, float)):
            return str(v)
        return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"
    return _PARAM.sub(rep, sql)


# ----------------------------------------------------------------------------- métricas
class MetricIn(BaseModel):
    name: str
    label: str
    description: str | None = None
    sql: str
    format: str = "number"


@router.get("/metrics")
def list_metrics(db: Session = Depends(get_db), _: Principal = Depends(require("dashboards_view"))):
    return [{"id": m.id, "name": m.name, "label": m.label, "description": m.description, "sql": m.sql,
             "format": m.format, "owner": m.owner, "updated_at": m.updated_at}
            for m in db.execute(select(Metric).order_by(Metric.label)).scalars()]


@router.post("/metrics")
def save_metric(body: MetricIn, mid: int | None = None, db: Session = Depends(get_db),
                p: Principal = Depends(require("dashboards_edit"))):
    m = db.get(Metric, mid) if mid else Metric(owner=p.username)
    if m is None:
        raise HTTPException(404)
    if mid and m.owner != p.username and not p.is_admin:
        raise HTTPException(403, "só o dono altera a métrica")
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    db.add(m)
    db.commit()
    audit.record(db, category="config", action="metric_saved", username=p.username, object_name=m.name)
    return {"id": m.id}


@router.delete("/metrics/{mid}")
def delete_metric(mid: int, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_edit"))):
    m = db.get(Metric, mid)
    if m is None:
        raise HTTPException(404)
    if m.owner != p.username and not p.is_admin:
        raise HTTPException(403)
    db.delete(m)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- painéis
def _can_view(d: Dashboard, p: Principal) -> bool:
    return d.owner_id == p.user_id or p.is_admin or bool(set(d.shared_group_ids or []) & p.group_ids)


def dash_out(d: Dashboard, p: Principal) -> dict:
    return {"id": d.id, "name": d.name, "description": d.description, "widgets": d.widgets, "filters": d.filters,
            "shared_group_ids": d.shared_group_ids, "version": d.version, "updated_at": d.updated_at,
            "can_edit": (d.owner_id == p.user_id or p.is_admin) and p.can("dashboards_edit")}


@router.get("/dashboards")
def list_dashboards(db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_view"))):
    return [{"id": d.id, "name": d.name, "description": d.description, "widgets": len(d.widgets or []),
             "updated_at": d.updated_at} for d in db.execute(select(Dashboard).order_by(Dashboard.name)).scalars()
            if _can_view(d, p)]


@router.get("/dashboards/{did}")
def get_dashboard(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_view"))):
    d = db.get(Dashboard, did)
    if d is None or not _can_view(d, p):
        raise HTTPException(404)
    return dash_out(d, p)


class DashboardIn(BaseModel):
    name: str
    description: str | None = None
    widgets: list[dict] = []
    filters: list[dict] = []
    shared_group_ids: list[int] = []


@router.post("/dashboards")
def save_dashboard(body: DashboardIn, did: int | None = None, db: Session = Depends(get_db),
                   p: Principal = Depends(require("dashboards_edit"))):
    if did:
        d = db.get(Dashboard, did)
        if d is None or (d.owner_id != p.user_id and not p.is_admin):
            raise HTTPException(403)
        d.version += 1
    else:
        d = Dashboard(owner_id=p.user_id)
    for k, v in body.model_dump().items():
        setattr(d, k, v)
    db.add(d)
    db.commit()
    audit.record(db, category="config", action="dashboard_saved", username=p.username, object_type="dashboard",
                 object_name=d.name, detail={"version": d.version, "widgets": len(d.widgets)})
    return {"id": d.id, "version": d.version}


@router.delete("/dashboards/{did}")
def delete_dashboard(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_edit"))):
    d = db.get(Dashboard, did)
    if d is None or (d.owner_id != p.user_id and not p.is_admin):
        raise HTTPException(403)
    db.delete(d)
    db.commit()
    audit.record(db, category="config", action="dashboard_deleted", username=p.username, object_name=d.name)
    return {"ok": True}


class WidgetQueryIn(BaseModel):
    sql: str | None = None
    metric_id: int | None = None
    params: dict = {}
    max_rows: int = 5000


@router.post("/dashboards/query")
def widget_query(body: WidgetQueryIn, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_view"))):
    """Executa o SQL de um widget pelo gateway: as permissões de quem vê o painel valem aqui."""
    sql = body.sql
    if body.metric_id:
        m = db.get(Metric, body.metric_id)
        if m is None:
            raise HTTPException(404, "métrica não existe")
        sql = m.sql
    if not sql:
        raise HTTPException(400, "widget sem SQL")
    sql = apply_params(sql, body.params)
    if not is_read_only(sql):
        raise HTTPException(400, "widgets aceitam apenas consultas de leitura (SELECT)")
    # Leitor de relatórios não tem sql_read; painéis executam só leitura com o perfil de analista virtual
    runner_p = p
    if not p.can("sql_read"):
        runner_p = Principal(user_id=p.user_id, username=p.username, profile="analyst", group_ids=p.group_ids,
                             group_names=p.group_names, attributes=p.attributes, ip=p.ip)
    try:
        r = run_sql(db, runner_p, sql, source="dashboard", max_rows=body.max_rows)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    except GatewayError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, str(e).split("\n\nJVM stacktrace")[0][:1500])
    return {"columns": r.columns, "rows": r.rows, "truncated": r.truncated, "duration_ms": r.duration_ms}


# ----------------------------------------------------------------------------- alertas
class AlertIn(BaseModel):
    name: str
    sql: str
    operator: str = ">"
    threshold: float = 0
    channel: str = "teams"
    target: str | None = None
    schedule_cron: str = "*/15 * * * *"
    enabled: bool = True


@router.get("/alerts")
def list_alerts(db: Session = Depends(get_db), _: Principal = Depends(require("dashboards_view"))):
    return [{"id": a.id, "name": a.name, "sql": a.sql, "operator": a.operator, "threshold": a.threshold,
             "channel": a.channel, "target": a.target, "schedule_cron": a.schedule_cron, "enabled": a.enabled,
             "owner": a.owner, "last_state": a.last_state, "last_value": a.last_value, "last_checked": a.last_checked}
            for a in db.execute(select(Alert).order_by(Alert.name)).scalars()]


@router.post("/alerts")
def save_alert(body: AlertIn, aid: int | None = None, db: Session = Depends(get_db),
               p: Principal = Depends(require("dashboards_edit"))):
    if body.operator not in {">", ">=", "<", "<=", "==", "!="}:
        raise HTTPException(400, "operador inválido")
    if not is_read_only(body.sql):
        raise HTTPException(400, "o alerta precisa de um SELECT que retorne a coluna value")
    try:
        body.schedule_cron = normalize_cron(body.schedule_cron)  # aceita também o cron do Elastic (Quartz)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not croniter.is_valid(body.schedule_cron):
        raise HTTPException(400, "agenda inválida")
    a = db.get(Alert, aid) if aid else Alert(owner=p.username)
    if a is None:
        raise HTTPException(404)
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    db.add(a)
    db.commit()
    audit.record(db, category="config", action="alert_saved", username=p.username, object_name=a.name)
    return {"id": a.id}


@router.delete("/alerts/{aid}")
def delete_alert(aid: int, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_edit"))):
    a = db.get(Alert, aid)
    if a is None:
        raise HTTPException(404)
    db.delete(a)
    db.commit()
    return {"ok": True}
