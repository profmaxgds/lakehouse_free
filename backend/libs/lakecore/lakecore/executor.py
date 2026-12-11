"""Executa SQL passando pelo gateway e registra histórico e auditoria."""
from __future__ import annotations

import datetime as dt
import decimal
import math

from .conventions import js_safe_int
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from . import audit
from .config import get_settings
from .models import QueryHistory, Table
from .permissions import PermissionDenied, Principal
from .spark import get_spark, schema_to_columns
from .sqlgateway import Gateway, GatewayError, Plan


@dataclass
class QueryResult:
    columns: list[dict[str, str]] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    message: str | None = None
    duration_ms: int = 0
    tables: list[str] = field(default_factory=list)
    session: dict[str, str] = field(default_factory=dict)
    statement: str | None = None


def json_safe(v: Any) -> Any:
    if isinstance(v, int) and not isinstance(v, bool):
        return js_safe_int(v)  # inteiros acima de 2^53 viram texto (o navegador perderia precisão)
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, float):
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    if isinstance(v, dict):
        return {str(k): json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [json_safe(x) for x in v]
    if hasattr(v, "asDict"):
        return json_safe(v.asDict(recursive=True))
    return str(v)


def make_columns_provider(db: Session):
    def provider(tbl: Table) -> list[dict[str, Any]]:
        return refresh_columns(db, tbl)
    return provider


def refresh_columns(db: Session, tbl: Table) -> list[dict[str, Any]]:
    if tbl.kind != "table" or not tbl.location:
        return tbl.columns or []
    spark = get_spark(db)
    try:
        df = spark.read.format(tbl.format or get_settings().table_format).load(tbl.location)
        cols = schema_to_columns(df.schema)
    except Exception:
        return tbl.columns or []
    old = {c["name"]: c for c in (tbl.columns or [])}
    for c in cols:  # preserva comentários já cadastrados
        if old.get(c["name"], {}).get("comment"):
            c["comment"] = old[c["name"]]["comment"]
    tbl.columns = cols
    db.flush()
    return cols


def run_sql(db: Session, p: Principal, sql: str, *, source: str = "sql_editor", default_catalog: str | None = None,
            default_schema: str | None = None, max_rows: int | None = None, plan_only: bool = False) -> QueryResult:
    started = time.time()
    max_rows = min(max_rows or get_settings().max_result_rows, get_settings().max_result_rows)
    hist = QueryHistory(user_id=p.user_id, sql=sql[:20000], source=source, status="running")
    gw = Gateway(db, p, default_catalog=default_catalog, default_schema=default_schema,
                 columns_provider=make_columns_provider(db))
    plan: Plan | None = None
    try:
        plan = gw.plan(sql)
        res = QueryResult(tables=plan.tables, session=plan.session, message=plan.message, statement=plan.statement)
        if plan_only:
            pass
        elif plan.kind == "platform":
            res.columns = [{"name": c, "type": "string"} for c in plan.columns]
            res.rows = [[json_safe(v) for v in r] for r in plan.rows]
            res.row_count = len(res.rows)
        else:
            spark = get_spark(db, key=f"user:{p.username}")
            df = spark.sql(plan.statement)
            if plan.ctas_location:
                fmt = plan.target.format or get_settings().table_format
                w = df.write.format(fmt).mode("overwrite")
                if fmt == "delta":
                    w = w.option("overwriteSchema", "true")
                w.save(plan.ctas_location)
                refresh_columns(db, plan.target)
                res.message = res.message or f"tabela {plan.target.full_name} criada"
            elif plan.action == "read":
                rows = df.limit(max_rows + 1).collect()
                res.truncated = len(rows) > max_rows
                rows = rows[:max_rows]
                res.columns = [{"name": f.name, "type": f.dataType.simpleString()} for f in df.schema.fields]
                res.rows = [[json_safe(v) for v in r] for r in rows]
                res.row_count = len(res.rows)
            else:
                try:
                    out = df.collect()
                    if out and df.columns:
                        res.columns = [{"name": c, "type": "string"} for c in df.columns]
                        res.rows = [[json_safe(v) for v in r] for r in out[:max_rows]]
                        res.row_count = len(res.rows)
                except Exception:
                    pass
                if plan.refresh_target and plan.target is not None:
                    refresh_columns(db, plan.target)
                res.message = res.message or "comando executado"
        res.duration_ms = int((time.time() - started) * 1000)
        hist.status, hist.rows, hist.duration_ms, hist.tables = "success", res.row_count, res.duration_ms, plan.tables
        db.add(hist)
        audit.record(db, category="data" if plan.action in {"read", "write"} else "structure",
                     action=f"sql_{plan.action}", username=p.username, groups=p.group_names, ip=p.ip,
                     object_type="table", object_name=", ".join(plan.tables)[:2000] or None,
                     detail={"source": source, "sql": sql[:4000], "rows": res.row_count,
                             "duration_ms": res.duration_ms}, commit=False)
        db.commit()
        if not plan_only and plan.target is not None and plan.action in ("ddl", "write"):
            try:  # linhagem por coluna de CTAS, INSERT … SELECT, CREATE VIEW e MERGE
                from . import lineage
                lineage.from_statement(db, sql, plan.target.full_name, default_catalog=default_catalog or
                                       plan.session.get("catalog"), default_schema=default_schema or plan.session.get("schema"))
            except Exception:  # noqa: BLE001
                db.rollback()
        return res
    except (PermissionDenied, GatewayError, Exception) as e:
        db.rollback()
        hist.status = "denied" if isinstance(e, PermissionDenied) else "failed"
        hist.error = str(e)[:4000]
        hist.duration_ms = int((time.time() - started) * 1000)
        db.add(hist)
        audit.record(db, category="data", action="sql_denied" if isinstance(e, PermissionDenied) else "sql_failed",
                     username=p.username, groups=p.group_names, ip=p.ip, result="denied" if isinstance(e, PermissionDenied) else "error",
                     detail={"source": source, "sql": sql[:4000], "error": str(e)[:1000]}, commit=False)
        db.commit()
        raise


def query_frame(db: Session, p: Principal, sql: str, *, source: str, max_rows: int, audit_detail: dict | None = None):
    """Leitura sem o limite do editor (para BI): passa pelo gateway, devolve (colunas, DataFrame pandas, truncado)."""
    from .sqlgateway import is_read_only
    if not is_read_only(sql):
        raise GatewayError("apenas consultas SELECT podem ser publicadas para BI")
    started = time.time()
    gw = Gateway(db, p, columns_provider=make_columns_provider(db))
    plan = gw.plan(sql)
    spark = get_spark(db, key=f"user:{p.username}")
    df = spark.sql(plan.statement)
    cols = [{"name": f.name, "type": f.dataType.simpleString()} for f in df.schema.fields]
    pdf = df.limit(max_rows + 1).toPandas() if max_rows else df.limit(0).toPandas()
    truncated = len(pdf) > max_rows
    if truncated:
        pdf = pdf.iloc[:max_rows]
    ms = int((time.time() - started) * 1000)
    db.add(QueryHistory(user_id=p.user_id, sql=sql[:20000], source=source, status="success", rows=len(pdf),
                        duration_ms=ms, tables=plan.tables))
    audit.record(db, category="data", action=f"{source}_read", username=p.username, groups=p.group_names, ip=p.ip,
                 object_type="table", object_name=", ".join(plan.tables)[:2000] or None,
                 detail={"rows": len(pdf), "duration_ms": ms, **(audit_detail or {})}, commit=False)
    db.commit()
    return cols, pdf, truncated
