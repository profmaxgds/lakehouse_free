"""Ingestão contínua de arquivos (equivalente ao Auto Loader) e de eventos (Kafka / Azure Event Hubs).

Arquivos — modo "listagem de diretório" com manifesto no PostgreSQL:
1. lista a pasta (volume ou local externo) pelo Spark, sem ler o conteúdo;
2. compara com o manifesto: só arquivos novos entram (cada arquivo uma única vez);
3. lê em lotes (limite de arquivos e de bytes), acrescenta _arquivo_origem, _data_arquivo, _batch_id,
   _ingested_at e grava com o modo escolhido (acrescentar, atualizar por chave, foto do dia, substituir);
4. registros com defeito (JSON/CSV) vão inteiros para a coluna _rescued_data, sem derrubar o lote;
5. colunas novas entram sozinhas (evolução do esquema do Delta);
6. exatamente uma vez: o lote é marcado "processando" antes de gravar; se a execução cair no meio, a
   próxima apaga as linhas daquele lote (pelo _batch_id) e processa de novo.

Por padrão os valores de JSON/CSV entram como texto (como o Auto Loader): evita conflito de tipo entre
arquivos; converta no silver (pipeline). Com "infer_types": true os tipos são inferidos.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..conventions import parse_bytes
from ..files import resolve
from ..models import Connector, IngestedFile, Table
from ..permissions import Principal
from .writer import WriteError, write_spark_df

FILE_FORMATS = {"json": "JSON (um objeto por linha ou multiLine)", "csv": "CSV", "parquet": "Parquet",
                "xml": "XML (rowTag)", "text": "Texto (uma linha por registro)", "avro": "Avro", "orc": "ORC"}
MAX_ATTEMPTS = 3


def _runtime_principal(conn: Connector) -> Principal:
    # o conector foi validado ao salvar (com as permissões de quem salvou); na execução lê como serviço
    return Principal(user_id=0, username=f"connector:{conn.name}", profile="admin")


def _list(spark, uri: str, pattern: str | None, recursive: bool) -> list[tuple[str, datetime, int]]:
    reader = spark.read.format("binaryFile").option("recursiveFileLookup", "true" if recursive else "false")
    if pattern:
        reader = reader.option("pathGlobFilter", pattern)
    try:
        rows = reader.load(uri).select("path", "modificationTime", "length").collect()
    except Exception as e:  # noqa: BLE001 — pasta vazia ou ainda não criada
        msg = str(e)
        if "PATH_NOT_FOUND" in msg or "does not exist" in msg or "Unable to infer schema" in msg:
            return []
        raise
    out = []
    for r in rows:
        mt = r["modificationTime"]
        if mt is not None and mt.tzinfo is None:
            mt = mt.replace(tzinfo=timezone.utc)
        out.append((r["path"], mt, int(r["length"] or 0)))
    return sorted(out, key=lambda x: (x[1] or datetime.min.replace(tzinfo=timezone.utc), x[0]))


def _norm(path: str) -> str:
    return path[5:] if path.startswith("file:") and not path.startswith("file:///") else path.replace("file://", "")


def _read(spark, fmt: str, paths: list[str], cfg: dict[str, Any]):
    from pyspark.sql import functions as F
    opts = {str(k): str(v).lower() if isinstance(v, bool) else str(v) for k, v in (cfg.get("options") or {}).items()}
    infer = bool(cfg.get("infer_types"))
    if fmt == "json":
        opts.setdefault("mode", "PERMISSIVE")
        opts.setdefault("columnNameOfCorruptRecord", "_rescued_data")
        if not infer:
            opts.setdefault("primitivesAsString", "true")
    elif fmt == "csv":
        opts.setdefault("header", "true")
        opts.setdefault("mode", "PERMISSIVE")
        opts.setdefault("inferSchema", "true" if infer else "false")
    elif fmt == "xml":
        opts.setdefault("rowTag", cfg.get("row_tag") or "row")
        opts.setdefault("mode", "PERMISSIVE")
        opts.setdefault("columnNameOfCorruptRecord", "_rescued_data")
        if not infer:
            opts.setdefault("inferSchema", "false")
    df = spark.read.format(fmt).options(**opts).load(paths)
    return (df.withColumn("_arquivo_origem", F.col("_metadata.file_path"))
              .withColumn("_data_arquivo", F.col("_metadata.file_modification_time")))


def _delete_batches(spark, tbl: Table, fmt: str, batch_ids: list[str], log: Callable[[str], None]) -> None:
    if not batch_ids:
        return
    ids = ", ".join("'" + b.replace("'", "") + "'" for b in batch_ids)
    if fmt == "delta":
        try:
            spark.sql(f"DELETE FROM delta.`{tbl.location}` WHERE _batch_id IN ({ids})")
            log(f"recuperação: linhas dos lotes interrompidos removidas ({len(batch_ids)} lote(s))")
        except Exception as e:  # noqa: BLE001 — tabela ainda não existe
            log(f"recuperação: nada a remover ({str(e)[:120]})")
    else:
        log("recuperação: formato sem DELETE (parquet); lotes interrompidos serão regravados")


def run_files(db: Session, conn: Connector, tbl: Table, spark, *, fmt_table: str, batch_id: str, run_id: int,
              full_refresh: bool, log: Callable[[str], None]) -> dict[str, Any]:
    from pyspark.sql import functions as F
    cfg = conn.config or {}
    fmt = (cfg.get("format") or "json").lower()
    if fmt not in FILE_FORMATS:
        raise WriteError(f"formato de arquivo desconhecido: {fmt}")
    r = resolve(db, _runtime_principal(conn), cfg.get("source") or "")
    mode = cfg.get("write_mode") or conn.write_mode or "append"
    keys = cfg.get("merge_keys") or None
    max_files = int(cfg.get("max_files_per_batch") or 500)
    max_bytes = parse_bytes(cfg.get("max_bytes_per_batch") or "1gb")

    if full_refresh:
        db.query(IngestedFile).filter(IngestedFile.connector_id == conn.id).delete()
        db.commit()
        log("carga completa: manifesto zerado; todos os arquivos serão lidos de novo")
    # 1) recuperação de lotes interrompidos
    stuck = list(db.execute(select(IngestedFile).where(IngestedFile.connector_id == conn.id,
                                                       IngestedFile.status == "processing")).scalars())
    if stuck and mode in ("append", "snapshot"):
        _delete_batches(spark, tbl, fmt_table, sorted({f.batch_id for f in stuck if f.batch_id}), log)
    for f in stuck:
        f.status = "failed"
        f.error = "execução interrompida; será processado de novo"
    db.commit()

    # 2) arquivos novos
    listing = _list(spark, r.uri, cfg.get("pattern"), bool(cfg.get("recursive", True)))
    known = {f.path: f for f in db.execute(select(IngestedFile).where(IngestedFile.connector_id == conn.id)).scalars()}
    todo, skipped_changed = [], 0
    for path, mtime, size in listing:
        p = _norm(path)
        k = known.get(p)
        if k is None or k.status == "failed" and k.attempts < MAX_ATTEMPTS:
            todo.append((p, mtime, size))
        elif k.status == "done" and cfg.get("reprocess_modified") and mtime and k.modified_at and mtime > k.modified_at:
            todo.append((p, mtime, size))
        elif k.status == "done" and mtime and k.modified_at and mtime > k.modified_at:
            skipped_changed += 1
    log(f"{len(listing)} arquivo(s) em {r.display}; {len(todo)} novo(s) para processar"
        + (f"; {skipped_changed} alterado(s) depois de lidos (ignorados; ligue 'reprocessar alterados')" if skipped_changed else ""))

    # 3) lotes
    batches: list[list[tuple[str, datetime, int]]] = []
    cur: list = []
    cur_bytes = 0
    for item in todo:
        if cur and (len(cur) >= max_files or cur_bytes + item[2] > max_bytes):
            batches.append(cur)
            cur, cur_bytes = [], 0
        cur.append(item)
        cur_bytes += item[2]
    if cur:
        batches.append(cur)

    total, files_ok, files_failed = 0, 0, 0
    before_cols = {c["name"] for c in (tbl.columns or [])}
    for i, batch in enumerate(batches):
        bid = f"{batch_id}-{i}"
        rows = {p: known.get(p) for p, _, _ in batch}
        for p, mtime, size in batch:
            rec = rows[p] or IngestedFile(connector_id=conn.id, path=p)
            rec.status, rec.batch_id, rec.run_id, rec.size, rec.modified_at = "processing", bid, run_id, size, mtime
            rec.attempts = (rec.attempts or 0) + 1
            rec.error = None
            db.add(rec)
            rows[p] = rec
        db.commit()
        try:
            df = _read(spark, fmt, [p for p, _, _ in batch], cfg)
            df = (df.withColumn("_batch_id", F.lit(bid)).withColumn("_ingested_at", F.current_timestamp())
                    .withColumn("_source", F.lit(conn.name)))
            m = mode
            if mode == "snapshot" and i > 0:
                m = "snapshot_append"
            if mode == "overwrite" and i > 0:
                m = "append"
            n = write_spark_df(spark, df, tbl.location, fmt=fmt_table, mode=m, merge_keys=keys)
            total += n
            now = datetime.now(timezone.utc)
            for rec in rows.values():
                rec.status, rec.ingested_at = "done", now
            files_ok += len(batch)
            db.commit()
            log(f"lote {i + 1}/{len(batches)}: {len(batch)} arquivo(s), {n} registro(s)")
        except Exception as e:  # noqa: BLE001
            db.rollback()
            for rec in rows.values():
                rec = db.merge(rec)
                rec.status, rec.error = "failed", str(e)[:1000]
            db.commit()
            files_failed += len(batch)
            log(f"lote {i + 1}/{len(batches)} FALHOU ({len(batch)} arquivo(s)): {str(e)[:300]}")
            if len(batches) == 1 or files_ok == 0:
                raise
    from ..executor import refresh_columns
    if batches:
        refresh_columns(db, tbl)
    new_cols = sorted({c["name"] for c in (tbl.columns or [])} - before_cols) if before_cols else []
    if new_cols:
        log(f"colunas novas na tabela: {', '.join(new_cols)}")
    pending = sum(1 for f in db.execute(select(IngestedFile).where(IngestedFile.connector_id == conn.id,
                                                                    IngestedFile.status == "failed")).scalars())
    return {"rows": total, "files": files_ok, "files_failed": files_failed, "files_listed": len(listing),
            "pending_retry": pending, "new_columns": new_cols, "table": tbl.full_name, "mode": mode}


# ----------------------------------------------------------------------------- eventos
def run_events(db: Session, conn: Connector, tbl: Table, spark, secret: dict, *, checkpoint: str, fmt_table: str,
               log: Callable[[str], None]) -> dict[str, Any]:
    """Kafka / Event Hubs (endpoint Kafka) com Structured Streaming no modo 'disponível agora': lê o que
    chegou desde o último checkpoint, grava e termina. O conector contínuo repete isso a cada 30 s."""
    from pyspark.sql import functions as F
    cfg = conn.config or {}
    kind = cfg.get("source_type", "kafka")
    bootstrap = cfg.get("bootstrap_servers")
    topic = cfg.get("topic")
    if not bootstrap or not topic:
        raise WriteError("informe bootstrap_servers e topic")
    r = spark.readStream.format("kafka").option("kafka.bootstrap.servers", bootstrap).option("subscribe", topic) \
        .option("startingOffsets", cfg.get("starting_offsets", "earliest")).option("failOnDataLoss", "false")
    if cfg.get("max_offsets_per_trigger"):
        r = r.option("maxOffsetsPerTrigger", str(int(cfg["max_offsets_per_trigger"])))
    if kind == "eventhubs":
        conn_str = secret.get("connection_string") or secret.get("value")
        if not conn_str:
            raise WriteError("a credencial do Event Hubs precisa do campo connection_string")
        jaas = ('org.apache.kafka.common.security.plain.PlainLoginModule required username="$ConnectionString" '
                f'password="{conn_str}";')
        r = (r.option("kafka.security.protocol", "SASL_SSL").option("kafka.sasl.mechanism", "PLAIN")
              .option("kafka.sasl.jaas.config", jaas))
    elif secret.get("username"):
        jaas = ('org.apache.kafka.common.security.scram.ScramLoginModule required '
                f'username="{secret["username"]}" password="{secret.get("password", "")}";')
        r = (r.option("kafka.security.protocol", cfg.get("security_protocol", "SASL_SSL"))
              .option("kafka.sasl.mechanism", cfg.get("sasl_mechanism", "SCRAM-SHA-512")).option("kafka.sasl.jaas.config", jaas))
    df = r.load().selectExpr("CAST(key AS STRING) AS chave", "CAST(value AS STRING) AS _raw", "topic AS topico",
                             "partition AS particao", "offset AS posicao", "timestamp AS evento_em")
    df = df.withColumn("_ingested_at", F.current_timestamp()).withColumn("_source", F.lit(conn.name))
    q = (df.writeStream.format(fmt_table).option("checkpointLocation", checkpoint).option("mergeSchema", "true")
         .trigger(availableNow=True).start(tbl.location))
    q.awaitTermination()
    rows = sum(int((p or {}).get("numInputRows", 0) or 0) for p in (q.recentProgress or []))
    log(f"{rows} evento(s) de {topic}")
    from ..executor import refresh_columns
    refresh_columns(db, tbl)
    return {"rows": rows, "table": tbl.full_name, "topic": topic}
