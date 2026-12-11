"""Pipelines declarativos (equivalente ao Delta Live Tables / Spark Declarative Pipelines), com motor próprio.

O pipeline é um texto SQL com uma ou mais declarações separadas por ``;``:

    CREATE MATERIALIZED VIEW silver.ativos (
      CONSTRAINT hostname_valido EXPECT (hostname IS NOT NULL) ON VIOLATION DROP ROW,
      CONSTRAINT unidade_conhecida EXPECT (unidade IN ('SP','RJ'))
    )
    COMMENT 'um registro por máquina'
    KEYS (hostname)                 -- opcional: atualiza por chave (MERGE) em vez de recalcular tudo
    CLUSTER BY (unidade)            -- opcional: usado pela manutenção (OPTIMIZE … ZORDER BY)
    AS SELECT ... FROM bronze_cmdb.cmdb_ci_computer;

    CREATE STREAMING TABLE silver.eventos AS SELECT * FROM STREAM(bronze_x.eventos);
    CREATE TEMPORARY VIEW base AS SELECT ...;   -- não é gravada; entra como subconsulta em quem a usa

Tipos de dataset:
- **MATERIALIZED VIEW**: recalculada a cada execução (ou atualizada por chave com KEYS).
- **STREAMING TABLE**: processa só as linhas novas da origem marcada com ``STREAM(...)``, usando a coluna
  ``_ingested_at`` (presente no bronze dos conectores e nas próprias streaming tables). Com KEYS, aplica as
  mudanças por chave (como o APPLY CHANGES do DLT); sem KEYS, acrescenta.
- **TEMPORARY VIEW**: só existe dentro do pipeline.

Expectativas (``CONSTRAINT nome EXPECT (expressão) [ON VIOLATION DROP ROW | FAIL UPDATE]``):
- sem ON VIOLATION: só registra quantas linhas violaram (aviso);
- DROP ROW: descarta as linhas que violam (e, com quarentena ligada, guarda-as em ``<tabela>_quarentena``);
- FAIL UPDATE: se alguma linha violar, o dataset falha e os que dependem dele não rodam.
Uma linha viola quando a expressão dá falso **ou nulo**.

Tudo passa pelo gateway SQL com as permissões do dono do pipeline: GRANTs, filtros de linha e máscaras valem.
"""
from __future__ import annotations

import copy
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import sqlglot
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlglot import exp

from . import audit
from . import catalog as cat_mod
from .config import get_settings
from .connectors.writer import write_spark_df
from .models import Connector, ConnectorRun, Pipeline, PipelineRun, User
from .permissions import Principal, can_on_schema, can_on_table
from .spark import get_spark
from .sqlgateway import Gateway, GatewayError
from .executor import make_columns_provider, refresh_columns


class PipelineError(ValueError):
    pass


KINDS = {"MATERIALIZED VIEW": "materialized_view", "LIVE TABLE": "materialized_view",
         "STREAMING TABLE": "streaming_table", "STREAMING LIVE TABLE": "streaming_table",
         "TEMPORARY VIEW": "temporary_view", "TEMPORARY LIVE VIEW": "temporary_view", "VIEW": "temporary_view"}


@dataclass
class Expectation:
    name: str
    expr: str
    action: str = "warn"  # warn | drop | fail


@dataclass
class Dataset:
    name: str               # como escrito
    full_name: str          # catalogo.schema.tabela
    kind: str               # materialized_view | streaming_table | temporary_view
    select_sql: str
    expectations: list[Expectation] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    cluster_by: list[str] = field(default_factory=list)
    comment: str | None = None
    streams: dict[str, str] = field(default_factory=dict)   # marcador → origem (STREAM)
    depends_on: list[str] = field(default_factory=list)     # datasets do pipeline
    sources: list[str] = field(default_factory=list)        # tabelas de fora do pipeline
    line: int = 1


# ----------------------------------------------------------------------------- leitura do texto
def _strip_comments(sql: str) -> str:
    out, i, q = [], 0, None
    while i < len(sql):
        ch = sql[i]
        if q:
            out.append(ch)
            if ch == q:
                q = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            q = ch
            out.append(ch); i += 1
            continue
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = len(sql) if j < 0 else j
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            out.append(" " * ((len(sql) if j < 0 else j + 2) - i))
            i = len(sql) if j < 0 else j + 2
            continue
        out.append(ch); i += 1
    return "".join(out)


def _split_top(text: str, sep: str) -> list[tuple[int, str]]:
    """Divide por `sep` fora de aspas e parênteses. Devolve (posição inicial, trecho)."""
    parts, depth, q, start = [], 0, None, 0
    for i, ch in enumerate(text):
        if q:
            if ch == q:
                q = None
            continue
        if ch in ("'", '"', "`"):
            q = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append((start, text[start:i]))
            start = i + 1
    parts.append((start, text[start:]))
    return parts


def _balanced(text: str, pos: int) -> tuple[str, int]:
    """Conteúdo entre o parêntese em `pos` e o que fecha. Devolve (conteúdo, posição após o fechamento)."""
    depth, q = 0, None
    for i in range(pos, len(text)):
        ch = text[i]
        if q:
            if ch == q:
                q = None
            continue
        if ch in ("'", '"', "`"):
            q = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[pos + 1:i], i + 1
    raise PipelineError("parêntese sem fechamento")


_HEAD = re.compile(r"\s*CREATE\s+(?:OR\s+(?:REFRESH|REPLACE)\s+)?"
                   r"(MATERIALIZED\s+VIEW|STREAMING\s+LIVE\s+TABLE|STREAMING\s+TABLE|LIVE\s+TABLE|"
                   r"TEMPORARY\s+LIVE\s+VIEW|TEMPORARY\s+VIEW|VIEW)\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.`]+)", re.I)
_CONSTRAINT = re.compile(r"\s*CONSTRAINT\s+(\w+)\s+EXPECT\s*", re.I)


def _ident_list(text: str) -> list[str]:
    return [p.strip().strip("`").lower() for _, p in _split_top(text, ",") if p.strip()]


def _qualify(name: str, catalog: str, schema: str) -> str:
    parts = [p.strip("`").lower() for p in name.split(".")]
    if parts and parts[0] == "live":  # sintaxe antiga do DLT: LIVE.tabela
        parts = parts[1:]
    if len(parts) == 1:
        return f"{catalog}.{schema}.{parts[0]}"
    if len(parts) == 2:
        return f"{catalog}.{parts[0]}.{parts[1]}"
    if len(parts) == 3:
        return ".".join(parts)
    raise PipelineError(f"nome inválido: {name}")


def _check_expectation(expr: str, name: str) -> None:
    """A expressão roda sobre o resultado do dataset: não pode ler outras tabelas (isso furaria o gateway)."""
    try:
        node = sqlglot.parse_one(expr, read="spark")
    except sqlglot.errors.ParseError as e:
        raise PipelineError(f"expectativa {name}: expressão inválida ({e})") from e
    if any(isinstance(n, (exp.Select, exp.Subquery, exp.Table)) for n in node.walk()):
        raise PipelineError(f"expectativa {name}: use só colunas do próprio dataset (sem subconsultas)")


def parse(definition: str, catalog: str, schema: str) -> list[Dataset]:
    text = _strip_comments(definition or "")
    datasets: list[Dataset] = []
    for start, stmt in _split_top(text, ";"):
        if not stmt.strip():
            continue
        line = text[:start + len(stmt) - len(stmt.lstrip())].count("\n") + 1
        m = _HEAD.match(stmt)
        if not m:
            raise PipelineError(f"linha {line}: esperava CREATE MATERIALIZED VIEW, CREATE STREAMING TABLE ou "
                                f"CREATE TEMPORARY VIEW")
        kind = KINDS[re.sub(r"\s+", " ", m.group(1).upper())]
        raw_name = m.group(2)
        rest = stmt[m.end():]
        exps: list[Expectation] = []
        keys: list[str] = []
        cluster: list[str] = []
        comment = None
        pos = 0
        if rest.lstrip().startswith("("):
            pos = rest.index("(")
            inner, pos = _balanced(rest, pos)
            for _, item in _split_top(inner, ","):
                if not item.strip():
                    continue
                cm = _CONSTRAINT.match(item)
                if not cm:
                    continue  # definição de coluna: o tipo vem do SELECT
                after = item[cm.end():]
                if not after.startswith("("):
                    raise PipelineError(f"linha {line}: EXPECT precisa da expressão entre parênteses")
                expr, epos = _balanced(after, 0)
                tail = after[epos:].strip().upper()
                action = "warn"
                if tail:
                    if re.fullmatch(r"ON\s+VIOLATION\s+DROP\s+ROW", tail):
                        action = "drop"
                    elif re.fullmatch(r"ON\s+VIOLATION\s+FAIL\s+UPDATE", tail):
                        action = "fail"
                    else:
                        raise PipelineError(f"linha {line}: depois de EXPECT use ON VIOLATION DROP ROW ou FAIL UPDATE")
                _check_expectation(expr, cm.group(1))
                exps.append(Expectation(cm.group(1).lower(), expr.strip(), action))
        while True:
            seg = rest[pos:]
            stripped = seg.lstrip()
            off = pos + (len(seg) - len(stripped))
            up = stripped.upper()
            if up.startswith("COMMENT"):
                cmm = re.match(r"COMMENT\s+'((?:[^']|'')*)'", stripped, re.I)
                if not cmm:
                    raise PipelineError(f"linha {line}: COMMENT precisa de texto entre aspas simples")
                comment, pos = cmm.group(1).replace("''", "'"), off + cmm.end()
            elif re.match(r"KEYS\s*\(", up):
                inner, end = _balanced(stripped, stripped.index("("))
                keys, pos = _ident_list(inner), off + end
            elif re.match(r"CLUSTER\s+BY\s*\(", up):
                inner, end = _balanced(stripped, stripped.index("("))
                cluster, pos = _ident_list(inner), off + end
            elif re.match(r"(TBLPROPERTIES|PARTITIONED\s+BY)\s*\(", up):
                _, end = _balanced(stripped, stripped.index("("))
                pos = off + end
            elif re.match(r"AS\b", up):
                body = stripped[2:].strip()
                break
            else:
                raise PipelineError(f"linha {line}: esperava AS SELECT … (ou COMMENT, KEYS, CLUSTER BY) em {raw_name}")
        if not body:
            raise PipelineError(f"linha {line}: {raw_name} sem SELECT")
        streams: dict[str, str] = {}

        def _stream(mm: re.Match) -> str:
            ph = f"__stream_{len(streams)}"
            streams[ph] = mm.group(1)
            return ph
        body = re.sub(r"\bSTREAM\s*\(\s*([\w.`]+)\s*\)", _stream, body, flags=re.I)
        body = re.sub(r"\bLIVE\.", "", body, flags=re.I)
        if kind == "streaming_table" and not streams:
            raise PipelineError(f"linha {line}: STREAMING TABLE {raw_name} precisa ler ao menos uma origem com STREAM(tabela)")
        if kind != "streaming_table" and streams:
            raise PipelineError(f"linha {line}: STREAM(...) só pode ser usado em STREAMING TABLE")
        try:
            tree = sqlglot.parse_one(body, read="spark")
        except sqlglot.errors.ParseError as e:
            raise PipelineError(f"linha {line}: erro de sintaxe no SELECT de {raw_name}: "
                                f"{e.errors[0]['description'] if e.errors else e}") from e
        if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)):
            raise PipelineError(f"linha {line}: {raw_name} precisa ser AS SELECT …")
        datasets.append(Dataset(name=raw_name.strip("`"), full_name=_qualify(raw_name, catalog, schema), kind=kind,
                                select_sql=body, expectations=exps, keys=keys, cluster_by=cluster, comment=comment,
                                streams=streams, line=line))
    if not datasets:
        raise PipelineError("o pipeline não tem nenhuma declaração")
    names = [d.full_name for d in datasets]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise PipelineError(f"dataset declarado duas vezes: {', '.join(sorted(dup))}")
    by_name = {d.full_name: d for d in datasets}
    for d in datasets:
        tree = sqlglot.parse_one(d.select_sql, read="spark")
        ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
        refs: list[str] = []
        for t in tree.find_all(exp.Table):
            nm = ".".join(p for p in (t.catalog, t.db, t.name) if p)
            if not nm or nm.lower() in ctes:
                continue
            refs.append(d.streams.get(nm, nm))
        for r in refs:
            fq = _qualify(r, catalog, schema)
            if fq == d.full_name:
                raise PipelineError(f"{d.name} lê dele mesmo")
            if fq in by_name:
                if fq not in d.depends_on:
                    d.depends_on.append(fq)
            elif fq not in d.sources:
                d.sources.append(fq)
        if d.kind == "streaming_table":
            for ph, src in d.streams.items():
                fq = _qualify(src, catalog, schema)
                if fq in by_name and by_name[fq].kind == "materialized_view":
                    raise PipelineError(f"{d.name}: STREAM({src}) precisa ler uma STREAMING TABLE ou uma tabela "
                                        "com _ingested_at (bronze), não uma MATERIALIZED VIEW")
    order(datasets)  # valida ciclos
    return datasets


def order(datasets: list[Dataset]) -> list[list[Dataset]]:
    """Ordem de execução em níveis (cada nível só depende dos anteriores). Erro se houver ciclo."""
    pending = {d.full_name: set(d.depends_on) for d in datasets}
    by = {d.full_name: d for d in datasets}
    levels: list[list[Dataset]] = []
    done: set[str] = set()
    while pending:
        ready = sorted(n for n, deps in pending.items() if deps <= done)
        if not ready:
            raise PipelineError("dependência circular entre: " + ", ".join(sorted(pending)))
        levels.append([by[n] for n in ready])
        done |= set(ready)
        for n in ready:
            pending.pop(n)
    return levels


def graph(pl: Pipeline, last_stats: dict | None = None) -> dict[str, Any]:
    """Grafo para a tela: datasets em níveis, origens externas e a situação da última execução."""
    try:
        ds = parse(pl.definition, pl.catalog, pl.target_schema)
        levels = order(ds)
    except PipelineError as e:
        return {"error": str(e), "nodes": [], "edges": [], "sources": []}
    stats = (last_stats or {}).get("datasets", {})
    nodes, edges, sources = [], [], set()
    for li, lvl in enumerate(levels):
        for d in lvl:
            nodes.append({"id": d.full_name, "name": d.name, "kind": d.kind, "level": li + 1, "keys": d.keys,
                          "comment": d.comment, "expectations": [e.__dict__ for e in d.expectations],
                          "line": d.line, "last": stats.get(d.full_name)})
            for dep in d.depends_on:
                edges.append({"from": dep, "to": d.full_name, "stream": dep in {_qualify(s, pl.catalog, pl.target_schema)
                                                                              for s in d.streams.values()}})
            for s in d.sources:
                sources.add(s)
                edges.append({"from": s, "to": d.full_name, "stream": s in {_qualify(x, pl.catalog, pl.target_schema)
                                                                          for x in d.streams.values()}})
    return {"error": None, "nodes": nodes, "edges": edges, "sources": sorted(sources)}


# ----------------------------------------------------------------------------- execução
def _owner_principal(db: Session, pl: Pipeline, fallback: str | None) -> Principal:
    u = db.get(User, pl.owner_id) if pl.owner_id else None
    if u is None and fallback:
        u = db.execute(select(User).where(User.username == fallback)).scalar()
    if u is None or not u.is_active:
        raise PipelineError("o dono do pipeline está inativo ou não existe; defina outro dono")
    return Principal.from_user(u, ip="pipeline")


def _select_for(d: Dataset, temp_views: dict[str, Dataset], catalog: str, schema: str,
                stream_filter: dict[str, str] | None) -> str:
    """SELECT final do dataset: views temporárias viram subconsultas; STREAM(x) vira x filtrado pela marca."""
    tree = sqlglot.parse_one(d.select_sql, read="spark")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for t in list(tree.find_all(exp.Table)):
        nm = ".".join(p for p in (t.catalog, t.db, t.name) if p)
        if not nm or nm.lower() in ctes:
            continue
        alias = t.alias or t.name
        if nm in d.streams:
            src = _qualify(d.streams[nm], catalog, schema)
            cond = (stream_filter or {}).get(nm)
            sub = f"(SELECT * FROM {src}{(' WHERE ' + cond) if cond else ''}) AS {alias if t.alias else src.split('.')[-1]}"
            t.replace(sqlglot.parse_one(f"SELECT * FROM {sub}", read="spark").find(exp.Subquery))
            continue
        fq = _qualify(nm, catalog, schema)
        if fq in temp_views:
            inner = _select_for(temp_views[fq], temp_views, catalog, schema, None)
            t.replace(exp.Subquery(this=sqlglot.parse_one(inner, read="spark"), alias=exp.TableAlias(this=exp.to_identifier(alias))))
        else:
            t.replace(exp.Table(this=exp.to_identifier(fq.split(".")[2]), db=exp.to_identifier(fq.split(".")[1]),
                                catalog=exp.to_identifier(fq.split(".")[0]),
                                alias=exp.TableAlias(this=exp.to_identifier(alias)) if t.alias else None))
    return tree.sql(dialect="spark")


def _quote_ts(v: str) -> str:
    return "TIMESTAMP '" + v.replace("'", "") + "'"


def run_pipeline(db: Session, run_id: int) -> PipelineRun:
    run = db.get(PipelineRun, run_id)
    if run is None:
        raise PipelineError("execução não encontrada")
    pl = db.get(Pipeline, run.pipeline_id)
    run.status, run.started_at = "running", datetime.now(timezone.utc)
    db.commit()
    lines: list[str] = []

    def log(msg: str) -> None:
        lines.append(f"{datetime.now().strftime('%H:%M:%S')} {msg}")
        run.log = "\n".join(lines[-500:])
        db.commit()

    stats: dict[str, Any] = {"datasets": {}}
    try:
        p = _owner_principal(db, pl, run.requested_by)
        datasets = parse(pl.definition, pl.catalog, pl.target_schema)
        levels = order(datasets)
        temp_views = {d.full_name: d for d in datasets if d.kind == "temporary_view"}
        selected = None
        if run.only:  # o dataset escolhido e tudo que depende dele
            selected = {run.only}
            changed = True
            while changed:
                changed = False
                for d in datasets:
                    if d.full_name not in selected and set(d.depends_on) & selected:
                        selected.add(d.full_name)
                        changed = True
        spark = get_spark(db, key=f"pipeline:{pl.id}")
        fmt = get_settings().table_format
        state = dict(pl.state or {})
        failed: set[str] = set()
        log(f"pipeline {pl.name}: {len(datasets)} dataset(s) em {len(levels)} nível(is)"
            + (" — carga completa" if run.full_refresh else ""))
        for lvl in levels:
            for d in lvl:
                st: dict[str, Any] = {"kind": d.kind, "status": "skipped", "rows_written": 0, "expectations": []}
                stats["datasets"][d.full_name] = st
                if d.kind == "temporary_view":
                    st["status"] = "view"
                    continue
                if selected is not None and d.full_name not in selected:
                    st["status"] = "not_selected"
                    continue
                if set(d.depends_on) & failed:
                    st["error"] = "não rodou: depende de um dataset que falhou"
                    failed.add(d.full_name)
                    log(f"{d.name}: pulado (depende de {', '.join(sorted(set(d.depends_on) & failed))})")
                    continue
                t0 = time.time()
                try:
                    _run_dataset(db, spark, pl, d, p, temp_views, state, run.full_refresh, fmt, st, log)
                    st["status"] = "success"
                except Exception as e:  # noqa: BLE001
                    db.rollback()
                    st["status"], st["error"] = "failed", str(e)[:2000]
                    failed.add(d.full_name)
                    log(f"{d.name}: FALHOU — {str(e)[:500]}")
                st["duration_ms"] = int((time.time() - t0) * 1000)
                run.stats = copy.deepcopy(stats)  # cópia profunda: o SQLAlchemy só grava o JSON se o valor mudar
                db.commit()
        pl.state = state
        ran = [s for s in stats["datasets"].values() if s["status"] in ("success", "failed")]
        run.status = "failed" if ran and all(s["status"] == "failed" for s in ran) else ("partial" if failed else "success")
        run.error = None if not failed else f"{len(failed)} dataset(s) com falha"
    except Exception as e:  # noqa: BLE001
        db.rollback()
        run = db.get(PipelineRun, run_id)
        run.status, run.error = "failed", str(e)[:4000]
        lines.append(f"ERRO: {e}")
    run.stats = copy.deepcopy(stats)
    run.finished_at = datetime.now(timezone.utc)
    run.log = "\n".join(lines[-500:])
    db.commit()
    audit.record(db, category="connector", action="pipeline_run", username=run.requested_by or "scheduler",
                 object_type="pipeline", object_name=pl.name,
                 result="success" if run.status == "success" else "error",
                 detail={"run_id": run.id, "status": run.status, "trigger": run.trigger,
                         "datasets": {k: v.get("status") for k, v in stats.get("datasets", {}).items()}})
    return run


def _run_dataset(db: Session, spark, pl: Pipeline, d: Dataset, p: Principal, temp_views: dict[str, Dataset],
                 state: dict, full_refresh: bool, fmt: str, st: dict, log) -> None:
    from pyspark.sql import functions as F
    c, s, n = d.full_name.split(".")
    sch = cat_mod.get_schema(db, c, s)
    if sch is None:
        raise PipelineError(f"schema {c}.{s} não existe; crie com CREATE SCHEMA {c}.{s}")
    existing = cat_mod.get_table(db, c, s, n)
    if existing is None and not can_on_schema(db, p, sch, "CREATE_TABLE"):
        raise PipelineError(f"o dono do pipeline não tem CREATE_TABLE em {c}.{s}")
    if existing is not None and not can_on_table(db, p, existing, "MODIFY"):
        raise PipelineError(f"o dono do pipeline não tem MODIFY em {d.full_name}")
    gw = Gateway(db, p, default_catalog=pl.catalog, default_schema=pl.target_schema,
                 columns_provider=make_columns_provider(db))
    streaming = d.kind == "streaming_table"
    wm_key = d.full_name
    marks = (state.get(wm_key) or {}) if not full_refresh else {}
    stream_filter: dict[str, str] = {}
    upper: dict[str, str] = {}
    if streaming:
        for ph, src in d.streams.items():
            fq = _qualify(src, pl.catalog, pl.target_schema)
            plan_hi = gw.plan(f"SELECT CAST(max(_ingested_at) AS STRING) AS hi FROM {fq}")
            hi = spark.sql(plan_hi.statement).collect()[0][0]
            if hi is None:
                stream_filter[ph] = "1 = 0"  # origem vazia
                continue
            upper[fq] = hi
            lo = marks.get(fq)
            stream_filter[ph] = (f"_ingested_at > {_quote_ts(lo)} AND " if lo else "") + f"_ingested_at <= {_quote_ts(hi)}"
    sql = _select_for(d, temp_views, pl.catalog, pl.target_schema, stream_filter)
    try:
        plan = gw.plan(sql)
    except GatewayError as e:
        raise PipelineError(f"SELECT de {d.name}: {e}") from e
    df = spark.sql(plan.statement)
    st["sources"] = [t for t in plan.tables if t != d.full_name]
    # expectativas: uma passada para contar violações
    total = None
    if d.expectations:
        aggs = ["count(*) AS _total"] + [f"sum(CASE WHEN coalesce(({e.expr}), false) THEN 0 ELSE 1 END) AS `_e{i}`"
                                         for i, e in enumerate(d.expectations)]
        row = df.selectExpr(*aggs).collect()[0]
        total = int(row["_total"] or 0)
        for i, e in enumerate(d.expectations):
            bad = int(row[f"_e{i}"] or 0)
            st["expectations"].append({"name": e.name, "action": e.action, "failed": bad, "passed": total - bad,
                                       "pct_passed": round(100.0 * (total - bad) / total, 2) if total else 100.0})
            if bad:
                log(f"{d.name}: expectativa {e.name} ({e.action}) violada por {bad} de {total} linha(s)")
        fails = [x for x in st["expectations"] if x["action"] == "fail" and x["failed"]]
        if fails:
            raise PipelineError("expectativa FAIL UPDATE violada: " +
                                ", ".join(f"{x['name']} ({x['failed']} linha(s))" for x in fails))
        drops = [e for e in d.expectations if e.action == "drop"]
        if drops:
            ok_expr = " AND ".join(f"coalesce(({e.expr}), false)" for e in drops)
            if pl.quarantine and any(x["failed"] for x in st["expectations"] if x["action"] == "drop"):
                viol = "filter(array(" + ", ".join(
                    f"CASE WHEN coalesce(({e.expr}), false) THEN NULL ELSE '{e.name}' END" for e in drops) + "), x -> x IS NOT NULL)"
                bad_df = df.where(f"NOT ({ok_expr})").withColumn("_expectativas_violadas", F.expr(viol)) \
                    .withColumn("_quarentena_em", F.current_timestamp())
                qt = cat_mod.ensure_table(db, c, s, f"{n}_quarentena", created_by=p.username,
                                          comment=f"Linhas rejeitadas pelas expectativas de {d.full_name}")
                db.commit()
                nq = write_spark_df(spark, bad_df, qt.location, fmt=fmt, mode="append")
                refresh_columns(db, qt)
                st["quarantined"] = nq
            df = df.where(ok_expr)
    if streaming:
        df = df.withColumn("_ingested_at", F.current_timestamp())
    tbl = existing or cat_mod.ensure_table(db, c, s, n, created_by=p.username, comment=d.comment)
    if d.comment and not tbl.comment:
        tbl.comment = d.comment
    db.commit()
    if streaming and not full_refresh:
        mode = "merge" if d.keys else "append"
    else:
        mode = "merge" if (d.keys and not full_refresh and existing is not None) else "overwrite"
    written = write_spark_df(spark, df, tbl.location, fmt=fmt, mode=mode, merge_keys=d.keys or None)
    refresh_columns(db, tbl)
    tbl.properties = {**(tbl.properties or {}), "pipeline": pl.name, "clustering_columns": d.cluster_by}
    db.commit()
    st["rows_written"] = written
    st["mode"] = mode
    if total is not None:
        st["rows_in"] = total
    if streaming:
        state[wm_key] = {**marks, **upper}
    try:
        from .lineage import record_select
        record_select(db, sql, d.full_name, via=f"pipeline:{pl.name}", default_catalog=pl.catalog,
                      default_schema=pl.target_schema)
    except Exception:  # linhagem é auxiliar: não derruba o pipeline
        pass
    log(f"{d.name}: {written} linha(s) gravada(s) ({mode})")


# ----------------------------------------------------------------------------- fila e gatilhos
def queue(db: Session, pl: Pipeline, *, trigger: str = "manual", requested_by: str | None = None,
          full_refresh: bool = False, only: str | None = None) -> PipelineRun:
    active = db.execute(select(PipelineRun).where(PipelineRun.pipeline_id == pl.id,
                                                  PipelineRun.status.in_(["queued", "running"]))).scalar()
    if active is not None:
        return active
    r = PipelineRun(pipeline_id=pl.id, trigger=trigger, requested_by=requested_by, full_refresh=full_refresh, only=only)
    db.add(r)
    db.commit()
    return r


def due_by_connectors(db: Session) -> list[Pipeline]:
    """Pipelines cujos conectores de gatilho terminaram com sucesso depois da última execução do pipeline."""
    out = []
    for pl in db.execute(select(Pipeline).where(Pipeline.enabled.is_(True))).scalars():
        ids = [int(i) for i in (pl.trigger_connector_ids or [])]
        if not ids:
            continue
        last = db.execute(select(PipelineRun.created_at).where(PipelineRun.pipeline_id == pl.id)
                          .order_by(PipelineRun.id.desc()).limit(1)).scalar()
        q = select(ConnectorRun.id).where(ConnectorRun.connector_id.in_(ids), ConnectorRun.status == "success")
        if last is not None:
            q = q.where(ConnectorRun.finished_at > last)
        if db.execute(q.limit(1)).first():
            out.append(pl)
    return out
