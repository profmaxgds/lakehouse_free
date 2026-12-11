"""Pipelines declarativos com Spark local: streaming incremental, expectativas, quarentena, falhas e linhagem."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import select

from lakecore import catalog as cat
from lakecore import lineage, pipelines
from lakecore.connectors.writer import write_frame
from lakecore.executor import run_sql
from lakecore.models import LineageEdge, Pipeline, Storage, User
from lakecore.permissions import Principal
from lakecore.spark import get_spark

ADMIN = Principal(user_id=1, username="admin", profile="admin")


@pytest.fixture()
def lake(db, lake_dir):
    st = db.execute(select(Storage).where(Storage.name == "pl")).scalar()
    if st is None:
        for s in db.execute(select(Storage)).scalars():
            s.is_default = False
        st = Storage(name="pl", kind="local", config={"path": lake_dir + "/pl"}, is_default=True)
        db.add(st)
        db.commit()
    return st


def _bronze(db, rows, mode="append"):
    t = cat.ensure_table(db, "plc", "bronze", "eventos", created_by="admin")
    db.commit()
    write_frame(get_spark(db), pd.DataFrame(rows), t.location, fmt="parquet", mode=mode)
    from lakecore.executor import refresh_columns
    refresh_columns(db, t)
    db.commit()


def test_parse_errors():
    with pytest.raises(pipelines.PipelineError, match="circular"):
        pipelines.parse("CREATE MATERIALIZED VIEW a AS SELECT * FROM b; CREATE MATERIALIZED VIEW b AS SELECT * FROM a",
                        "c", "s")
    with pytest.raises(pipelines.PipelineError, match="STREAM"):
        pipelines.parse("CREATE MATERIALIZED VIEW a AS SELECT * FROM STREAM(x)", "c", "s")
    with pytest.raises(pipelines.PipelineError, match="subconsultas"):
        pipelines.parse("CREATE MATERIALIZED VIEW a (CONSTRAINT x EXPECT (v IN (SELECT 1 FROM t))) AS SELECT 1 AS v",
                        "c", "s")
    with pytest.raises(pipelines.PipelineError, match="ON VIOLATION"):
        pipelines.parse("CREATE MATERIALIZED VIEW a (CONSTRAINT x EXPECT (v > 0) ON ERROR SKIP) AS SELECT 1 AS v", "c", "s")
    ds = pipelines.parse("""
        -- comentário com ; dentro
        CREATE STREAMING TABLE silver.e (CONSTRAINT ok EXPECT (h IS NOT NULL) ON VIOLATION DROP ROW)
        COMMENT 'eventos; limpos' KEYS (id) CLUSTER BY (h) AS SELECT * FROM STREAM(LIVE.bronze_x.ev);
        CREATE TEMPORARY VIEW v AS SELECT * FROM silver.e;
        CREATE MATERIALIZED VIEW gold.r AS SELECT h, count(*) n FROM v GROUP BY h
    """, "cat", "silver")
    assert [d.full_name for d in ds] == ["cat.silver.e", "cat.silver.v", "cat.gold.r"]
    e = ds[0]
    assert e.kind == "streaming_table" and e.keys == ["id"] and e.cluster_by == ["h"] and e.comment == "eventos; limpos"
    assert e.expectations[0].action == "drop" and e.sources == ["cat.bronze_x.ev"]
    assert ds[2].depends_on == ["cat.silver.v"] and ds[1].depends_on == ["cat.silver.e"]
    assert [[d.name for d in lvl] for lvl in pipelines.order(ds)] == [["silver.e"], ["v"], ["gold.r"]]


def test_pipeline_end_to_end(db, lake):
    for q in ["CREATE CATALOG plc", "CREATE SCHEMA plc.bronze", "CREATE SCHEMA plc.silver", "CREATE SCHEMA plc.gold"]:
        try:
            run_sql(db, ADMIN, q)
        except Exception:
            pass
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    _bronze(db, [{"id": 1, "host": "A", "sev": 9.8, "_ingested_at": t0},
                 {"id": 2, "host": "B", "sev": 5.0, "_ingested_at": t0},
                 {"id": 3, "host": None, "sev": 9.1, "_ingested_at": t0},
                 {"id": 4, "host": "A", "sev": 9.5, "_ingested_at": t0}], mode="overwrite")
    admin = db.execute(select(User).where(User.username == "admin")).scalar()
    pl = Pipeline(name="teste_pl", catalog="plc", target_schema="silver", quarantine=True, owner_id=admin.id, definition="""
        CREATE STREAMING TABLE silver.eventos (
          CONSTRAINT host_ok EXPECT (host IS NOT NULL) ON VIOLATION DROP ROW,
          CONSTRAINT sev_valida EXPECT (sev BETWEEN 0 AND 10)
        ) AS SELECT id, host, sev FROM STREAM(bronze.eventos);
        CREATE TEMPORARY VIEW criticos AS SELECT * FROM silver.eventos WHERE sev >= 9;
        CREATE MATERIALIZED VIEW gold.resumo (CONSTRAINT tem_linhas EXPECT (n > 0))
          COMMENT 'críticos por host' AS SELECT host, count(*) AS n FROM criticos GROUP BY host
    """)
    db.add(pl)
    db.commit()
    run = pipelines.run_pipeline(db, pipelines.queue(db, pl, requested_by="admin").id)
    assert run.status == "success", run.log
    st = run.stats["datasets"]
    # o que foi gravado no banco (outra sessão) tem todos os datasets, não só o primeiro
    from lakecore.db import SessionLocal
    from lakecore.models import PipelineRun
    with SessionLocal() as other:
        saved = other.get(PipelineRun, run.id).stats["datasets"]
    assert set(saved) == set(st) and all(saved[k]["status"] == st[k]["status"] for k in st), saved.keys()
    ev = st["plc.silver.eventos"]
    assert ev["rows_written"] == 3 and ev["quarantined"] == 1
    assert {x["name"]: x["failed"] for x in ev["expectations"]} == {"host_ok": 1, "sev_valida": 0}
    assert st["plc.silver.criticos"]["status"] == "view"
    rows = run_sql(db, ADMIN, "SELECT host, n FROM plc.gold.resumo ORDER BY host").rows
    assert rows == [["A", 2]]
    q = run_sql(db, ADMIN, "SELECT id, _expectativas_violadas FROM plc.silver.eventos_quarentena").rows
    assert q[0][0] == 3 and "host_ok" in str(q[0][1])
    assert cat.get_table(db, "plc", "gold", "resumo").comment == "críticos por host"

    # 2ª execução: só as linhas novas do bronze entram na streaming table
    t1 = t0 + timedelta(hours=1)
    _bronze(db, [{"id": 5, "host": "C", "sev": 9.9, "_ingested_at": t1}, {"id": 6, "host": "B", "sev": 2.0, "_ingested_at": t1}])
    run2 = pipelines.run_pipeline(db, pipelines.queue(db, pl, requested_by="admin").id)
    assert run2.status == "success", run2.log
    assert run2.stats["datasets"]["plc.silver.eventos"]["rows_written"] == 2
    assert run_sql(db, ADMIN, "SELECT count(*) FROM plc.silver.eventos").rows == [[5]]
    assert run_sql(db, ADMIN, "SELECT host, n FROM plc.gold.resumo ORDER BY host").rows == [["A", 2], ["C", 1]]

    # 3ª execução sem novidades: nada entra
    run3 = pipelines.run_pipeline(db, pipelines.queue(db, pl, requested_by="admin").id)
    assert run3.stats["datasets"]["plc.silver.eventos"]["rows_written"] == 0

    # carga completa: reprocessa todo o bronze
    run4 = pipelines.run_pipeline(db, pipelines.queue(db, pl, requested_by="admin", full_refresh=True).id)
    assert run4.stats["datasets"]["plc.silver.eventos"]["rows_written"] == 5

    # linhagem: gold.resumo.host vem de silver.eventos.host (atravessando a view temporária)
    g = lineage.graph(db, "plc.gold.resumo")
    assert {"column": "host", "source_table": "plc.silver.eventos", "source_column": "host",
            "via": "pipeline:teste_pl"} in g["columns"]
    assert any(e["from"] == "plc.bronze.eventos" for e in lineage.graph(db, "plc.silver.eventos")["edges"])
    imp = lineage.impact(db, "plc.silver.eventos", "host")
    assert any(d["table"] == "plc.gold.resumo" for d in imp["downstream"]) and imp["pipelines"]

    # grafo para a tela
    gr = pipelines.graph(pl, run4.stats)
    assert {n["id"] for n in gr["nodes"]} >= {"plc.silver.eventos", "plc.gold.resumo"} and "plc.bronze.eventos" in gr["sources"]


def test_fail_update_skips_dependents(db, lake):
    admin = db.execute(select(User).where(User.username == "admin")).scalar()
    pl = Pipeline(name="teste_falha", catalog="plc", target_schema="gold", owner_id=admin.id, definition="""
        CREATE MATERIALIZED VIEW gold.estrita (CONSTRAINT sem_nulos EXPECT (host IS NOT NULL) ON VIOLATION FAIL UPDATE)
          AS SELECT id, host FROM bronze.eventos;
        CREATE MATERIALIZED VIEW gold.depende AS SELECT count(*) AS n FROM gold.estrita;
        CREATE MATERIALIZED VIEW gold.independente AS SELECT count(*) AS n FROM bronze.eventos
    """)
    db.add(pl)
    db.commit()
    run = pipelines.run_pipeline(db, pipelines.queue(db, pl, requested_by="admin").id)
    st = run.stats["datasets"]
    assert run.status == "partial"
    assert st["plc.gold.estrita"]["status"] == "failed" and "FAIL UPDATE" in st["plc.gold.estrita"]["error"]
    assert st["plc.gold.depende"]["status"] == "skipped" and st["plc.gold.independente"]["status"] == "success"


def test_sql_lineage_from_ctas(db, lake):
    run_sql(db, ADMIN, "CREATE TABLE plc.gold.hosts_sev AS SELECT host AS maquina, max(sev) AS pior FROM plc.bronze.eventos GROUP BY host")
    cols = {(e.target_column, e.source_column) for e in db.execute(
        select(LineageEdge).where(LineageEdge.target_table == "plc.gold.hosts_sev")).scalars()}
    assert ("maquina", "host") in cols and ("pior", "sev") in cols
