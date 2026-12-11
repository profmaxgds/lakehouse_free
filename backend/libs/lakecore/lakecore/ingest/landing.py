"""Zona de pouso: páginas da API gravadas como NDJSON comprimido (gz) no storage do catálogo.

Caminho: <base do storage>/_landing/connector_<id>/run_<execução>/<endpoint>/page-000001.json.gz
O nome é determinístico: se o extrator cair depois de gravar a página e antes do checkpoint, a página
é regravada no mesmo lugar ao retomar (não duplica).
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import Catalog, Connector, ConnectorRun, IngestPage, Storage
from ..storage import base_path, default_storage, storage_for_catalog


def storage_for(db: Session, conn: Connector) -> Storage:
    cat = db.execute(select(Catalog).where(Catalog.name == conn.target_catalog)).scalar()
    return storage_for_catalog(db, cat) if cat else default_storage(db)


def connector_root(db: Session, conn: Connector) -> str:
    return f"{base_path(storage_for(db, conn))}/_landing/connector_{conn.id}"


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:120] or "stream"


def page_path(root: str, run_id: int, stream: str, seq: int) -> str:
    return f"{root}/run_{run_id}/{_safe(stream)}/page-{seq:06d}.json.gz"


def encode(records: list[dict[str, Any]]) -> tuple[bytes, int]:
    """NDJSON (um registro por linha) comprimido; devolve (bytes gravados, tamanho original)."""
    raw = "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in records).encode("utf-8")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=5, mtime=0) as gz:
        gz.write(raw)
    return buf.getvalue(), len(raw)


def decode(data: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in gzip.decompress(data).decode("utf-8").splitlines() if line.strip()]


def _adls_fs(db: Session, st: Storage, uri: str):
    from ..files import _adls, _split_abfss
    fs, path = _split_abfss(uri)
    return _adls(db, st).get_file_system_client(fs), path


def write_bytes(db: Session, st: Storage, uri: str, data: bytes) -> None:
    if uri.startswith("abfss://"):
        client, path = _adls_fs(db, st, uri)
        client.get_file_client(path).upload_data(data, overwrite=True)
        return
    os.makedirs(os.path.dirname(uri), exist_ok=True)
    tmp = f"{uri}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, uri)  # troca atômica: ninguém lê página pela metade


def read_bytes(db: Session, st: Storage, uri: str) -> bytes:
    if uri.startswith("abfss://"):
        client, path = _adls_fs(db, st, uri)
        return client.get_file_client(path).download_file().readall()
    with open(uri, "rb") as f:
        return f.read()


def delete_tree(db: Session, st: Storage, uri: str) -> None:
    if uri.startswith("abfss://"):
        client, path = _adls_fs(db, st, uri)
        dc = client.get_directory_client(path)
        if dc.exists():
            dc.delete_directory()
        return
    shutil.rmtree(uri, ignore_errors=True)


def exists(db: Session, st: Storage, uri: str) -> bool:
    if uri.startswith("abfss://"):
        client, path = _adls_fs(db, st, uri)
        return client.get_file_client(path).exists()
    return os.path.exists(uri)


def cleanup(db: Session, *, now: datetime | None = None, log: Callable[[str], None] = lambda m: None) -> dict[str, int]:
    """Apaga as páginas brutas das execuções terminadas há mais que os dias de retenção do conector.

    Execuções em andamento, pausadas ou na fila nunca são apagadas (o checkpoint precisa das páginas).
    """
    from .config import execution
    now = now or datetime.now(timezone.utc)
    removed_runs = removed_pages = 0
    runs = db.execute(
        select(ConnectorRun).where(ConnectorRun.status.in_(["success", "failed", "cancelled"]),
                                   ConnectorRun.finished_at.is_not(None))
        .where(ConnectorRun.id.in_(select(IngestPage.run_id).where(IngestPage.status != "expired")))
    ).scalars().all()
    for run in runs:
        conn = db.get(Connector, run.connector_id)
        if conn is None:
            continue
        days = int(execution(conn)["retention_days"])
        if run.finished_at > now - timedelta(days=days):
            continue
        # reprocessamentos apontam para as páginas da execução original: apaga pelos caminhos
        paths = db.execute(select(IngestPage.path).where(IngestPage.run_id == run.id, IngestPage.path.is_not(None),
                                                         IngestPage.status != "expired")).scalars().all()
        st = storage_for(db, conn)
        own = f"{connector_root(db, conn)}/run_{run.id}"
        try:
            delete_tree(db, st, own)
        except Exception as e:  # noqa: BLE001 — tenta de novo na próxima limpeza
            log(f"retenção: não foi possível apagar {own}: {e}")
            continue
        n = db.execute(update(IngestPage).where(IngestPage.path.in_(paths) | (IngestPage.run_id == run.id))
                       .values(status="expired")).rowcount if paths else db.execute(
            update(IngestPage).where(IngestPage.run_id == run.id).values(status="expired")).rowcount
        db.commit()
        removed_runs += 1
        removed_pages += n or 0
        log(f"retenção: páginas da execução {run.id} ({conn.name}) apagadas após {days} dia(s)")
    return {"runs": removed_runs, "pages": removed_pages}
