"""Tabelas de sistema e plano de manutenção (multi-alvo + ZORDER BY pela clusterização)."""
from lakecore import systables
from lakecore.executor import run_sql
from lakecore.models import Setting
from lakecore.permissions import Principal
from lakecore.spark import get_spark
from lakecore import catalog as cat_mod

ADMIN = Principal(user_id=1, username="admin", profile="admin")


def test_system_tables_export(db, local_storage):
    for q in ["CREATE CATALOG IF NOT EXISTS sysdemo", "CREATE SCHEMA IF NOT EXISTS sysdemo.gold",
              "CREATE TABLE sysdemo.gold.base AS SELECT 1 AS id, 'a' AS host",
              "CREATE TABLE sysdemo.gold.derivada AS SELECT id, upper(host) AS host_up FROM sysdemo.gold.base",
              "SELECT * FROM sysdemo.gold.derivada"]:
        run_sql(db, ADMIN, q)
    out = systables.export(db, get_spark(db), log=lambda m: None)
    assert out["access.query_history"] >= 5 and out["lineage.table_lineage"] >= 1
    rows = run_sql(db, ADMIN, "SELECT source_table, source_column FROM system.lineage.table_lineage "
                              "WHERE target_table = 'sysdemo.gold.derivada' AND target_column = 'host_up'").rows
    assert rows == [["sysdemo.gold.base", "host"]]
    assert run_sql(db, ADMIN, "SELECT count(*) FROM system.information.tables WHERE full_name LIKE 'sysdemo.%'").rows == [[2]]
    again = systables.export(db, get_spark(db), log=lambda m: None)   # incremental: só consultas novas
    assert again["access.query_history"] < out["access.query_history"]


def test_maintenance_plan(db, local_storage):
    t = cat_mod.get_table(db, "sysdemo", "gold", "base")
    t.properties = {**(t.properties or {}), "clustering_columns": ["host"]}
    st = db.get(Setting, "maintenance") or Setting(key="maintenance")
    st.value = {"targets": "sysdemo.*,-sysdemo.gold.derivada", "vacuum_hours": 240}
    db.add(st)
    db.flush()
    plan = systables.maintenance_plan(db)
    assert [p["table"] for p in plan] == ["sysdemo.gold.base"]
    assert plan[0]["optimize"].endswith("ZORDER BY (`host`)") and "RETAIN 240 HOURS" in plan[0]["vacuum"]
    db.rollback()
