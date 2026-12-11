"""Comparativo do acelerador: sem acelerador mede só o Spark; contagem de operadores nativos no plano."""
import pytest

from lakecore import accelerator
from lakecore.executor import run_sql
from lakecore.permissions import Principal
from lakecore.sqlgateway import GatewayError

ADMIN = Principal(user_id=1, username="admin", profile="admin")

COMET_PLAN = """== Physical Plan ==
AdaptiveSparkPlan (7)
+- CometHashAggregate (6)
   +- CometExchange (5)
      +- CometHashAggregate (4)
         +- CometProject (3)
            +- CometFilter (2)
               +- CometScan parquet  (1)

(1) CometScan parquet
"""
GLUTEN_PLAN = """== Physical Plan ==
AdaptiveSparkPlan (5)
+- VeloxColumnarToRow (4)
   +- ^ ProjectExecTransformer (3)
      +- ^ FilterExecTransformer (2)
         +- SortMergeJoin (2)

(1) Scan
"""


def test_count_operators():
    c = accelerator.count_operators(COMET_PLAN, "comet")
    assert c["native"] == 6 and "CometScan" in c["native_ops"]
    g = accelerator.count_operators(GLUTEN_PLAN, "gluten")
    assert "ProjectExecTransformer" in g["native_ops"] and "SortMergeJoin" in g["fallback_ops"]


def test_benchmark_without_accelerator(db, local_storage):
    for q in ["CREATE CATALOG IF NOT EXISTS bench", "CREATE SCHEMA IF NOT EXISTS bench.s",
              "CREATE TABLE IF NOT EXISTS bench.s.n AS SELECT id, id % 7 AS g FROM (SELECT explode(sequence(1, 20000)) AS id) x"]:
        run_sql(db, ADMIN, q)
    r = accelerator.benchmark(db, ADMIN, "SELECT g, count(*) c FROM bench.s.n GROUP BY g", repeats=1)
    assert r["accelerator"]["kind"] == "none" and r["speedup"] is None and "spark" in r["runs"]
    assert r["runs"]["spark"]["operators"]["total"] > 0
    with pytest.raises(GatewayError):
        accelerator.benchmark(db, ADMIN, "DROP TABLE bench.s.n")


def test_drop_table_with_current_sqlglot(db, local_storage):
    run_sql(db, ADMIN, "CREATE TABLE IF NOT EXISTS bench.s.tmp AS SELECT 1 AS x")
    run_sql(db, ADMIN, "DROP TABLE bench.s.tmp")
    run_sql(db, ADMIN, "DROP TABLE IF EXISTS bench.s.tmp")
    with pytest.raises(GatewayError):
        run_sql(db, ADMIN, "DROP TABLE bench.s.tmp")
