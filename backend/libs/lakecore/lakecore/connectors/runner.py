"""Execução de conectores: chamado pelo Dagster (produção) ou pela API (modo inline no dev)."""
from __future__ import annotations

import traceback
import uuid
from datetime import datetime, timezone
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..catalog import ensure_table, norm_ident
from ..config import get_settings
from ..executor import refresh_columns
from ..models import Connector, ConnectorRun, ConnectorState, Credential
from ..spark import get_spark
from ..vault import read_credential
from .http_source import HttpSource
from .jdbc_source import read_table, test_connection
from ..ingest.executor import Cancelled, Paused
from .writer import WriteError, records_to_frame, snapshot_date, write_frame, write_spark_df


class RunLogger:
    def __init__(self, db: Session, run: ConnectorRun):
        self.db, self.run, self.lines = db, run, []

    def __call__(self, msg: str) -> None:
        line = f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {msg}"
        self.lines.append(line)
        self.run.log = "\n".join(self.lines[-2000:])
        self.db.commit()


def _secret(db: Session, conn: Connector | None, credential_id: int | None = None) -> dict[str, Any]:
    cid = credential_id or (conn.credential_id if conn else None)
    if not cid:
        return {}
    cred = db.get(Credential, cid)
    return read_credential(db, cred) if cred else {}


def _state(db: Session, connector_id: int, stream: str) -> ConnectorState:
    st = db.get(ConnectorState, (connector_id, stream))
    if st is None:
        st = ConnectorState(connector_id=connector_id, stream=stream)
        db.add(st)
        db.flush()
    return st


def stream_table_name(conn: Connector, name: str) -> str:
    return norm_ident(f"{conn.table_prefix or ''}{name}", "nome de tabela")


def run_connector(db: Session, run_id: int) -> ConnectorRun:
    run = db.get(ConnectorRun, run_id)
    if run is None:
        raise ValueError(f"execução {run_id} não existe")
    conn = db.get(Connector, run.connector_id)
    run.status, run.control = "running", None
    run.started_at = run.started_at or datetime.now(timezone.utc)
    run.finished_at, run.not_before = None, None
    db.commit()
    log = RunLogger(db, run)
    batch_id = f"{run.id}-{uuid.uuid4().hex[:8]}"
    fmt = get_settings().table_format
    full_refresh = bool((run.stats or {}).get("full_refresh"))
    snap = snapshot_date()
    total_rows, total_pages, stats = 0, 0, {}
    try:
        log(f"início do conector '{conn.name}' ({conn.kind}), lote {batch_id}"
            + (" — carga completa (ignora a marca d'água)" if full_refresh else ""))
        secret = _secret(db, conn)
        spark = get_spark(db, key=f"connector:{conn.id}")
        if conn.kind == "http":
            transport = None
            if conn.config.get("demo"):  # dados de exemplo: transporte HTTP simulado, resto do conector é o real
                from ..demo_universe import transport as demo_transport
                transport = demo_transport()
            src = HttpSource(conn.config, secret, log=log, transport=transport)
            try:
                eps = conn.config.get("endpoints", [])
                if (run.stats or {}).get("streams"):  # execução só de alguns endpoints (sintaxe multi-alvo)
                    from ..conventions import multi_target
                    keep = set(multi_target([e.get("name") for e in eps], run.stats["streams"], include_hidden=True))
                    eps = [e for e in eps if e.get("name") in keep]
                if (conn.config.get("execution") or {}).get("landing", True):
                    from ..ingest.executor import run_http
                    stats, total_rows, total_pages = run_http(
                        db, run, conn, src, spark, eps=eps, fmt=fmt, snapshot=snap, full_refresh=full_refresh,
                        log=log, lineage=_lineage, table_name=stream_table_name)
                else:
                    stats, total_rows, total_pages = _run_http_direct(db, run, conn, src, spark, eps, fmt=fmt, snap=snap,
                                                                      batch_id=batch_id, full_refresh=full_refresh, log=log)
            finally:
                src.close()
        elif conn.kind in ("files", "events"):
            from .file_source import run_files, run_events
            from ..storage import base_path, storage_for_catalog
            cfg = conn.config or {}
            name = cfg.get("target_table") or conn.name
            tbl = ensure_table(db, conn.target_catalog, conn.target_schema, stream_table_name(conn, name),
                               created_by=f"connector:{conn.name}", source_connector_id=conn.id,
                               create_schema_if_missing=True)
            db.commit()
            if conn.kind == "files":
                _lineage(db, tbl, f"files:{cfg.get('source')}", conn)
                st = run_files(db, conn, tbl, spark, fmt_table=fmt, batch_id=batch_id, run_id=run.id,
                               full_refresh=full_refresh, log=log)
            else:
                _lineage(db, tbl, f"events:{cfg.get('topic')}", conn)
                cat = tbl.schema.catalog
                ckpt = f"{base_path(storage_for_catalog(db, cat))}/_checkpoints/connector_{conn.id}"
                if full_refresh:
                    log("carga completa em eventos: o checkpoint é mantido (os eventos já lidos não voltam)")
                st = run_events(db, conn, tbl, spark, secret, checkpoint=ckpt, fmt_table=fmt, log=log)
            stats[name] = st
            total_rows += st["rows"]
            total_pages += st.get("files", 0)
        elif conn.kind == "jdbc":
            for t in conn.config.get("tables", []):
                stream = t.get("target_table") or t["name"].split(".")[-1]
                tbl = ensure_table(db, conn.target_catalog, conn.target_schema, stream_table_name(conn, stream),
                                   created_by=f"connector:{conn.name}", source_connector_id=conn.id,
                                   create_schema_if_missing=True)
                db.commit()
                _lineage(db, tbl, f"db:{conn.name}/{t['name']}", conn)
                state = _state(db, conn.id, stream)
                mode = t.get("write_mode") or conn.write_mode
                use_wm = mode in ("append", "merge") and not full_refresh
                df = read_table(spark, conn.config, secret, t, state.watermark if use_wm else None)
                from pyspark.sql import functions as F
                df = (df.withColumn("_source", F.lit(conn.name)).withColumn("_stream", F.lit(stream))
                      .withColumn("_batch_id", F.lit(batch_id)).withColumn("_ingested_at", F.current_timestamp()))
                n = write_spark_df(spark, df, tbl.location, fmt=fmt, mode=mode, merge_keys=t.get("merge_keys"), snapshot=snap)
                if t.get("incremental_column") and n:
                    mx = df.agg(F.max(t["incremental_column"]).alias("m")).collect()[0]["m"]
                    if mx is not None:
                        state.watermark = str(mx)
                refresh_columns(db, tbl)
                db.commit()
                log(f"{stream}: {n} linhas gravadas em {tbl.full_name}")
                stats[stream] = {"rows": n, "table": tbl.full_name, "watermark": state.watermark, "mode": mode}
                total_rows += n
        else:
            raise ValueError(f"tipo de conector desconhecido: {conn.kind}")
        run.status, run.error = "success", None
        log(f"fim: {total_rows} registros, {total_pages} páginas")
    except Paused:
        db.rollback()
        db.expire_all()  # a sessão não expira no commit: relê control/status gravados por outras sessões
        run = db.get(ConnectorRun, run_id)
        run.status, run.control, run.worker = "paused", None, None
        prog = run.progress or {}
        run.pages, run.rows = int(prog.get("pages") or 0), int(prog.get("loaded_records") or 0)
        log.run = run
        log("pausado pela tela; o checkpoint ficou salvo — use Continuar para seguir da última página")
        db.commit()
        return run
    except Cancelled:
        db.rollback()
        db.expire_all()  # a sessão não expira no commit: relê control/status gravados por outras sessões
        run = db.get(ConnectorRun, run_id)
        log.run = run
        log("cancelado pela tela")
        try:
            from ..ingest.executor import cancel_cleanup
            cancel_cleanup(db, get_spark(db, key=f"connector:{conn.id}"), run, fmt, log)
        except Exception as ce:  # noqa: BLE001 — a próxima execução tenta desfazer de novo
            db.rollback()
            log(f"não foi possível desfazer agora ({ce}); a próxima execução desfaz")
        run.status, run.control = "cancelled", None
    except Exception as e:  # registra e deixa o orquestrador saber
        db.rollback()
        db.expire_all()  # a sessão não expira no commit: relê control/status gravados por outras sessões
        run = db.get(ConnectorRun, run_id)
        run.error = f"{type(e).__name__}: {e}"
        log.run = run
        log(f"ERRO: {e}")
        log(traceback.format_exc(limit=5))
        prog = run.progress or {}
        run.pages, run.rows = int(prog.get("pages") or 0), int(prog.get("loaded_records") or 0)
        if _retry_later(db, run, conn, e, log):
            db.commit()
            return run
        run.status = "failed"
    run.finished_at = datetime.now(timezone.utc)
    if full_refresh:
        stats["full_refresh"] = True
    keep = {k: v for k, v in (run.stats or {}).items() if k in ("streams", "reprocess_of", "rolled_back")}
    run.rows, run.pages, run.stats = total_rows, total_pages, {**keep, **stats}
    db.commit()
    audit.record(db, category="connector", action="connector_run", username=run.requested_by or "scheduler",
                 object_type="connector", object_name=conn.name, result="success" if run.status == "success" else "error",
                 detail={"run_id": run.id, "rows": total_rows, "error": run.error})
    return run


def _retry_later(db: Session, run: ConnectorRun, conn: Connector, err: Exception, log: RunLogger) -> bool:
    """Falha de rede/API/Spark com checkpoint: volta para a fila e continua da última página salva."""
    from datetime import timedelta
    from ..ingest.config import RETRY_BACKOFF_S, execution
    if conn is None or conn.kind != "http" or isinstance(err, (WriteError, ValueError)):
        return False
    if not (conn.config.get("execution") or {}).get("landing", True):
        return False
    max_attempts = int(execution(conn)["max_attempts"])
    if (run.attempt or 0) + 1 >= max_attempts:
        log(f"sem novas tentativas automáticas ({max_attempts} no total); use Retomar para continuar do checkpoint")
        return False
    wait = RETRY_BACKOFF_S[min(run.attempt or 0, len(RETRY_BACKOFF_S) - 1)]
    run.attempt = (run.attempt or 0) + 1
    run.status, run.worker = "queued", None
    run.not_before = datetime.now(timezone.utc) + timedelta(seconds=wait)
    run.trigger = "retry"
    log(f"nova tentativa automática {run.attempt + 1}/{max_attempts} em {wait // 60 or 1} min, a partir do checkpoint")
    return True


def _run_http_direct(db: Session, run: ConnectorRun, conn: Connector, src: HttpSource, spark, eps, *, fmt: str,
                     snap: str, batch_id: str, full_refresh: bool, log) -> tuple[dict, int, int]:
    """Caminho antigo, sem zona de pouso (execution.landing = false): grava direto a cada 5.000 registros."""
    stats: dict[str, Any] = {}
    total_rows = total_pages = 0
    for ep in eps:
        name = ep.get("target_table") or ep["name"]
        tbl = ensure_table(db, conn.target_catalog, conn.target_schema, stream_table_name(conn, name),
                           created_by=f"connector:{conn.name}", source_connector_id=conn.id,
                           create_schema_if_missing=True)
        db.commit()
        _lineage(db, tbl, f"api:{conn.name}/{ep['name']}", conn)
        state = _state(db, conn.id, ep["name"])
        mode = ep.get("write_mode") or conn.write_mode
        keys = ep.get("merge_keys") or conn.config.get("merge_keys")
        use_wm = mode in ("append", "merge") and not full_refresh
        first = {"v": True}
        written = {"n": 0}

        def on_batch(records, _tbl=tbl, _ep=ep, _mode=mode, _keys=keys):
            pdf = records_to_frame(records, source=conn.name, stream=_ep["name"], batch_id=batch_id,
                                   flatten_level=int(_ep.get("flatten_level", conn.config.get("flatten_level", 1))))
            m = _mode if first["v"] or _mode in ("append", "merge") else (
                "snapshot_append" if _mode == "snapshot" else "append")
            written["n"] += write_frame(spark, pdf, _tbl.location, fmt=fmt, mode=m, merge_keys=_keys, snapshot=snap)
            first["v"] = False
            log(f"{_ep['name']}: +{len(records)} registros gravados em {_tbl.full_name}")

        res = src.read_endpoint(ep, state.watermark if use_wm else None, on_batch)
        if res.watermark and mode in ("append", "merge"):
            state.watermark = res.watermark
        refresh_columns(db, tbl)
        db.commit()
        stats[ep["name"]] = {"rows": written["n"], "pages": res.pages, "table": tbl.full_name,
                             "watermark": state.watermark, "mode": mode, "keys": keys}
        total_rows += written["n"]
        total_pages += res.pages
    return stats, total_rows, total_pages


def test_http(config: dict[str, Any], secret: dict[str, Any], endpoint_name: str | None = None, n: int = 10) -> dict[str, Any]:
    transport = None
    if config.get("demo"):
        from ..demo_universe import transport as demo_transport
        transport = demo_transport()
    src = HttpSource(config, secret, transport=transport)
    try:
        eps = config.get("endpoints") or []
        if not eps:
            return {"ok": False, "error": "nenhum endpoint configurado"}
        ep = next((e for e in eps if e.get("name") == endpoint_name), eps[0])
        sample = src.sample(ep, n)
        return {"ok": True, "endpoint": ep.get("name"), "count": len(sample), "sample": sample}
    finally:
        src.close()


def test_jdbc(db: Session, config: dict[str, Any], secret: dict[str, Any]) -> dict[str, Any]:
    spark = get_spark(db, key="connector-test")
    return {"ok": True, "sample": test_connection(spark, config, secret)}


def _lineage(db: Session, tbl, source: str, conn: Connector) -> None:
    try:
        from ..lineage import record
        record(db, tbl.full_name, [source], via=f"connector:{conn.name}")
    except Exception:  # noqa: BLE001 — linhagem é auxiliar
        db.rollback()


def queue_run(db: Session, conn: Connector, *, trigger: str = "manual", requested_by: str | None = None,
              full_refresh: bool = False, streams: str | None = None) -> ConnectorRun:
    active = db.execute(select(ConnectorRun).where(ConnectorRun.connector_id == conn.id,
                                                   ConnectorRun.status.in_(["queued", "running", "paused"]))).scalar()
    if active is not None:
        return active
    run = ConnectorRun(connector_id=conn.id, trigger=trigger, requested_by=requested_by, status="queued",
                       stats={**({"full_refresh": True} if full_refresh else {}), **({"streams": streams} if streams else {})})
    db.add(run)
    db.commit()
    return run
