"""Modos de gravação: acrescentar, substituir, foto diária, atualizar por chave, incremental e carga completa."""
import httpx
import pandas as pd
import pytest
from sqlalchemy import select

from lakecore.connectors import runner as runner_mod
from lakecore.connectors.http_source import HttpSource
from lakecore.connectors.writer import WriteError, write_frame, write_spark_df
from lakecore.models import Connector, ConnectorState, Storage
from lakecore.spark import get_spark


def _df(ids, v="a"):
    return pd.DataFrame({"id": ids, "v": [v] * len(ids)})


def _count(spark, path):
    return spark.read.parquet(path).count()


def test_append_overwrite_snapshot(lake_dir):
    spark = get_spark()
    p = f"{lake_dir}/modes/t1"
    write_frame(spark, _df([1, 2]), p, fmt="parquet", mode="append")
    write_frame(spark, _df([3]), p, fmt="parquet", mode="append")
    assert _count(spark, p) == 3
    write_frame(spark, _df([9]), p, fmt="parquet", mode="overwrite")
    assert _count(spark, p) == 1

    s = f"{lake_dir}/modes/snap"
    write_frame(spark, _df([1, 2, 3]), s, fmt="parquet", mode="snapshot", snapshot="2026-12-04")
    write_frame(spark, _df([1, 2]), s, fmt="parquet", mode="snapshot", snapshot="2026-12-05")
    write_frame(spark, _df([1, 2, 3, 4]), s, fmt="parquet", mode="snapshot", snapshot="2026-12-05")  # roda de novo no dia
    write_spark_df(spark, spark.createDataFrame(_df([5])), s, fmt="parquet", mode="snapshot_append", snapshot="2026-12-05")
    rows = {str(r[0]): r[1] for r in spark.read.parquet(s).groupBy("_snapshot_date").count().collect()}
    assert rows == {"2026-12-04": 3, "2026-12-05": 5}  # o dia 04 ficou intacto; o dia 05 foi substituído e acrescido


def test_merge_rules(lake_dir):
    spark = get_spark()
    with pytest.raises(WriteError, match="precisa das chaves"):
        write_frame(spark, _df([1]), f"{lake_dir}/modes/m0", fmt="parquet", mode="merge")
    with pytest.raises(WriteError, match="não existem"):
        write_frame(spark, _df([1]), f"{lake_dir}/modes/m0", fmt="parquet", mode="merge", merge_keys=["device_id"])
    p = f"{lake_dir}/modes/m1"
    # 1ª carga: tabela ainda não existe, grava normalmente (com chaves repetidas removidas)
    write_frame(spark, pd.DataFrame({"id": [1, 1, 2], "v": ["x", "y", "z"]}), p, fmt="parquet", mode="merge", merge_keys=["id"])
    got = {r["id"]: r["v"] for r in spark.read.parquet(p).collect()}
    assert got == {1: "y", 2: "z"}
    # tabelas não-Delta não aceitam MERGE: erro claro em vez de duplicar em silêncio
    with pytest.raises(WriteError, match="Delta"):
        write_frame(spark, _df([2, 3]), p, fmt="parquet", mode="merge", merge_keys=["id"])


def test_merge_sql_on_delta(monkeypatch):
    """Sem os jars do Delta aqui, confere o MERGE gerado e a deduplicação com um Spark simulado."""
    import lakecore.connectors.writer as w
    calls = []

    class FakeDF:
        columns = ["id", "v"]

        def dropDuplicates(self, keys):
            calls.append(("dedupe", tuple(keys)))
            return self

        def count(self):
            return 2

        def createOrReplaceTempView(self, name):
            calls.append(("view", name))

    class FakeSpark:
        class catalog:
            @staticmethod
            def dropTempView(n):
                pass

        def sql(self, q):
            calls.append(("sql", q))

    monkeypatch.setattr(w, "_exists", lambda *a: True)
    n = write_spark_df(FakeSpark(), FakeDF(), "abfss://lake@conta.dfs.core.windows.net/s/b/hosts", fmt="delta",
                       mode="merge", merge_keys=["id"])
    assert n == 2 and ("dedupe", ("id",)) in calls
    merge = [c[1] for c in calls if c[0] == "sql" and c[1].startswith("MERGE")][0]
    assert "MERGE INTO delta.`abfss://lake@conta.dfs.core.windows.net/s/b/hosts` t" in merge
    assert "ON t.`id` = s.`id`" in merge and "WHEN MATCHED THEN UPDATE SET *" in merge and "WHEN NOT MATCHED THEN INSERT *" in merge


def test_incremental_and_full_refresh(db, lake_dir, monkeypatch):
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.params.get("since"))
        return httpx.Response(200, json={"data": [{"id": 1, "upd": "2026-12-01"}, {"id": 2, "upd": "2026-12-03"}]})

    real_init = HttpSource.__init__
    monkeypatch.setattr(HttpSource, "__init__", lambda self, c, s, **kw: real_init(self, c, s, **{**kw, "transport": httpx.MockTransport(handler)}))
    st = db.execute(select(Storage).where(Storage.is_default.is_(True))).scalar()
    if st is None:
        st = Storage(name="inc-local", kind="local", config={}, is_default=True)
        db.add(st)
    st.config = {"path": f"{lake_dir}/inc"}
    db.commit()
    conn = Connector(name="inc-teste", kind="http", target_catalog="infra", target_schema="bronze_inc", write_mode="append",
                     config={"base_url": "https://x.test", "endpoints": [{"name": "itens", "path": "/i", "records_path": "data",
                                                                           "incremental": {"field": "upd", "param": "since"}}]})
    db.add(conn)
    db.commit()
    r1 = runner_mod.run_connector(db, runner_mod.queue_run(db, conn).id)
    r2 = runner_mod.run_connector(db, runner_mod.queue_run(db, conn).id)
    r3 = runner_mod.run_connector(db, runner_mod.queue_run(db, conn, full_refresh=True).id)
    assert [r.status for r in (r1, r2, r3)] == ["success"] * 3, r3.log
    assert seen == [None, "2026-12-03", None]  # 1ª: tudo · 2ª: desde a marca d'água · carga completa: ignora
    assert db.get(ConnectorState, (conn.id, "itens")).watermark == "2026-12-03"
    assert r3.stats.get("full_refresh") is True and r3.stats["itens"]["mode"] == "append"
