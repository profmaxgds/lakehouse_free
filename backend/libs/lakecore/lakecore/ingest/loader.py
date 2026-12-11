"""Carregador: lê as páginas da zona de pouso com o Spark e grava na tabela Delta.

- append / atualizar por chave: carrega em lotes grandes (load_batch_mb) enquanto a extração anda;
  cada página entra exatamente uma vez (manifesto ingest_pages: landed → loading → loaded).
  Se cair no meio de um lote, a retomada apaga as linhas daquele lote (_batch_id) e carrega de novo.
- substituir / foto do dia: tudo numa gravação só no fim (um commit Delta): quem consulta vê a versão
  anterior inteira até a nova ficar pronta.
- As colunas saem iguais às do caminho antigo: objetos até `flatten_level` viram colunas, listas e
  objetos fundos viram texto JSON, mais _source, _stream, _batch_id, _ingested_at e _raw.
"""
from __future__ import annotations

from typing import Any, Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..catalog import sanitize_column
from ..models import IngestPage, IngestStream
from ..connectors.writer import write_spark_df

META = {"_source", "_stream", "_batch_id", "_ingested_at", "_raw", "_snapshot_date"}


def flatten(df, level: int):
    """Achata structs até `level`; listas, mapas e structs mais fundos viram texto JSON."""
    from pyspark.sql import functions as F
    from pyspark.sql.types import ArrayType, MapType, NullType, StructType

    cols, seen = [], set()

    def name_for(raw: str) -> str:
        base = sanitize_column(raw).lower() or "col"
        n, i = base, 2
        while n in seen:
            n, i = f"{base}_{i}", i + 1
        seen.add(n)
        return n

    def walk(path: list[str], dtype, depth: int) -> None:
        ref = F.col(".".join(f"`{p}`" for p in path))
        label = "_".join(path)
        if isinstance(dtype, StructType) and depth < level and dtype.fields:
            for f in dtype.fields:
                walk(path + [f.name], f.dataType, depth + 1)
        elif isinstance(dtype, (StructType, ArrayType, MapType)):
            cols.append(F.to_json(ref).alias(name_for(label)))
        elif isinstance(dtype, NullType):  # coluna sempre vazia: texto (a Delta não grava tipo nulo)
            cols.append(ref.cast("string").alias(name_for(label)))
        else:
            cols.append(ref.alias(name_for(label)))

    for f in df.schema.fields:
        if f.name == "_corrupt_record":
            continue
        walk([f.name], f.dataType, 0)
    return cols


def align_to_table(spark, sdf, location: str, fmt: str):
    """Ajusta os tipos do lote aos da tabela existente (evita 'tipos incompatíveis' entre execuções):
    coluna texto na tabela → o lote vira texto; número que cresceu (int→double) → tipo da tabela."""
    from pyspark.sql import functions as F
    from pyspark.sql.types import StringType
    import os
    if "://" not in location and not os.path.exists(location):
        return sdf  # tabela ainda não gravada (storage local): nada a alinhar
    try:
        current = {f.name: f.dataType for f in spark.read.format(fmt).load(location).schema.fields}
    except Exception:  # noqa: BLE001 — tabela ainda não existe
        return sdf
    out = []
    for f in sdf.schema.fields:
        want = current.get(f.name)
        if want is None or want == f.dataType or f.name in META:
            out.append(F.col(f"`{f.name}`"))
        elif isinstance(want, StringType):
            out.append(F.col(f"`{f.name}`").cast("string").alias(f.name))
        elif isinstance(f.dataType, StringType):  # a tabela é numérica e o lote veio texto: mantém texto
            out.append(F.col(f"`{f.name}`"))
        else:
            out.append(F.col(f"`{f.name}`").cast(want).alias(f.name))
    return sdf.select(*out)


def build_frame(spark, paths: list[str], *, source: str, stream: str, batch_id: str, flatten_level: int):
    from pyspark.sql import functions as F
    raw = spark.read.option("mode", "PERMISSIVE").json(paths)
    if not raw.columns:
        return None
    originals = [c for c in raw.columns if c != "_corrupt_record"]
    with_raw = raw.withColumn("__raw", F.to_json(F.struct(*[F.col(f"`{c}`") for c in originals])))
    cols = flatten(raw, flatten_level)
    return with_raw.select(*cols, F.lit(source).alias("_source"), F.lit(stream).alias("_stream"),
                           F.lit(batch_id).alias("_batch_id"), F.current_timestamp().alias("_ingested_at"),
                           F.col("__raw").alias("_raw"))


def recover(db: Session, spark, stream: IngestStream, location: str, fmt: str, log: Callable[[str], None]) -> None:
    """Lotes que ficaram pela metade (status loading): apaga as linhas deles e devolve as páginas à fila."""
    stuck = db.execute(select(IngestPage.batch_id).where(IngestPage.run_id == stream.run_id,
                                                         IngestPage.stream == stream.stream,
                                                         IngestPage.status == "loading").distinct()).scalars().all()
    stuck = [b for b in stuck if b]
    if not stuck:
        return
    if stream.mode == "append":
        if fmt == "delta":
            ids = ", ".join("'" + b.replace("'", "''") + "'" for b in stuck)
            try:
                spark.sql(f"DELETE FROM delta.`{location}` WHERE _batch_id IN ({ids})")
            except Exception as e:  # noqa: BLE001 — tabela ainda não existe: nada a apagar
                if "not a Delta table" not in str(e) and "PATH_NOT_FOUND" not in str(e) and "doesn't exist" not in str(e):
                    raise
            log(f"{stream.stream}: lote(s) interrompido(s) {', '.join(stuck)} desfeito(s); carregando de novo")
        else:
            log(f"{stream.stream}: formato sem DELETE ({fmt}); o lote interrompido será regravado")
    db.execute(update(IngestPage).where(IngestPage.run_id == stream.run_id, IngestPage.stream == stream.stream,
                                        IngestPage.status == "loading").values(status="landed", batch_id=None))
    db.commit()


def load(db: Session, spark, stream: IngestStream, pages: list[IngestPage], *, location: str, fmt: str, mode: str,
         keys: list[str] | None, snapshot: str, source: str, flatten_level: int, batch_id: str,
         log: Callable[[str], None]) -> int:
    """Carrega um conjunto de páginas numa gravação só. Devolve as linhas gravadas."""
    if not pages:
        return 0
    for p in pages:
        p.status, p.batch_id = "loading", batch_id
    db.commit()  # se cair daqui em diante, recover() sabe que este lote precisa ser desfeito
    paths = [p.path for p in pages if p.path]
    n = 0
    if paths:
        sdf = build_frame(spark, paths, source=source, stream=stream.stream, batch_id=batch_id,
                          flatten_level=flatten_level)
        if sdf is not None:
            sdf = align_to_table(spark, sdf, location, fmt)
            count = sum(p.records for p in pages)
            n = write_spark_df(spark, sdf, location, fmt=fmt, mode=mode, merge_keys=keys, count=count, snapshot=snapshot)
    for p in pages:
        p.status = "loaded"
    stream.loaded_records = (stream.loaded_records or 0) + n
    db.commit()
    mb = sum(p.raw_bytes for p in pages) / 1048576
    log(f"{stream.stream}: lote {batch_id} — {len(pages)} página(s), {n} registro(s), {mb:.1f} MB gravados ({mode})")
    return n


def pending(db: Session, stream: IngestStream) -> list[IngestPage]:
    return list(db.execute(select(IngestPage).where(IngestPage.run_id == stream.run_id,
                                                    IngestPage.stream == stream.stream,
                                                    IngestPage.status == "landed")
                           .order_by(IngestPage.seq)).scalars())


def batches(pages: list[IngestPage], batch_bytes: int) -> list[list[IngestPage]]:
    """Agrupa páginas em lotes de até batch_bytes (tamanho original, não comprimido)."""
    out, cur, size = [], [], 0
    for p in pages:
        if cur and size + p.raw_bytes > batch_bytes:
            out.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += p.raw_bytes
    if cur:
        out.append(cur)
    return out


def rollback_stream(db: Session, spark, stream: IngestStream, location: str, fmt: str,
                    log: Callable[[str], None]) -> int:
    """Desfaz o que uma execução não concluída já carregou em append (para a próxima não duplicar)."""
    ids = db.execute(select(IngestPage.batch_id).where(IngestPage.run_id == stream.run_id,
                                                       IngestPage.stream == stream.stream,
                                                       IngestPage.status.in_(["loading", "loaded"])).distinct()
                     ).scalars().all()
    ids = [b for b in ids if b]
    if ids and stream.mode == "append" and fmt == "delta":
        q = ", ".join("'" + b.replace("'", "''") + "'" for b in ids)
        try:
            spark.sql(f"DELETE FROM delta.`{location}` WHERE _batch_id IN ({q})")
        except Exception as e:  # noqa: BLE001
            if "not a Delta table" not in str(e) and "PATH_NOT_FOUND" not in str(e):
                raise
        log(f"{stream.stream}: {len(ids)} lote(s) da execução {stream.run_id} desfeito(s)")
    elif ids and stream.mode == "append":
        log(f"{stream.stream}: formato {fmt} não permite desfazer; as linhas da execução {stream.run_id} ficaram")
    db.execute(update(IngestPage).where(IngestPage.run_id == stream.run_id, IngestPage.stream == stream.stream,
                                        IngestPage.status.in_(["loading", "loaded"]))
               .values(status="landed", batch_id=None))
    stream.status, stream.loaded_records = "rolled_back", 0
    db.commit()
    return len(ids)


