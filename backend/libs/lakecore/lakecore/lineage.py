"""Linhagem por coluna, calculada a partir do SQL (sqlglot) e gravada a cada escrita.

Fontes de linhagem: CREATE TABLE … AS SELECT, INSERT … SELECT, CREATE VIEW, MERGE (nível de tabela),
datasets dos pipelines e conectores (API ou banco → tabela bronze).
"""
from __future__ import annotations

from collections import deque
from typing import Any

import sqlglot
from sqlalchemy import delete, select, or_
from sqlalchemy.orm import Session
from sqlglot import exp
from sqlglot.lineage import lineage as sg_lineage
from sqlglot.optimizer.qualify import qualify

from . import catalog as cat_mod
from .models import BiDataset, Dashboard, LineageEdge, Metric, Pipeline, SavedQuery


def _fq(t: exp.Table, default_catalog: str | None, default_schema: str | None) -> str | None:
    parts = [p for p in (t.catalog, t.db, t.name) if p]
    if not parts:
        return None
    if len(parts) == 1:
        if not (default_catalog and default_schema):
            return None
        parts = [default_catalog, default_schema, parts[0]]
    elif len(parts) == 2:
        if not default_catalog:
            return None
        parts = [default_catalog, *parts]
    return ".".join(p.lower() for p in parts)


def _schema_for(db: Session, tables: list[str]) -> dict:
    schema: dict = {}
    for fq in tables:
        c, s, n = fq.split(".")
        t = cat_mod.get_table(db, c, s, n)
        if t is None or not t.columns:
            continue
        schema.setdefault(c, {}).setdefault(s, {})[n] = {col["name"]: col.get("type") or "string" for col in t.columns}
    return schema


def compute(db: Session, select_sql: str, *, default_catalog: str | None = None,
            default_schema: str | None = None) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Devolve (tabelas de origem, [(coluna de destino, tabela de origem, coluna de origem)])."""
    tree = sqlglot.parse_one(select_sql, read="spark")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    sources: list[str] = []
    for t in tree.find_all(exp.Table):
        if t.name.lower() in ctes and not t.db:
            continue
        fq = _fq(t, default_catalog, default_schema)
        if fq and fq not in sources:
            sources.append(fq)
    # qualifica os nomes para o sqlglot conseguir expandir SELECT * com as colunas do catálogo
    for t in tree.find_all(exp.Table):
        if t.name.lower() in ctes and not t.db:
            continue
        fq = _fq(t, default_catalog, default_schema)
        if fq:
            c, s, n = fq.split(".")
            t.set("catalog", exp.to_identifier(c)); t.set("db", exp.to_identifier(s)); t.set("this", exp.to_identifier(n))
    schema = _schema_for(db, sources)
    cols: list[tuple[str, str, str]] = []
    try:
        q = qualify(tree.copy(), schema=schema, dialect="spark", validate_qualify_columns=False,
                    identify=False, quote_identifiers=False)
        outer = q if isinstance(q, exp.Select) else q.find(exp.Select)
        names = [p.alias_or_name for p in (outer.expressions if outer else [])]
        for name in names:
            if not name or name == "*":
                continue
            try:
                node = sg_lineage(name, q, schema=schema, dialect="spark")
            except Exception:  # noqa: BLE001
                continue
            for leaf in node.walk():
                if leaf.downstream:
                    continue
                src = leaf.source
                if isinstance(src, exp.Table):
                    fq = ".".join(p.lower() for p in (src.catalog, src.db, src.name) if p)
                    col = leaf.name.split(".")[-1]
                    if fq.count(".") == 2 and (name.lower(), fq, col.lower()) not in cols:
                        cols.append((name.lower(), fq, col.lower()))
    except Exception:  # noqa: BLE001  — sem colunas conhecidas: fica a linhagem de tabela
        pass
    return sources, cols


def record_select(db: Session, select_sql: str, target: str, *, via: str = "sql",
                  default_catalog: str | None = None, default_schema: str | None = None) -> int:
    sources, cols = compute(db, select_sql, default_catalog=default_catalog, default_schema=default_schema)
    return record(db, target, sources, cols, via=via)


def record(db: Session, target: str, sources: list[str], cols: list[tuple[str, str, str]] | None = None,
           *, via: str = "sql") -> int:
    """Substitui a linhagem de `target` vinda desta mesma origem (`via`)."""
    target = target.lower()
    db.execute(delete(LineageEdge).where(LineageEdge.target_table == target, LineageEdge.via == via))
    n = 0
    with_cols = {s for _, s, _ in (cols or [])}
    for c_tgt, s_tbl, s_col in cols or []:
        db.add(LineageEdge(target_table=target, target_column=c_tgt, source_table=s_tbl, source_column=s_col, via=via))
        n += 1
    for s in sources:
        if s not in with_cols and s != target:
            db.add(LineageEdge(target_table=target, target_column=None, source_table=s, source_column=None, via=via))
            n += 1
    db.commit()
    return n


def from_statement(db: Session, sql: str, target: str, *, default_catalog: str | None = None,
                   default_schema: str | None = None) -> None:
    """Linhagem de um comando do editor: CTAS, INSERT … SELECT, CREATE VIEW (colunas) e MERGE (tabela)."""
    try:
        tree = sqlglot.parse_one(sql, read="spark")
    except sqlglot.errors.ParseError:
        return
    body = None
    if isinstance(tree, (exp.Create, exp.Insert)):
        body = tree.expression
    if body is not None and isinstance(body, (exp.Select, exp.Union, exp.Subquery)):
        via = "view" if isinstance(tree, exp.Create) and (tree.args.get("kind") or "").upper() == "VIEW" else "sql"
        record_select(db, body.sql(dialect="spark"), target, via=via, default_catalog=default_catalog,
                      default_schema=default_schema)
    elif isinstance(tree, exp.Merge):
        src = tree.args.get("using")
        tables = [_fq(t, default_catalog, default_schema) for t in (src.find_all(exp.Table) if src else [])]
        record(db, target, [t for t in tables if t], via="sql")


# ----------------------------------------------------------------------------- consultas
def graph(db: Session, table: str, *, depth: int = 3) -> dict[str, Any]:
    """Origens (upstream) e destinos (downstream) até `depth` níveis, mais o mapa de colunas da tabela."""
    table = table.lower()
    nodes: dict[str, dict] = {table: {"id": table, "level": 0}}
    edges: set[tuple[str, str, str]] = set()
    for direction in ("up", "down"):
        frontier = deque([(table, 0)])
        seen = {table}
        while frontier:
            cur, lvl = frontier.popleft()
            if lvl >= depth:
                continue
            col = LineageEdge.target_table if direction == "up" else LineageEdge.source_table
            for e in db.execute(select(LineageEdge).where(col == cur)).scalars():
                other = e.source_table if direction == "up" else e.target_table
                edges.add((e.source_table, e.target_table, e.via))
                nodes.setdefault(other, {"id": other, "level": -(lvl + 1) if direction == "up" else lvl + 1})
                if other not in seen:
                    seen.add(other)
                    frontier.append((other, lvl + 1))
    columns = [{"column": e.target_column, "source_table": e.source_table, "source_column": e.source_column, "via": e.via}
               for e in db.execute(select(LineageEdge).where(LineageEdge.target_table == table,
                                                             LineageEdge.target_column.isnot(None))
                                   .order_by(LineageEdge.target_column)).scalars()]
    used_by = [{"column": e.source_column, "target_table": e.target_table, "target_column": e.target_column, "via": e.via}
               for e in db.execute(select(LineageEdge).where(LineageEdge.source_table == table,
                                                             LineageEdge.source_column.isnot(None))).scalars()]
    return {"nodes": list(nodes.values()), "edges": [{"from": a, "to": b, "via": v} for a, b, v in sorted(edges)],
            "columns": columns, "used_by": used_by}


def impact(db: Session, table: str, column: str | None = None) -> dict[str, Any]:
    """O que pode quebrar se esta tabela (ou coluna) mudar: tabelas derivadas, painéis, métricas, conjuntos do
    Power BI, consultas salvas e pipelines que a citam."""
    table = table.lower()
    c, s, n = table.split(".")
    downstream: list[dict] = []
    frontier = deque([(table, column.lower() if column else None, 0)])
    seen = set()
    while frontier:
        cur, col, lvl = frontier.popleft()
        q = select(LineageEdge).where(LineageEdge.source_table == cur)
        if col:
            q = q.where(or_(LineageEdge.source_column == col, LineageEdge.source_column.is_(None)))
        for e in db.execute(q).scalars():
            key = (e.target_table, e.target_column if col else None)
            if key in seen:
                continue
            seen.add(key)
            downstream.append({"table": e.target_table, "column": e.target_column if col else None, "via": e.via,
                               "level": lvl + 1})
            frontier.append((e.target_table, e.target_column if col else None, lvl + 1))
    names = {table, f"{s}.{n}"} | {d["table"] for d in downstream}

    def mentions(text: str | None) -> bool:
        t = (text or "").lower()
        return any(nm in t for nm in names) and (not column or column.lower() in t or "*" in t)
    widgets = []
    for d in db.execute(select(Dashboard)).scalars():
        for w in (d.widgets or []):
            if mentions(w.get("sql")):
                widgets.append({"dashboard_id": d.id, "dashboard": d.name, "widget": w.get("title")})
    metrics = [{"id": m.id, "name": m.name} for m in db.execute(select(Metric)).scalars() if mentions(m.sql)]
    bi = [{"id": b.id, "name": b.name} for b in db.execute(select(BiDataset)).scalars() if mentions(b.sql)]
    saved = [{"id": q.id, "name": q.name} for q in db.execute(select(SavedQuery)).scalars() if mentions(q.sql)]
    pipes = [{"id": p.id, "name": p.name} for p in db.execute(select(Pipeline)).scalars() if mentions(p.definition)]
    return {"table": table, "column": column, "downstream": downstream, "dashboards": widgets, "metrics": metrics,
            "bi_datasets": bi, "saved_queries": saved, "pipelines": pipes}
