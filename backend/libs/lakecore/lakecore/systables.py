"""Tabelas de sistema (como as system tables do Databricks) e plano de manutenção.

Exporta para o catálogo `system` o que a plataforma guarda no PostgreSQL, para consultar com SQL comum e
montar painéis de uso e governança:

  system.access.query_history     — consultas (incremental, por id)
  system.lineage.table_lineage    — origens e destinos por tabela/coluna (foto atual)
  system.ingestion.connector_runs — execuções dos conectores (últimos 90 dias)
  system.ingestion.pipeline_runs  — execuções dos pipelines (últimos 90 dias)
  system.ingestion.files          — manifesto da ingestão de arquivos
  system.information.tables       — inventário do catálogo (dono, selo, linhas de colunas, origem)

O catálogo `system` só pode ser lido por quem recebeu acesso (por padrão: administradores e auditores).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog import ensure_table
from .config import get_settings
from .conventions import multi_target
from .models import (Connector, ConnectorRun, IngestedFile, LineageEdge, Pipeline, PipelineRun, QueryHistory, Setting,
                     Table, User)

SYSTEM_TABLES = {
    "access.query_history": "consultas executadas (SQL, notebook, painéis), com duração e tabelas citadas",
    "lineage.table_lineage": "linhagem atual: tabela/coluna de destino ← tabela/coluna de origem",
    "ingestion.connector_runs": "execuções dos conectores (90 dias)",
    "ingestion.pipeline_runs": "execuções dos pipelines (90 dias)",
    "ingestion.files": "arquivos ingeridos pelos conectores de arquivos",
    "information.tables": "inventário do catálogo",
}


def _rows_query_history(db: Session, after_id: int, limit: int = 200000) -> list[dict[str, Any]]:
    users = {u.id: u.username for u in db.execute(select(User)).scalars()}
    q = select(QueryHistory).where(QueryHistory.id > after_id).order_by(QueryHistory.id).limit(limit)
    return [{"id": h.id, "ts": h.created_at, "username": users.get(h.user_id), "source": h.source, "status": h.status,
             "rows": h.rows, "duration_ms": h.duration_ms, "tables": json.dumps(h.tables or []), "sql": h.sql[:20000],
             "error": (h.error or "")[:4000] or None} for h in db.execute(q).scalars()]


def _rows_lineage(db: Session) -> list[dict[str, Any]]:
    return [{"target_table": e.target_table, "target_column": e.target_column, "source_table": e.source_table,
             "source_column": e.source_column, "via": e.via, "updated_at": e.updated_at}
            for e in db.execute(select(LineageEdge)).scalars()]


def _rows_connector_runs(db: Session, since: datetime) -> list[dict[str, Any]]:
    names = {c.id: (c.name, c.kind) for c in db.execute(select(Connector)).scalars()}
    return [{"id": r.id, "connector": names.get(r.connector_id, ("?", "?"))[0], "kind": names.get(r.connector_id, ("?", "?"))[1],
             "status": r.status, "trigger": r.trigger, "rows": r.rows, "pages": r.pages, "started_at": r.started_at,
             "finished_at": r.finished_at, "error": (r.error or "")[:4000] or None}
            for r in db.execute(select(ConnectorRun).where(ConnectorRun.created_at >= since)).scalars()]


def _rows_pipeline_runs(db: Session, since: datetime) -> list[dict[str, Any]]:
    names = {p.id: p.name for p in db.execute(select(Pipeline)).scalars()}
    out = []
    for r in db.execute(select(PipelineRun).where(PipelineRun.created_at >= since)).scalars():
        st = r.stats or {}
        out.append({"id": r.id, "pipeline": names.get(r.pipeline_id), "status": r.status, "trigger": r.trigger,
                    "full_refresh": bool(r.full_refresh), "started_at": r.started_at, "finished_at": r.finished_at,
                    "datasets": len(st.get("datasets") or {}), "stats": json.dumps(st, default=str)[:20000],
                    "error": (r.error or "")[:4000] or None})
    return out


def _rows_files(db: Session) -> list[dict[str, Any]]:
    names = {c.id: c.name for c in db.execute(select(Connector)).scalars()}
    return [{"connector": names.get(f.connector_id), "path": f.path, "size": f.size, "status": f.status,
             "attempts": f.attempts, "modified_at": f.modified_at, "ingested_at": f.ingested_at,
             "error": (f.error or "")[:2000] or None} for f in db.execute(select(IngestedFile)).scalars()]


def _rows_tables(db: Session) -> list[dict[str, Any]]:
    return [{"full_name": t.full_name, "kind": t.kind, "format": t.format, "comment": t.comment,
             "columns": len(t.columns or []), "tags": json.dumps(t.tags or []), "selo": (t.properties or {}).get("selo"),
             "pipeline": (t.properties or {}).get("pipeline"), "source_connector_id": t.source_connector_id,
             "created_by": t.created_by, "created_at": t.created_at, "updated_at": t.updated_at}
            for t in db.execute(select(Table).where(Table.dropped.is_(False))).scalars()]


def export(db: Session, spark, *, log: Callable[[str], None] = print) -> dict[str, int]:
    import pandas as pd
    fmt = get_settings().table_format
    since = datetime.now(timezone.utc) - timedelta(days=90)
    mark = db.get(Setting, "system_tables")
    state = dict(mark.value) if mark else {}
    out: dict[str, int] = {}

    def save(name: str, rows: list[dict], mode: str) -> None:
        schema, table = name.split(".")
        t = ensure_table(db, "system", schema, table, created_by="sistema", create_schema_if_missing=True,
                         comment=SYSTEM_TABLES[name])
        db.commit()
        if rows:
            pdf = pd.DataFrame(rows)
            for c in pdf.columns:  # datas com fuso para o Spark
                if str(pdf[c].dtype).startswith("datetime64"):
                    pdf[c] = pd.to_datetime(pdf[c], utc=True)
            from pyspark.sql.types import NullType
            sdf = spark.createDataFrame(pdf)
            for f in sdf.schema.fields:  # coluna toda vazia (ex.: nenhum erro) vira texto em vez de VOID
                if isinstance(f.dataType, NullType):
                    sdf = sdf.withColumn(f.name, sdf[f.name].cast("string"))
            w = sdf.write.format(fmt).mode(mode)
            if fmt == "delta":
                w = w.option("overwriteSchema" if mode == "overwrite" else "mergeSchema", "true")
            w.save(t.location)
            from .executor import refresh_columns
            refresh_columns(db, t)
            db.commit()
        out[name] = len(rows)
        log(f"system.{name}: {len(rows)} linha(s) ({'substituída' if mode == 'overwrite' else 'acrescentadas'})")

    qh = _rows_query_history(db, int(state.get("query_history_id", 0)))
    save("access.query_history", qh, "append")
    if qh:
        state["query_history_id"] = max(r["id"] for r in qh)
    save("lineage.table_lineage", _rows_lineage(db), "overwrite")
    save("ingestion.connector_runs", _rows_connector_runs(db, since), "overwrite")
    save("ingestion.pipeline_runs", _rows_pipeline_runs(db, since), "overwrite")
    save("ingestion.files", _rows_files(db), "overwrite")
    save("information.tables", _rows_tables(db), "overwrite")
    mark = mark or Setting(key="system_tables")
    state["exported_at"] = datetime.now(timezone.utc).isoformat()
    mark.value = state
    db.add(mark)
    db.commit()
    return out


# ----------------------------------------------------------------------------- manutenção
MAINTENANCE_DEFAULTS = {"targets": "*,-system.*", "vacuum_hours": 168, "zorder": True}


def maintenance_plan(db: Session) -> list[dict[str, Any]]:
    """Quais tabelas otimizar e como. `targets` usa a sintaxe multi-alvo do Elastic sobre o nome completo:
    "*,-system.*" (padrão), "seguranca.*,-seguranca.bronze*", etc. Colunas de clusterização (definidas na tela
    do catálogo ou em CLUSTER BY no pipeline) viram OPTIMIZE … ZORDER BY."""
    st = db.get(Setting, "maintenance")
    cfg = {**MAINTENANCE_DEFAULTS, **(st.value if st else {})}
    tables = {t.full_name: t for t in db.execute(select(Table).where(Table.dropped.is_(False), Table.kind == "table")).scalars()}
    chosen = multi_target(list(tables), cfg.get("targets") or "*", include_hidden=True)
    plan = []
    for name in chosen:
        t = tables[name]
        cols = (t.properties or {}).get("clustering_columns") or []
        z = f" ZORDER BY ({', '.join('`' + c + '`' for c in cols)})" if cols and cfg.get("zorder", True) else ""
        plan.append({"table": name, "optimize": f"OPTIMIZE delta.`{t.location}`{z}",
                     "vacuum": f"VACUUM delta.`{t.location}` RETAIN {int(cfg.get('vacuum_hours') or 168)} HOURS",
                     "clustering": cols})
    return plan
