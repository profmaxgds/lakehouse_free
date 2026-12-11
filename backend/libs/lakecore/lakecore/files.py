"""Arquivos governados: caminhos /Volumes/<catálogo>/<schema>/<volume>/… e locais externos.

Listar, enviar, baixar e apagar arquivos funciona tanto no storage local (desenvolvimento) quanto no
ADLS Gen2 (SDK azure-storage-file-datalake, com a mesma identidade configurada no Storage).
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import BinaryIO, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog as cat_mod
from .models import Credential, ExternalLocation, Storage, Volume
from .permissions import PermissionDenied, Principal, can_on_location, can_on_volume
from .storage import storage_for_catalog
from .vault import read_credential


class FileError(ValueError):
    pass


@dataclass
class Resolved:
    uri: str                      # caminho que o Spark entende (abfss://… ou /caminho/local)
    storage: Storage | None
    volume: Volume | None = None
    location: ExternalLocation | None = None
    display: str = ""


def _clean_sub(sub: str) -> str:
    parts = [p for p in sub.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise FileError("caminho inválido ('..' não é permitido)")
    return "/".join(parts)


def resolve(db: Session, p: Principal, path: str, *, write: bool = False) -> Resolved:
    """'/Volumes/c/s/v/pasta' ou um caminho dentro de um local externo. Confere a permissão."""
    path = (path or "").strip()
    if path.startswith("/Volumes/"):
        parts = path[len("/Volumes/"):].split("/", 3)
        if len(parts) < 3:
            raise FileError("use /Volumes/<catálogo>/<schema>/<volume>/<pasta>")
        c, s, v = parts[0], parts[1], parts[2]
        sub = _clean_sub(parts[3] if len(parts) > 3 else "")
        vol = cat_mod.get_volume(db, c.lower(), s.lower(), v.lower())
        if vol is None:
            raise FileError(f"volume {c}.{s}.{v} não existe (crie com CREATE VOLUME {c}.{s}.{v})")
        if not can_on_volume(db, p, vol, "WRITE_VOLUME" if write else "READ_VOLUME"):
            raise PermissionDenied(f"sem {'WRITE_VOLUME' if write else 'READ_VOLUME'} no volume {vol.full_name}")
        st = storage_for_catalog(db, vol.schema.catalog)
        return Resolved(uri=vol.location + (f"/{sub}" if sub else ""), storage=st, volume=vol,
                        display=f"/Volumes/{c}/{s}/{v}" + (f"/{sub}" if sub else ""))
    for loc in db.execute(select(ExternalLocation)).scalars():
        base = loc.url.rstrip("/")
        if path == base or path.startswith(base + "/"):
            if write:
                raise PermissionDenied("locais externos são só leitura pela plataforma")
            if not can_on_location(db, p, loc, "READ_FILES"):
                raise PermissionDenied(f"sem READ_FILES no local externo {loc.name}")
            _clean_sub(path[len(base):])
            st = db.get(Storage, loc.storage_id) if loc.storage_id else _storage_for_uri(db, path)
            return Resolved(uri=path, storage=st, location=loc, display=path)
    raise PermissionDenied("caminho fora de volumes e locais externos: use /Volumes/… ou peça um local externo")


def _storage_for_uri(db: Session, uri: str) -> Storage | None:
    for st in db.execute(select(Storage)).scalars():
        c = st.config or {}
        if st.kind == "adls" and f"@{c.get('account')}.dfs.core.windows.net" in uri:
            return st
        if st.kind == "local" and uri.startswith("/"):
            return st
    return None


# ----------------------------------------------------------------------------- operações
@dataclass
class Entry:
    name: str
    path: str
    is_dir: bool
    size: int
    modified_at: datetime | None


def _adls(db: Session, st: Storage):
    from azure.storage.filedatalake import DataLakeServiceClient
    c = st.config or {}
    url = f"https://{c['account']}.dfs.core.windows.net"
    mode = c.get("auth_mode", "managed_identity")
    if mode == "account_key":
        val = read_credential(db, db.get(Credential, c["credential_id"]))
        cred = val.get("account_key") or val.get("value")
    elif mode == "service_principal":
        from azure.identity import ClientSecretCredential
        val = read_credential(db, db.get(Credential, c["credential_id"]))
        cred = ClientSecretCredential(val.get("tenant_id") or c.get("tenant_id"), val.get("client_id") or c.get("client_id"),
                                      val["client_secret"])
    else:
        from azure.identity import DefaultAzureCredential
        cred = DefaultAzureCredential(managed_identity_client_id=c.get("client_id"))
    return DataLakeServiceClient(account_url=url, credential=cred)


def _split_abfss(uri: str) -> tuple[str, str]:
    rest = uri[len("abfss://"):]
    container, _, tail = rest.partition("@")
    path = tail.partition("/")[2]
    return container, path


def list_dir(db: Session, r: Resolved, *, recursive: bool = False, limit: int = 5000) -> list[Entry]:
    out: list[Entry] = []
    if r.uri.startswith("abfss://"):
        fs, path = _split_abfss(r.uri)
        client = _adls(db, r.storage).get_file_system_client(fs)
        try:
            for item in client.get_paths(path=path or None, recursive=recursive, max_results=limit):
                name = item.name.rsplit("/", 1)[-1]
                out.append(Entry(name=name, path=f"abfss://{fs}@{r.uri.split('@', 1)[1].split('/', 1)[0]}/{item.name}",
                                 is_dir=bool(item.is_directory), size=int(item.content_length or 0),
                                 modified_at=item.last_modified))
                if len(out) >= limit:
                    break
        except Exception as e:  # noqa: BLE001 — pasta ainda vazia/inexistente
            if "PathNotFound" not in str(e):
                raise FileError(f"não foi possível listar: {e}") from e
        return out
    base = r.uri
    if not os.path.exists(base):
        return []
    walker = os.walk(base) if recursive else [(base, [d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))],
                                               [f for f in os.listdir(base) if os.path.isfile(os.path.join(base, f))])]
    for root, dirs, fnames in walker:
        for d in sorted(dirs):
            if not recursive:
                out.append(Entry(d, os.path.join(root, d), True, 0, None))
        for f in sorted(fnames):
            full = os.path.join(root, f)
            stt = os.stat(full)
            out.append(Entry(f if not recursive else os.path.relpath(full, base), full, False, stt.st_size,
                             datetime.fromtimestamp(stt.st_mtime, timezone.utc)))
            if len(out) >= limit:
                return out
    return out


def upload(db: Session, r: Resolved, filename: str, data: BinaryIO, *, overwrite: bool = False) -> str:
    name = _clean_sub(filename)
    if not name or "/" in name:
        raise FileError("nome de arquivo inválido")
    target = f"{r.uri.rstrip('/')}/{name}"
    if target.startswith("abfss://"):
        fs, path = _split_abfss(target)
        fc = _adls(db, r.storage).get_file_system_client(fs).get_file_client(path)
        if fc.exists() and not overwrite:
            raise FileError(f"{name} já existe (marque substituir para trocar)")
        fc.upload_data(data, overwrite=True)
        return target
    os.makedirs(r.uri, exist_ok=True)
    if os.path.exists(target) and not overwrite:
        raise FileError(f"{name} já existe (marque substituir para trocar)")
    with open(target, "wb") as f:
        shutil.copyfileobj(data, f, length=1024 * 1024)
    return target


def download(db: Session, r: Resolved) -> Iterator[bytes]:
    if r.uri.startswith("abfss://"):
        fs, path = _split_abfss(r.uri)
        stream = _adls(db, r.storage).get_file_system_client(fs).get_file_client(path).download_file()
        yield from stream.chunks()
        return
    if not os.path.isfile(r.uri):
        raise FileError("arquivo não encontrado")
    with open(r.uri, "rb") as f:
        while chunk := f.read(1024 * 1024):
            yield chunk


def delete(db: Session, r: Resolved) -> None:
    if r.uri.startswith("abfss://"):
        fs, path = _split_abfss(r.uri)
        client = _adls(db, r.storage).get_file_system_client(fs)
        dc = client.get_directory_client(path)
        if dc.exists() and dc.get_directory_properties().get("metadata", {}).get("hdi_isfolder"):
            dc.delete_directory()
        else:
            client.get_file_client(path).delete_file()
        return
    if os.path.isdir(r.uri):
        shutil.rmtree(r.uri)
    elif os.path.exists(r.uri):
        os.remove(r.uri)
    else:
        raise FileError("arquivo não encontrado")
