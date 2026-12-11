"""Editor SQL, histórico, consultas salvas e resolução para notebooks."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from lakecore import audit, catalog as cat_mod
from lakecore.executor import refresh_columns, run_sql
from lakecore.models import QueryHistory, SavedQuery
from lakecore.permissions import PermissionDenied, Principal, can_on_schema, can_on_table
from lakecore.sqlgateway import Gateway, GatewayError

from ..deps import current_principal, get_db

router = APIRouter(prefix="/api/sql", tags=["sql"])


class ExecIn(BaseModel):
    sql: str
    catalog: str | None = None
    schema_: str | None = None
    max_rows: int | None = None
    source: str = "sql_editor"

    model_config = {"populate_by_name": True}


def _exec(db, p, body: ExecIn):
    try:
        return run_sql(db, p, body.sql, source=body.source, default_catalog=body.catalog,
                       default_schema=body.schema_, max_rows=body.max_rows)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    except GatewayError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # erro do Spark
        msg = str(e)
        raise HTTPException(400, msg.split("\n\nJVM stacktrace")[0][:3000])


@router.post("/execute")
def execute(body: ExecIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    r = _exec(db, p, body)
    return {"columns": r.columns, "rows": r.rows, "row_count": r.row_count, "truncated": r.truncated,
            "message": r.message, "duration_ms": r.duration_ms, "tables": r.tables, "session": r.session}


@router.post("/export")
def export_csv(body: ExecIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    body.max_rows = None
    r = _exec(db, p, body)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([c["name"] for c in r.columns])
    w.writerows(r.rows)
    audit.record(db, category="export", action="sql_export_csv", username=p.username, ip=p.ip,
                 object_name=", ".join(r.tables), detail={"rows": r.row_count, "sql": body.sql[:2000]})
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=resultado.csv"})


class ResolveIn(BaseModel):
    sql: str
    catalog: str | None = None
    schema_: str | None = None


@router.post("/resolve")
def resolve(body: ResolveIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    """Usado pela biblioteca dos notebooks: autoriza e devolve o SQL reescrito para o Spark do usuário."""
    gw = Gateway(db, p, default_catalog=body.catalog, default_schema=body.schema_)
    try:
        plan = gw.plan(body.sql)
    except PermissionDenied as e:
        audit.record(db, category="data", action="sql_denied", username=p.username, result="denied",
                     detail={"source": "notebook", "sql": body.sql[:4000], "error": str(e)})
        raise HTTPException(403, str(e))
    except GatewayError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    audit.record(db, category="data", action=f"sql_{plan.action}", username=p.username, ip=p.ip, object_type="table",
                 object_name=", ".join(plan.tables)[:2000] or None, detail={"source": "notebook", "sql": body.sql[:4000]})
    out = {"kind": plan.kind, "action": plan.action, "statement": plan.statement, "tables": plan.tables,
           "columns": plan.columns, "rows": plan.rows, "message": plan.message, "session": plan.session,
           "target_id": plan.target.id if plan.target else None}
    if plan.kind == "spark":
        # storage "governado": o Spark do notebook recebe SAS temporário só das pastas que esta consulta usa
        from lakecore import vending
        try:
            creds = vending.vend_names(db, p, [t for t in plan.tables if not plan.target or t != plan.target.full_name])
            if plan.target is not None:
                v = vending.vend_table(db, p, plan.target, write=True)
                creds += [v.as_dict()] if v else []
        except vending.VendingError as e:
            if plan.action != "read" or "filtro de linha" not in str(e):
                raise HTTPException(403, str(e))
            # tabela com filtro/máscara em storage governado: a plataforma calcula o resultado (com as
            # políticas aplicadas) e devolve as linhas; o notebook nunca recebe acesso aos arquivos
            r = run_sql(db, p, body.sql, source="notebook", default_catalog=body.catalog, default_schema=body.schema_)
            return {**out, "kind": "platform", "statement": None, "columns": r.columns, "rows": r.rows,
                    "message": "calculado pela plataforma (tabela com filtro de linha ou máscara)"}
        if creds:
            out["spark_conf"] = vending.spark_session_conf(creds)
    return out


class WriteTargetIn(BaseModel):
    table: str  # catalogo.schema.tabela
    create: bool = True


@router.post("/write-target")
def write_target(body: WriteTargetIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    """Notebook pede para gravar um DataFrame: valida permissão e devolve o caminho Delta."""
    if not p.can("sql_write"):
        raise HTTPException(403, "seu perfil não permite escrita")
    parts = body.table.lower().split(".")
    if len(parts) != 3:
        raise HTTPException(400, "use catalogo.schema.tabela")
    c, s, n = parts
    t = cat_mod.get_table(db, c, s, n)
    if t is None:
        sch = cat_mod.get_schema(db, c, s)
        if sch is None or not body.create:
            raise HTTPException(404, "tabela/schema não encontrado")
        if not can_on_schema(db, p, sch, "CREATE_TABLE"):
            raise HTTPException(403, f"sem permissão CREATE_TABLE em {c}.{s}")
        t = cat_mod.ensure_table(db, c, s, n, created_by=p.username)
    elif not can_on_table(db, p, t, "MODIFY"):
        raise HTTPException(403, f"sem permissão MODIFY em {t.full_name}")
    db.commit()
    audit.record(db, category="data", action="notebook_write", username=p.username, object_type="table", object_name=t.full_name)
    out = {"table_id": t.id, "location": t.location, "format": t.format}
    from lakecore import vending
    try:
        v = vending.vend_table(db, p, t, write=True)
    except vending.VendingError as e:
        raise HTTPException(403, str(e))
    if v:
        out["spark_conf"] = vending.spark_session_conf([v.as_dict()])
    return out


@router.post("/tables/{table_id}/refresh")
def refresh_after_write(table_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore.models import Table
    t = db.get(Table, table_id)
    if t is None or not can_on_table(db, p, t, "MODIFY"):
        raise HTTPException(403)
    cols = refresh_columns(db, t)
    db.commit()
    return {"columns": cols}


@router.get("/history")
def history(limit: int = 100, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    q = select(QueryHistory).where(QueryHistory.user_id == p.user_id).order_by(QueryHistory.id.desc()).limit(min(limit, 500))
    return [{"id": h.id, "sql": h.sql, "status": h.status, "rows": h.rows, "duration_ms": h.duration_ms,
             "error": h.error, "source": h.source, "created_at": h.created_at} for h in db.execute(q).scalars()]


class SavedIn(BaseModel):
    name: str
    sql: str
    folder: str | None = None
    shared_group_ids: list[int] = []
    schedule_cron: str | None = None
    target_table: str | None = None


def _visible(q: SavedQuery, p: Principal) -> bool:
    return q.owner_id == p.user_id or bool(set(q.shared_group_ids or []) & p.group_ids) or p.is_admin


@router.get("/saved")
def list_saved(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    return [{"id": q.id, "name": q.name, "folder": q.folder, "sql": q.sql, "shared_group_ids": q.shared_group_ids,
             "schedule_cron": q.schedule_cron, "target_table": q.target_table, "mine": q.owner_id == p.user_id,
             "updated_at": q.updated_at}
            for q in db.execute(select(SavedQuery).order_by(SavedQuery.folder, SavedQuery.name)).scalars() if _visible(q, p)]


@router.post("/saved")
def save_query(body: SavedIn, qid: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if qid:
        q = db.get(SavedQuery, qid)
        if q is None or (q.owner_id != p.user_id and not p.is_admin):
            raise HTTPException(403)
    else:
        q = SavedQuery(owner_id=p.user_id)
    for k, v in body.model_dump().items():
        setattr(q, k, v)
    db.add(q)
    db.commit()
    return {"id": q.id}


@router.delete("/saved/{qid}")
def delete_saved(qid: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    q = db.get(SavedQuery, qid)
    if q is None or (q.owner_id != p.user_id and not p.is_admin):
        raise HTTPException(403)
    db.delete(q)
    db.commit()
    return {"ok": True}


@router.get("/autocomplete")
def autocomplete(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    """Nomes que o usuário pode ver, para o autocompletar do editor."""
    from lakecore.models import Table
    out = []
    for t in db.execute(select(Table).where(Table.dropped.is_(False))).scalars():
        if can_on_table(db, p, t, "SELECT"):
            out.append({"name": t.full_name, "kind": t.kind, "columns": [c["name"] for c in (t.columns or [])]})
    return out
