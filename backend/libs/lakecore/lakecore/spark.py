"""Sessões Spark.

Produção: Spark Connect (cliente fino, sessão isolada por processo/usuário no cluster).
Testes: Spark local (LAKE_SPARK_MODE=local).
"""
from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Storage
from .storage import spark_conf

_lock = threading.Lock()
_sessions: dict[str, Any] = {}


def _build(key: str):
    from pyspark.sql import SparkSession

    s = get_settings()
    if s.spark_mode == "local":
        b = (SparkSession.builder.master("local[2]").appName(f"lakehouse-{key}")
             .config("spark.sql.shuffle.partitions", "4")
             .config("spark.sql.execution.arrow.pyspark.enabled", "true")
             # formato parquet (desenvolvimento): colunas novas de arquivos/lotes posteriores aparecem na leitura
             .config("spark.sql.parquet.mergeSchema", "true")
             .config("spark.ui.enabled", "false"))
        if s.table_format == "delta":
            b = (b.config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
                 .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"))
        return b.getOrCreate()
    # Spark Connect: cada chave (usuário ou serviço) recebe sua própria sessão no servidor
    return SparkSession.builder.remote(s.spark_remote).create()


def get_spark(db: Session | None = None, key: str = "service"):
    """Retorna a sessão Spark para a chave e aplica as credenciais de storage vigentes."""
    with _lock:
        spark = _sessions.get(key)
        if spark is None:
            spark = _build(key)
            _sessions[key] = spark
    if db is not None:
        apply_storage_conf(db, spark)
    return spark


def apply_storage_conf(db: Session, spark) -> None:
    for st in db.execute(select(Storage)).scalars():
        for k, v in spark_conf(db, st).items():
            if v:
                spark.conf.set(k, v)


def drop_session(key: str) -> None:
    with _lock:
        sp = _sessions.pop(key, None)
    if sp is not None and get_settings().spark_mode != "local":
        try:
            sp.stop()
        except Exception:  # pragma: no cover
            pass


def schema_to_columns(schema) -> list[dict[str, Any]]:
    return [{"name": f.name, "type": f.dataType.simpleString(), "nullable": f.nullable} for f in schema.fields]
