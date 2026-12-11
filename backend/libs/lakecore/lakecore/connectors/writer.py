"""Gravação dos registros extraídos em tabelas Delta (camada bronze)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from ..catalog import sanitize_column

META_COLS = ["_source", "_stream", "_batch_id", "_ingested_at", "_raw"]


def _flatten(rec: dict[str, Any], max_level: int) -> dict[str, Any]:
    out: dict[str, Any] = {}

    def walk(prefix: str, val: Any, level: int) -> None:
        if isinstance(val, dict) and level < max_level and val:
            for k, v in val.items():
                walk(f"{prefix}_{k}" if prefix else str(k), v, level + 1)
        else:
            out[prefix] = val

    for k, v in rec.items():
        walk(str(k), v, 0)
    return out


def records_to_frame(records: list[dict[str, Any]], *, source: str, stream: str, batch_id: str,
                     flatten_level: int = 1) -> pd.DataFrame:
    """Converte registros JSON em DataFrame com colunas tipadas, mais metadados e o JSON bruto.

    Objetos aninhados até `flatten_level` viram colunas; o resto (listas, objetos profundos) vira
    texto JSON. Colunas com tipos misturados viram texto para não quebrar a escrita.
    """
    now = datetime.now(timezone.utc)
    rows = []
    for r in records:
        flat = _flatten(r, flatten_level)
        row = {}
        for k, v in flat.items():
            col = sanitize_column(k).lower()
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False, default=str)
            row[col] = v
        row.update({"_source": source, "_stream": stream, "_batch_id": batch_id, "_ingested_at": now,
                    "_raw": json.dumps(r, ensure_ascii=False, default=str)})
        rows.append(row)
    df = pd.DataFrame(rows)
    for c in df.columns:
        if c in META_COLS:
            continue
        s = df[c].dropna()
        if s.empty:
            df[c] = df[c].astype("string")
            continue
        kinds = {type(x) for x in s}
        if kinds <= {bool}:
            df[c] = df[c].astype("boolean")
        elif kinds <= {int} or kinds <= {int, float}:
            df[c] = pd.to_numeric(df[c], errors="coerce")
            if kinds <= {int}:
                df[c] = df[c].astype("Int64")
        elif kinds <= {float}:
            df[c] = df[c].astype("float64")
        else:
            df[c] = df[c].map(lambda x: None if x is None or (isinstance(x, float) and pd.isna(x)) else str(x)).astype("string")
    return df


WRITE_MODES = {
    "append": "Cada execução soma linhas (com incremental, só as novas)",
    "merge": "Altera o que já existe e insere o que é novo",
    "snapshot": "Guarda uma foto completa por dia; rodar de novo no mesmo dia substitui a foto do dia",
    "overwrite": "A tabela vira a foto da última execução",
}


class WriteError(RuntimeError):
    pass


def snapshot_date(tz: str = "America/Sao_Paulo") -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(tz)).date().isoformat()


def write_frame(spark, pdf: pd.DataFrame, location: str, *, fmt: str = "delta", mode: str = "append",
                merge_keys: list[str] | None = None, snapshot: str | None = None) -> int:
    if pdf.empty:
        return 0
    if mode == "merge" and merge_keys:
        missing = [k for k in merge_keys if k not in pdf.columns]
        if missing:
            raise WriteError(f"chave(s) {', '.join(missing)} não existem nos dados; colunas: {', '.join(sorted(pdf.columns)[:40])}")
        pdf = pdf.drop_duplicates(subset=merge_keys, keep="last")  # o MERGE do Delta não aceita chave repetida no lote
    try:
        sdf = spark.createDataFrame(pdf)
    except Exception:
        # sem Arrow, pd.NA confunde a inferência de tipos: troca por None e tenta de novo
        sdf = spark.createDataFrame(pdf.astype(object).where(pdf.notna(), None))
    return write_spark_df(spark, sdf, location, fmt=fmt, mode=mode, merge_keys=merge_keys, count=len(pdf), snapshot=snapshot)


def write_spark_df(spark, sdf, location: str, *, fmt: str = "delta", mode: str = "append",
                   merge_keys: list[str] | None = None, count: int | None = None, snapshot: str | None = None) -> int:
    if mode not in WRITE_MODES and mode != "snapshot_append":
        raise WriteError(f"modo de escrita desconhecido: {mode}")
    if mode == "merge":
        if not merge_keys:
            raise WriteError("o modo 'atualizar por chave' precisa das chaves (ex.: id, device_id, sys_id)")
        missing = [k for k in merge_keys if k not in sdf.columns]
        if missing:
            raise WriteError(f"chave(s) {', '.join(missing)} não existem nos dados")
        sdf = sdf.dropDuplicates(merge_keys)
    n = count if count is not None else sdf.count()
    if mode == "merge" and _exists(spark, location, fmt):
        if fmt != "delta":
            raise WriteError("atualizar por chave exige tabelas Delta (LAKE_TABLE_FORMAT=delta)")
        view = f"_lake_src_{abs(hash(location)) % 10**8}"
        sdf.createOrReplaceTempView(view)
        on = " AND ".join(f"t.`{k}` = s.`{k}`" for k in merge_keys)
        spark.sql("SET spark.databricks.delta.schema.autoMerge.enabled = true")
        spark.sql(f"MERGE INTO delta.`{location}` t USING {view} s ON {on} "
                  "WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
        spark.catalog.dropTempView(view)
        return n
    if mode in ("snapshot", "snapshot_append"):
        from pyspark.sql import functions as F
        sdf = sdf.withColumn("_snapshot_date", F.lit(snapshot or snapshot_date()).cast("date"))
        writer = sdf.write.format(fmt).partitionBy("_snapshot_date")
        if mode == "snapshot":  # 1º lote: substitui só a partição (foto) do dia
            writer = writer.mode("overwrite").option("partitionOverwriteMode", "dynamic")
        else:  # lotes seguintes da mesma execução
            writer = writer.mode("append")
        if fmt == "delta":
            writer = writer.option("mergeSchema", "true")
        writer.save(location)
        return n
    writer = sdf.write.format(fmt).mode("overwrite" if mode == "overwrite" else "append")
    if fmt == "delta":
        writer = writer.option("mergeSchema", "true")
        if mode == "overwrite":
            writer = writer.option("overwriteSchema", "true")
    writer.save(location)
    return n


def _exists(spark, location: str, fmt: str) -> bool:
    try:
        spark.read.format(fmt).load(location).limit(0).collect()
        return True
    except Exception:
        return False
