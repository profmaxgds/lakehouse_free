"""Zona de pouso: extrator retomável, carga em lotes, substituição atômica, pausa, reprocesso e pool."""
from __future__ import annotations

import gzip
import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from lakecore.connectors import runner as runner_mod
from lakecore.connectors.http_source import HttpSource
from lakecore.db import SessionLocal
from lakecore.ingest import control, landing, loader
from lakecore.ingest.worker import K8sJobLauncher, Pool
from lakecore.models import Connector, ConnectorRun, ConnectorState, IngestPage, IngestStream, Storage
from lakecore.spark import get_spark

N_PAGES, PAGE = 5, 10


class Api:
    """API paginada por offset com falha e pausa programáveis."""

    def __init__(self):
        self.calls: list[int] = []
        self.fail_at: int | None = None
        self.on_call = None

    def handler(self, req: httpx.Request) -> httpx.Response:
        off = int(req.url.params.get("offset", 0))
        self.calls.append(off)
        if self.on_call:
            self.on_call(off)
        if self.fail_at is not None and off == self.fail_at:
            return httpx.Response(500, json={"erro": "instável"})
        n = max(0, min(PAGE, N_PAGES * PAGE - off))
        data = [{"id": off + i, "host": {"name": f"h{off + i}", "ip": "10.0.0.1"}, "tags": ["a", "b"],
                 "upd": f"2026-12-{1 + (off + i) % 9:02d}"} for i in range(n)]
        return httpx.Response(200, json={"data": data})


@pytest.fixture()
def api(monkeypatch):
    a = Api()
    real = HttpSource.__init__
    monkeypatch.setattr(HttpSource, "__init__",
                        lambda self, c, s, **kw: real(self, c, s, **{**kw, "transport": httpx.MockTransport(a.handler)}))
    return a


@pytest.fixture()
def storage(db, lake_dir):
    st = db.execute(select(Storage).where(Storage.is_default.is_(True))).scalar()
    if st is None:
        st = Storage(name="landing-local", kind="local", config={}, is_default=True)
        db.add(st)
    st.config = {"path": f"{lake_dir}/landing"}
    db.commit()
    return st


def _conn(db, name, mode="append", **exe):
    c = Connector(name=name, kind="http", target_catalog="infra", target_schema=f"bronze_{name}", write_mode=mode,
                  template="qualys_teste" if name.startswith("pool") else None,
                  config={"base_url": "https://api.test", "max_retries": 0,
                          "execution": {"load_batch_mb": 1024, **exe},
                          "endpoints": [{"name": "hosts", "path": "/hosts", "records_path": "data",
                                         "pagination": {"type": "offset", "limit": PAGE},
                                         "incremental": {"field": "upd"} if mode == "append" else None}]})
    db.add(c)
    db.commit()
    return c


def _rows(conn):
    from lakecore.connectors.runner import stream_table_name
    db = SessionLocal()
    try:
        from lakecore.models import Table
        t = db.execute(select(Table).where(Table.name == stream_table_name(conn, "hosts"),
                                           Table.source_connector_id == conn.id)).scalar()
        return get_spark().read.parquet(t.location)
    finally:
        db.close()


def test_resume_after_failure_no_duplicates(db, storage, api):
    conn = _conn(db, "retoma", load_batch_mb=0)  # 0 = carrega cada página assim que chega
    run = runner_mod.queue_run(db, conn)
    api.fail_at = 30  # cai na 4ª página
    r = runner_mod.run_connector(db, run.id)
    assert r.status == "queued" and r.attempt == 1 and r.not_before is not None, r.log
    assert "a partir do checkpoint" in r.log
    pages = db.execute(select(IngestPage).where(IngestPage.run_id == run.id).order_by(IngestPage.seq)).scalars().all()
    assert [p.seq for p in pages] == [1, 2, 3] and all(p.status == "loaded" for p in pages)
    # página gravada: NDJSON comprimido, um registro por linha
    with open(pages[0].path, "rb") as f:
        recs = landing.decode(f.read())
    assert len(recs) == PAGE and recs[0]["host"]["name"] == "h0"
    assert db.get(ConnectorState, (conn.id, "hosts")) is None or db.get(ConnectorState, (conn.id, "hosts")).watermark is None

    api.fail_at, api.calls = None, []
    r = runner_mod.run_connector(db, run.id)
    assert r.status == "success", r.log
    assert api.calls == [30, 40, 50]  # continuou da 4ª página (a 6ª vem vazia): nenhuma chamada repetida
    df = _rows(conn)
    assert df.count() == N_PAGES * PAGE and df.select("id").distinct().count() == N_PAGES * PAGE
    cols = set(df.columns)
    assert {"host_name", "host_ip", "tags", "_raw", "_batch_id", "_source", "_stream"} <= cols
    assert json.loads(df.filter("id = 0").select("tags").first()[0]) == ["a", "b"]
    assert db.get(ConnectorState, (conn.id, "hosts")).watermark == "2026-12-09"
    assert r.progress["records"] == 50 and r.progress["phase"] == "concluído"
    assert r.stats["hosts"]["rows"] == 50


def test_overwrite_is_atomic_until_the_end(db, storage, api):
    conn = _conn(db, "substitui", mode="overwrite")
    r1 = runner_mod.run_connector(db, runner_mod.queue_run(db, conn).id)
    assert r1.status == "success" and _rows(conn).count() == 50
    seen = []
    api.on_call = lambda off: seen.append(_rows(conn).count()) if off == 30 else None
    api.fail_at = 30
    run2 = runner_mod.queue_run(db, conn)
    r2 = runner_mod.run_connector(db, run2.id)
    assert r2.status == "queued"
    assert seen == [50] and _rows(conn).count() == 50  # durante e depois da falha: a versão anterior inteira
    api.fail_at, api.on_call = None, None
    r2 = runner_mod.run_connector(db, run2.id)
    assert r2.status == "success" and _rows(conn).count() == 50
    assert _rows(conn).select("_batch_id").distinct().count() == 1  # a versão nova entrou numa carga só


def test_pause_continue_and_actions(db, storage, api):
    conn = _conn(db, "pausa")
    run = runner_mod.queue_run(db, conn)

    def pause_after_second(off):
        if off == 10:
            s = SessionLocal()
            s.get(ConnectorRun, run.id).control = "pause"
            s.commit()
            s.close()
    api.on_call = pause_after_second
    r = runner_mod.run_connector(db, run.id)
    assert r.status == "paused", r.log
    _s = SessionLocal()
    assert _s.get(ConnectorRun, run.id).control is None  # o pedido de pausa foi atendido e limpo no banco
    _s.close()
    assert control.actions(db, r) == ["continue", "cancel"]
    assert runner_mod.queue_run(db, conn).id == run.id  # pausada segura a fila do conector
    control.continue_(db, r)
    api.on_call, api.calls = None, []
    r = runner_mod.run_connector(db, run.id)
    assert r.status == "success" and api.calls == [20, 30, 40, 50], r.log
    assert _rows(conn).count() == 50
    assert "reprocess" in control.actions(db, r)


def test_reprocess_from_raw_pages_without_api(db, storage, api):
    conn = _conn(db, "reprocessa", mode="overwrite")
    r1 = runner_mod.run_connector(db, runner_mod.queue_run(db, conn).id)
    assert r1.status == "success"
    api.calls = []
    new = control.reprocess(db, r1, "teste")
    r2 = runner_mod.run_connector(db, new.id)
    assert r2.status == "success", r2.log
    assert api.calls == []  # nenhuma chamada à API
    assert _rows(conn).count() == 50 and "reprocessando" in r2.log
    with pytest.raises(control.ControlError):
        control.resume(db, r2)


def test_cancel_queued_and_rollback_sql(db, storage, api):
    conn = _conn(db, "cancela")
    run = runner_mod.queue_run(db, conn)
    control.cancel(db, run)
    assert run.status == "cancelled"
    with pytest.raises(control.ControlError):
        control.cancel(db, run)

    class FakeSpark:
        def __init__(self):
            self.sql_calls = []

        def sql(self, q):
            self.sql_calls.append(q)

    st = IngestStream(run_id=run.id, connector_id=conn.id, stream="hosts", mode="append", location="/x/tbl",
                      status="loading")
    db.add(st)
    db.commit()
    for i, (status, bid) in enumerate([("loaded", "b1"), ("loading", "b2"), ("landed", None)], start=1):
        db.add(IngestPage(run_id=run.id, connector_id=conn.id, stream="hosts", seq=i, status=status, batch_id=bid,
                          path=f"/p{i}", records=1, raw_bytes=1))
    db.commit()
    fake = FakeSpark()
    loader.recover(db, fake, st, "/x/tbl", "delta", lambda m: None)  # só o lote pela metade
    assert fake.sql_calls == ["DELETE FROM delta.`/x/tbl` WHERE _batch_id IN ('b2')"]
    fake.sql_calls = []
    loader.rollback_stream(db, fake, st, "/x/tbl", "delta", lambda m: None)
    assert fake.sql_calls == ["DELETE FROM delta.`/x/tbl` WHERE _batch_id IN ('b1')"]
    assert st.status == "rolled_back"
    assert {p.status for p in db.execute(select(IngestPage).where(IngestPage.run_id == run.id)).scalars()} == {"landed"}


def test_batches_by_size():
    pages = [IngestPage(seq=i, raw_bytes=b) for i, b in enumerate([400, 400, 400, 900, 100], start=1)]
    assert [[p.seq for p in g] for g in loader.batches(pages, 1000)] == [[1, 2], [3], [4, 5]]


def test_time_window_and_export_resume():
    calls = []

    def handler(req):
        calls.append((req.url.path, dict(req.url.params)))
        if req.url.path == "/export":
            return httpx.Response(200, json={"export_uuid": "J1"})
        if req.url.path == "/status":
            return httpx.Response(200, json={"status": "FINISHED", "chunks_available": [1, 2, 3]})
        if req.url.path.startswith("/chunk/"):
            return httpx.Response(200, json=[{"c": req.url.path}])
        return httpx.Response(200, json={"data": [{"s": req.url.params["from"]}]})

    src = HttpSource({"base_url": "https://t.test", "min_interval_ms": 0}, {}, transport=httpx.MockTransport(handler))
    win = {"name": "w", "path": "/ev", "records_path": "data", "params": {"from": "{window_start}"},
           "pagination": {"type": "time_window", "window": "1h", "start": "2026-12-01T00:00:00Z",
                          "end": "2026-12-01T04:00:00Z", "format": "HH"}}
    it = src.iter_pages(win, None)
    next(it), next(it)
    ck = src.checkpoint
    assert ck["state"]["window_start"].startswith("2026-12-01T02:00") and not ck["done"]
    calls.clear()
    rest = list(src.iter_pages(win, None, resume=ck["state"]))
    assert [r[0]["s"] for r in rest] == ["02", "03"] and src.checkpoint["done"]

    exp = {"name": "e", "path": "/x", "pagination": {"type": "async_export", "start": {"path": "/export"},
                                                    "status_path": "/status", "chunk_path": "/chunk/{chunk}"}}
    it = src.iter_pages(exp, None)
    next(it)
    ck = src.checkpoint
    assert ck["state"] == {"job": "J1", "fetched": ["1"]}
    calls.clear()
    rest = list(src.iter_pages(exp, None, resume=ck["state"]))
    assert [r[0]["c"] for r in rest] == ["/chunk/2", "/chunk/3"]
    assert ("/export", {}) not in calls  # não pede outra exportação (o início não é idempotente)
    src.close()


def test_retention_cleanup(db, storage, api):
    conn = _conn(db, "retencao", mode="overwrite", retention_days=7)
    r = runner_mod.run_connector(db, runner_mod.queue_run(db, conn).id)
    path = db.execute(select(IngestPage.path).where(IngestPage.run_id == r.id, IngestPage.seq == 1)).scalar()
    assert os.path.exists(path)
    assert landing.cleanup(db)["runs"] == 0  # ainda dentro dos 7 dias
    res = landing.cleanup(db, now=datetime.now(timezone.utc) + timedelta(days=8))
    assert res["runs"] >= 1 and not os.path.exists(path)
    assert {p.status for p in db.execute(select(IngestPage).where(IngestPage.run_id == r.id)).scalars()} == {"expired"}
    assert "reprocess" not in control.actions(db, r)


# ----------------------------------------------------------------------------- pool de extratores
class FakeLauncher:
    kind = "process"

    def __init__(self):
        self.started, self.killed, self.mem, self.codes = [], [], {}, {}

    def start(self, run, conn, exe):
        self.started.append(run.id)
        return {"run": run.id}

    def poll(self, h):
        return self.codes.get(h["run"])

    def rss_mb(self, h):
        return self.mem.get(h["run"], 100)

    def kill(self, h):
        self.killed.append(h["run"])

    def oom(self, h):
        return False


def _clear_queue():
    s = SessionLocal()
    for r in s.execute(select(ConnectorRun).where(ConnectorRun.status.in_(["queued", "running", "paused"]))).scalars():
        r.status = "cancelled"
    s.commit()
    s.close()


def test_pool_tool_limit_memory_watch_and_stale(db, storage):
    _clear_queue()
    conns = [_conn(db, f"pool{i}", max_concurrent=2, memory_mb=512) for i in range(3)]
    runs = [runner_mod.queue_run(db, c) for c in conns]
    fl = FakeLauncher()
    pool = Pool(name="teste-1", slots=4, memory_mb=4096, launcher=fl)
    pool.launch()
    assert sorted(fl.started) == sorted(r.id for r in runs[:2])  # a mesma ferramenta: no máximo 2
    other = Pool(name="teste-2", slots=4, memory_mb=4096, launcher=FakeLauncher())
    assert other.launch() == 0  # a 3ª continua esperando vaga da ferramenta

    # vigia de memória: passou do limite → parado e volta para a fila do checkpoint
    fl.mem[runs[0].id] = 900
    pool.monitor()
    assert fl.killed == [runs[0].id]
    db.expire_all()
    r0 = db.get(ConnectorRun, runs[0].id)
    assert r0.status == "queued" and r0.attempt == 1 and "limite de memória" in r0.log

    # ingestor que caiu: sem batimento → volta para a fila
    r1 = db.get(ConnectorRun, runs[1].id)
    r1.worker, r1.heartbeat_at = "morto", datetime.now(timezone.utc) - timedelta(minutes=10)
    db.commit()
    pool.active.pop(runs[1].id, None)
    pool.last_beat = 0
    pool.heartbeat()
    db.expire_all()
    assert db.get(ConnectorRun, runs[1].id).status == "queued"
    _clear_queue()


def test_pool_memory_budget(db, storage):
    _clear_queue()
    conns = [_conn(db, f"orc{i}", memory_mb=3000) for i in range(2)]
    for c in conns:
        runner_mod.queue_run(db, c)
    fl = FakeLauncher()
    Pool(name="orc", slots=4, memory_mb=4096, launcher=fl).launch()
    assert len(fl.started) == 1  # 2 × 3000 MB não cabem nos 4096 MB do contêiner
    _clear_queue()


def test_k8s_job_manifest(db):
    conn = Connector(id=7, name="q", kind="http", target_catalog="c", target_schema="s",
                     config={"execution": {"memory_mb": 2048, "cpus": 1.5}})
    run = ConnectorRun(id=42, connector_id=7, attempt=1)
    lk = K8sJobLauncher(api=object(), core=object())
    m = lk.manifest(run, conn, {"memory_mb": 2048, "cpus": 1.5})
    c = m["spec"]["template"]["spec"]["containers"][0]
    assert m["metadata"]["name"] == "lake-ingest-42-1"
    assert c["command"] == ["python", "-m", "lakecore.ingest.child", "42"]
    assert c["resources"]["limits"] == {"memory": "2048Mi", "cpu": "1.5"}
    assert m["spec"]["backoffLimit"] == 0


def test_execution_validation():
    from lakecore.ingest.config import validate
    assert validate({"memory_mb": "2048", "cpus": "1.5", "retention_days": 0}) == {"memory_mb": 2048, "cpus": 1.5,
                                                                                 "retention_days": 0}
    with pytest.raises(ValueError):
        validate({"memory_mb": 10})
    with pytest.raises(ValueError):
        validate({"qualquer": 1})


def test_gzip_roundtrip():
    data, raw = landing.encode([{"a": 1, "b": "ç"}, {"a": 2}])
    assert raw > 0 and gzip.decompress(data).count(b"\n") == 2
    assert landing.decode(data) == [{"a": 1, "b": "ç"}, {"a": 2}]


def test_pool_runs_child_process_end_to_end(db, storage):
    """Pool real: processo filho por execução, até gravar a tabela (transporte de demonstração, sem rede)."""
    import time as _t
    from lakecore.ingest.worker import ProcessLauncher
    _clear_queue()
    conn = Connector(name="filho-cmdb", kind="http", target_catalog="infra", target_schema="bronze_filho",
                     write_mode="overwrite",
                     config={"demo": True, "base_url": "https://demo-servicenow.local", "max_retries": 0,
                             "execution": {"memory_mb": 3072},
                             "endpoints": [{"name": "cmdb", "path": "/api/now/table/cmdb_ci", "records_path": "result",
                                            "pagination": {"type": "offset", "offset_param": "sysparm_offset",
                                                           "limit_param": "sysparm_limit", "limit": 50}}]})
    db.add(conn)
    db.commit()
    run = runner_mod.queue_run(db, conn)
    pool = Pool(name="filho", slots=2, memory_mb=4096, launcher=ProcessLauncher())
    assert pool.launch() == 1
    deadline = _t.time() + 240
    while pool.active and _t.time() < deadline:
        pool.monitor()
        _t.sleep(1)
    db.expire_all()
    r = db.get(ConnectorRun, run.id)
    assert r.status == "success", r.log
    assert r.pages >= 2 and r.rows > 50 and r.progress["phase"] == "concluído"
    assert r.worker == "filho"
