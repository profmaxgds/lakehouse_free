"""Leitura de bancos relacionais via JDBC executada no cluster Spark (leitura paralela por faixa de chave)."""
from __future__ import annotations

from typing import Any

DRIVERS = {
    "postgresql": ("org.postgresql.Driver", "jdbc:postgresql://{host}:{port}/{database}", 5432),
    "sqlserver": ("com.microsoft.sqlserver.jdbc.SQLServerDriver",
                  "jdbc:sqlserver://{host}:{port};databaseName={database};encrypt=true;trustServerCertificate=true", 1433),
    "mysql": ("com.mysql.cj.jdbc.Driver", "jdbc:mysql://{host}:{port}/{database}", 3306),
    "oracle": ("oracle.jdbc.OracleDriver", "jdbc:oracle:thin:@//{host}:{port}/{database}", 1521),
}


def jdbc_url(cfg: dict[str, Any]) -> tuple[str, str]:
    engine = cfg.get("engine", "postgresql")
    if engine not in DRIVERS:
        raise ValueError(f"banco não suportado: {engine}")
    driver, tpl, default_port = DRIVERS[engine]
    if cfg.get("jdbc_url"):
        return cfg["jdbc_url"], driver
    return tpl.format(host=cfg["host"], port=cfg.get("port") or default_port, database=cfg["database"]), driver


def build_query(tbl: dict[str, Any], watermark: str | None) -> str:
    base = tbl.get("query") or f"SELECT * FROM {tbl['name']}"
    inc = tbl.get("incremental_column")
    if inc and watermark:
        safe = str(watermark).replace("'", "''")
        base = f"SELECT * FROM ({base}) q WHERE {inc} > '{safe}'"
    return base


def read_table(spark, cfg: dict[str, Any], secret: dict[str, Any], tbl: dict[str, Any], watermark: str | None):
    url, driver = jdbc_url(cfg)
    reader = (spark.read.format("jdbc").option("url", url).option("driver", driver)
              .option("user", secret.get("username", "")).option("password", secret.get("password", ""))
              .option("fetchsize", str(cfg.get("fetch_size", 10000))))
    query = build_query(tbl, watermark)
    if tbl.get("partition_column") and tbl.get("lower_bound") is not None and tbl.get("upper_bound") is not None:
        reader = (reader.option("dbtable", f"({query}) src").option("partitionColumn", tbl["partition_column"])
                  .option("lowerBound", str(tbl["lower_bound"])).option("upperBound", str(tbl["upper_bound"]))
                  .option("numPartitions", str(tbl.get("num_partitions", 8))))
    else:
        reader = reader.option("query", query)
    return reader.load()


def test_connection(spark, cfg: dict[str, Any], secret: dict[str, Any]) -> list[dict[str, Any]]:
    url, driver = jdbc_url(cfg)
    q = cfg.get("test_query", "SELECT 1 AS ok")
    df = (spark.read.format("jdbc").option("url", url).option("driver", driver)
          .option("user", secret.get("username", "")).option("password", secret.get("password", ""))
          .option("query", q).load())
    return [r.asDict() for r in df.limit(10).collect()]
