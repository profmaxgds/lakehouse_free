"""Executa os endpoints HTTP de uma execução pela zona de pouso, com checkpoint por página."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import ensure_table
from ..connectors.http_source import get_path
from ..executor import refresh_columns
from ..models import Connector, ConnectorRun, ConnectorState, IngestPage, IngestStream
from . import landing, loader
from .config import execution


class Paused(Exception):
    """A tela pediu para pausar: o checkpoint fica salvo e a execução continua depois."""


class Cancelled(Exception):
    """A tela pediu para cancelar."""


def _control(db: Session, run_id: int) -> str | None:
    return db.execute(select(ConnectorRun.control).where(ConnectorRun.id == run_id)).scalar()


def _expected_records(db: Session, conn: Connector, run_id: int) -> int | None:
    """Total esperado (para a previsão de término): o da última execução completa."""
    prev = db.execute(select(ConnectorRun.rows).where(ConnectorRun.connector_id == conn.id,
                                                      ConnectorRun.status == "success",
                                                      ConnectorRun.id != run_id)
                      .order_by(ConnectorRun.id.desc()).limit(1)).scalar()
    return int(prev) if prev else None


class Progress:
    """Mantém run.progress (lido pela tela) e o batimento do extrator."""

    def __init__(self, db: Session, run: ConnectorRun, streams_total: int, expected: int | None):
        self.db, self.run = db, run
        self.t0 = time.monotonic()
        self.base: dict[str, int] = {}
        self.data: dict[str, Any] = {"streams_total": streams_total, "streams_done": 0, "pages": 0, "records": 0,
                                     "raw_bytes": 0, "stored_bytes": 0, "loaded_records": 0, "expected_records": expected,
                                     "attempt": run.attempt or 0}
        self.last = 0.0

    def start_counts(self, streams: list[IngestStream]) -> None:
        for k in ("pages", "records", "raw_bytes", "stored_bytes", "loaded_records"):
            self.data[k] = sum(getattr(s, k) or 0 for s in streams)
        self.base = {"records": self.data["records"], "raw_bytes": self.data["raw_bytes"]}

    def update(self, *, force: bool = False, **kw: Any) -> None:
        self.data.update(kw)
        now = time.monotonic()
        if not force and now - self.last < 1.0:
            return
        self.last = now
        el = max(now - self.t0, 0.001)
        rec = self.data["records"] - self.base.get("records", 0)
        byt = self.data["raw_bytes"] - self.base.get("raw_bytes", 0)
        self.data["records_per_s"] = round(rec / el, 1)
        self.data["bytes_per_s"] = round(byt / el)
        exp = self.data.get("expected_records")
        rate = rec / el
        self.data["eta_s"] = int((exp - self.data["records"]) / rate) if exp and rate > 0 and exp > self.data["records"] else None
        self.data["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.run.progress = dict(self.data)
        self.run.heartbeat_at = datetime.now(timezone.utc)
        self.db.commit()


def _stream(db: Session, run: ConnectorRun, conn: Connector, name: str) -> IngestStream | None:
    return db.execute(select(IngestStream).where(IngestStream.run_id == run.id, IngestStream.stream == name)).scalar()


def rollback_abandoned(db: Session, spark, conn: Connector, fmt: str, log: Callable[[str], None],
                       *, keep_run: int | None = None) -> int:
    """Antes de uma execução nova: desfaz o que execuções falhas/canceladas deixaram pela metade (append)."""
    rows = db.execute(select(IngestStream).join(ConnectorRun, ConnectorRun.id == IngestStream.run_id)
                      .where(IngestStream.connector_id == conn.id,
                             ConnectorRun.status.in_(["failed", "cancelled"]),
                             IngestStream.status.not_in(["loaded", "rolled_back"]))).scalars().all()
    n = 0
    for st in rows:
        if keep_run and st.run_id == keep_run:
            continue
        if st.location:
            n += loader.rollback_stream(db, spark, st, st.location, fmt, log)
        else:
            st.status = "rolled_back"
            db.commit()
        r = db.get(ConnectorRun, st.run_id)
        r.stats = {**(r.stats or {}), "rolled_back": True}
        db.commit()
    return n


def _prepare_reprocess(db: Session, run: ConnectorRun, conn: Connector, eps: list[dict[str, Any]]) -> None:
    src_id = int(run.stats["reprocess_of"])
    if _stream(db, run, conn, eps[0]["name"]) if eps else None:
        return  # já preparado (retomada do próprio reprocessamento)
    srcs = db.execute(select(IngestStream).where(IngestStream.run_id == src_id)).scalars().all()
    if not srcs:
        raise ValueError(f"a execução {src_id} não tem páginas salvas para reprocessar")
    wanted = {e["name"] for e in eps}
    for s in srcs:
        if s.stream not in wanted:
            continue
        pages = db.execute(select(IngestPage).where(IngestPage.run_id == src_id, IngestPage.stream == s.stream)
                           .order_by(IngestPage.seq)).scalars().all()
        if any(p.status == "expired" for p in pages):
            raise ValueError(f"as páginas de {s.stream} da execução {src_id} já foram apagadas pela retenção")
        db.add(IngestStream(run_id=run.id, connector_id=conn.id, stream=s.stream, mode=s.mode, status="extracted",
                            extract_done=True, pages=s.pages, records=s.records, raw_bytes=s.raw_bytes,
                            stored_bytes=s.stored_bytes, resume={"reprocess_of": src_id}))
        for p in pages:
            db.add(IngestPage(run_id=run.id, connector_id=conn.id, stream=s.stream, seq=p.seq, path=p.path,
                              records=p.records, raw_bytes=p.raw_bytes, stored_bytes=p.stored_bytes, status="landed"))
    db.commit()


def _guard(it, prog: "Progress"):
    """Repassa as páginas; numa falha da API, grava o progresso exato antes de subir o erro."""
    try:
        yield from it
    except Exception:
        try:
            prog.update(force=True, phase="falhou")
        except Exception:  # noqa: BLE001 — sessão já inválida
            pass
        raise


def run_http(db: Session, run: ConnectorRun, conn: Connector, src, spark, *, eps: list[dict[str, Any]], fmt: str,
             snapshot: str, full_refresh: bool, log: Callable[[str], None], lineage: Callable[..., None],
             table_name: Callable[[Connector, str], str]) -> tuple[dict[str, Any], int, int]:
    exe = execution(conn)
    batch_bytes = int(exe["load_batch_mb"]) * 1048576
    reprocess = bool((run.stats or {}).get("reprocess_of"))
    st_storage = landing.storage_for(db, conn)
    root = landing.connector_root(db, conn)
    resuming = db.execute(select(IngestStream.id).where(IngestStream.run_id == run.id).limit(1)).scalar() is not None
    if not resuming and not reprocess:
        rollback_abandoned(db, spark, conn, fmt, log)
    if reprocess:
        _prepare_reprocess(db, run, conn, eps)
        eps = [e for e in eps if _stream(db, run, conn, e["name"])]
        log(f"reprocessando as páginas salvas da execução {run.stats['reprocess_of']} (sem chamar a API)")
    elif resuming:
        log(f"retomando do checkpoint (tentativa {run.attempt + 1})")
    prog = Progress(db, run, len(eps), _expected_records(db, conn, run.id))
    prog.start_counts(list(db.execute(select(IngestStream).where(IngestStream.run_id == run.id)).scalars()))
    stats: dict[str, Any] = {}
    total_rows = total_pages = 0
    done_streams = 0

    for ep in eps:
        name = ep.get("target_table") or ep["name"]
        mode = ep.get("write_mode") or conn.write_mode
        keys = ep.get("merge_keys") or conn.config.get("merge_keys")
        flat = int(ep.get("flatten_level", conn.config.get("flatten_level", 1)))
        tbl = ensure_table(db, conn.target_catalog, conn.target_schema, table_name(conn, name),
                           created_by=f"connector:{conn.name}", source_connector_id=conn.id,
                           create_schema_if_missing=True)
        db.commit()
        lineage(db, tbl, f"api:{conn.name}/{ep['name']}", conn)
        state = db.get(ConnectorState, (conn.id, ep["name"]))
        if state is None:
            state = ConnectorState(connector_id=conn.id, stream=ep["name"])
            db.add(state)
            db.flush()
        use_wm = mode in ("append", "merge") and not full_refresh and not reprocess
        stream = _stream(db, run, conn, ep["name"])
        if stream is None:
            wm_in = state.watermark if use_wm else None
            stream = IngestStream(run_id=run.id, connector_id=conn.id, stream=ep["name"], mode=mode,
                                  table_name=tbl.full_name, location=tbl.location, resume={"wm_in": wm_in},
                                  watermark=wm_in, status="extracting")
            db.add(stream)
            db.commit()
        stream.table_name, stream.location, stream.mode = tbl.full_name, tbl.location, mode
        db.commit()
        if stream.status == "loaded":
            done_streams += 1
            stats[ep["name"]] = {"rows": stream.loaded_records, "pages": stream.pages, "table": tbl.full_name,
                                 "watermark": state.watermark, "mode": mode, "keys": keys}
            total_rows += stream.loaded_records
            total_pages += stream.pages
            continue
        wm_in = (stream.resume or {}).get("wm_in")
        inc_field = (ep.get("incremental") or {}).get("field")
        loader.recover(db, spark, stream, tbl.location, fmt, log)

        def load_now(pages: list[IngestPage], *, final_mode: str | None = None) -> int:
            bid = f"{run.id}-{uuid.uuid4().hex[:8]}"
            prog.update(force=True, phase="carregando", stream=ep["name"])
            n = loader.load(db, spark, stream, pages, location=tbl.location, fmt=fmt, mode=final_mode or mode,
                            keys=keys, snapshot=snapshot, source=conn.name, flatten_level=flat, batch_id=bid, log=log)
            prog.data["loaded_records"] += n
            return n

        # ---------------------------------------------------------------- extração
        if not stream.extract_done:
            resume = (stream.resume or {}).get("state") if stream.pages else None
            seq = stream.pages
            if seq:
                log(f"{ep['name']}: continuando depois da página {seq} ({stream.records} registros já salvos)")
            src.last_window_end = None
            for page in _guard(src.iter_pages(ep, wm_in, resume=resume), prog):
                ck = dict(src.checkpoint or {"state": {}, "done": False})
                if ep.get("detail"):
                    id_field = ep["detail"].get("id_field")
                    ids = [get_path(r, id_field) if id_field else r.get("value") for r in page]
                    page = src.fetch_details(ep, [i for i in ids if i is not None])
                seq += 1
                path, raw_n, stored_n = None, 0, 0
                if page:
                    data, raw_n = landing.encode(page)
                    stored_n = len(data)
                    path = landing.page_path(root, run.id, ep["name"], seq)
                    landing.write_bytes(db, st_storage, path, data)
                wm = stream.watermark
                if inc_field:
                    for r in page:
                        v = get_path(r, inc_field)
                        if v is not None and (wm is None or str(v) > str(wm)):
                            wm = str(v)
                # página salva + checkpoint na mesma transação
                db.add(IngestPage(run_id=run.id, connector_id=conn.id, stream=ep["name"], seq=seq, path=path,
                                  records=len(page), raw_bytes=raw_n, stored_bytes=stored_n))
                resume_doc = {"wm_in": wm_in, "state": ck.get("state") or {}}
                if ck.get("window_end"):
                    resume_doc["window_end"] = ck["window_end"]
                elif (stream.resume or {}).get("window_end"):
                    resume_doc["window_end"] = stream.resume["window_end"]
                stream.resume = resume_doc
                stream.watermark = wm
                stream.pages, stream.records = seq, (stream.records or 0) + len(page)
                stream.raw_bytes = (stream.raw_bytes or 0) + raw_n
                stream.stored_bytes = (stream.stored_bytes or 0) + stored_n
                if ck.get("done"):
                    stream.extract_done = True
                db.commit()
                d = prog.data
                prog.update(phase="extraindo", stream=ep["name"], pages=d["pages"] + 1, records=d["records"] + len(page),
                            raw_bytes=d["raw_bytes"] + raw_n, stored_bytes=d["stored_bytes"] + stored_n)
                if seq % 20 == 0:
                    log(f"{ep['name']}: {seq} páginas salvas ({stream.records} registros, {stream.raw_bytes / 1048576:.1f} MB)")
                ctl = _control(db, run.id)
                if ctl == "cancel":
                    prog.update(force=True, phase="cancelando")
                    raise Cancelled()
                if ctl == "pause":
                    prog.update(force=True, phase="pausado")
                    raise Paused()
                if mode in ("append", "merge"):
                    pend = loader.pending(db, stream)
                    if sum(p.raw_bytes for p in pend) >= batch_bytes:
                        load_now(pend)
            stream.extract_done = True
            if src.last_window_end:
                stream.resume = {**(stream.resume or {}), "window_end": src.last_window_end}
            stream.status = "extracted"
            db.commit()
            log(f"{ep['name']}: extração concluída — {stream.pages} página(s), {stream.records} registro(s)")

        # ---------------------------------------------------------------- carga
        stream.status = "loading"
        db.commit()
        pend = loader.pending(db, stream)
        if mode in ("append", "merge"):
            for group in loader.batches(pend, batch_bytes):
                load_now(group)
                if _control(db, run.id) == "cancel":
                    prog.update(force=True, phase="cancelando")
                    raise Cancelled()
        elif any(p.records for p in pend):
            # substituir / foto do dia: uma gravação só (um commit) — a versão anterior vale até aqui
            load_now(pend, final_mode="snapshot" if mode == "snapshot" else "overwrite")
        else:
            for p in pend:
                p.status = "loaded"
            log(f"{ep['name']}: a API não trouxe registros; a tabela foi mantida como estava")
        stream.status = "loaded"
        if not reprocess and mode in ("append", "merge"):
            new_wm = stream.watermark
            if not inc_field and (stream.resume or {}).get("window_end"):
                new_wm = stream.resume["window_end"]  # janelas: a próxima execução começa onde esta parou
            if new_wm:
                state.watermark = new_wm
        refresh_columns(db, tbl)
        db.commit()
        done_streams += 1
        prog.update(force=True, streams_done=done_streams)
        stats[ep["name"]] = {"rows": stream.loaded_records, "pages": stream.pages, "table": tbl.full_name,
                             "watermark": state.watermark, "mode": mode, "keys": keys,
                             "raw_mb": round((stream.raw_bytes or 0) / 1048576, 2),
                             "stored_mb": round((stream.stored_bytes or 0) / 1048576, 2)}
        total_rows += stream.loaded_records
        total_pages += stream.pages
    prog.update(force=True, phase="concluído")
    return stats, total_rows, total_pages


def cancel_cleanup(db: Session, spark, run: ConnectorRun, fmt: str, log: Callable[[str], None]) -> None:
    """Cancelamento: desfaz o que esta execução carregou em append nos endpoints que não terminaram.
    Endpoints já concluídos ficam (a marca d'água deles já andou); substituir/foto só gravam no fim."""
    for st in db.execute(select(IngestStream).where(IngestStream.run_id == run.id,
                                                    IngestStream.status.not_in(["rolled_back", "loaded"]))).scalars().all():
        if st.mode == "append" and st.location:
            loader.rollback_stream(db, spark, st, st.location, fmt, log)
