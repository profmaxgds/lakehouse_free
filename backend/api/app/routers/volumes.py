"""Volumes (arquivos governados no catálogo) e locais externos."""
from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit, catalog as cat_mod, files
from lakecore.models import ExternalLocation, Storage, Volume
from lakecore.permissions import PermissionDenied, Principal, can_manage, can_on_location, can_on_schema, can_on_volume

from ..deps import current_principal, get_db

router = APIRouter(prefix="/api/volumes", tags=["volumes"])
MAX_UPLOAD = 512 * 1024 * 1024


def _err(e: Exception) -> HTTPException:
    return HTTPException(403 if isinstance(e, PermissionDenied) else 400, str(e))


@router.get("")
def list_volumes(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    out = []
    for v in db.execute(select(Volume)).scalars():
        if can_on_volume(db, p, v, "READ_VOLUME"):
            out.append({"id": v.id, "full_name": v.full_name, "comment": v.comment,
                        "path": "/Volumes/" + v.full_name.replace(".", "/"), "created_by": v.created_by,
                        "can_write": can_on_volume(db, p, v, "WRITE_VOLUME")})
    return sorted(out, key=lambda x: x["full_name"])


class VolumeIn(BaseModel):
    catalog: str
    schema_name: str
    name: str
    comment: str | None = None


@router.post("")
def create_volume(body: VolumeIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if not p.can("sql_ddl"):
        raise HTTPException(403, "seu perfil não cria objetos")
    sch = cat_mod.get_schema(db, body.catalog.lower(), body.schema_name.lower())
    if sch is None:
        raise HTTPException(400, "schema não existe")
    if not (can_on_schema(db, p, sch, "CREATE_VOLUME") or can_on_schema(db, p, sch, "CREATE_TABLE")):
        raise HTTPException(403, "sem CREATE_VOLUME neste schema")
    if cat_mod.get_volume(db, sch.catalog.name, sch.name, body.name):
        raise HTTPException(400, "volume já existe")
    try:
        v = cat_mod.create_volume(db, sch.catalog.name, sch.name, body.name, comment=body.comment, created_by=p.username)
    except cat_mod.CatalogError as e:
        raise HTTPException(400, str(e))
    db.commit()
    audit.record(db, category="structure", action="volume_created", username=p.username, object_type="volume",
                 object_name=v.full_name)
    return {"id": v.id, "path": "/Volumes/" + v.full_name.replace(".", "/")}


@router.delete("/{vid}")
def drop_volume(vid: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    v = db.get(Volume, vid)
    if v is None:
        raise HTTPException(404)
    if not can_manage(db, p, "schema", v.schema) and not can_manage(db, p, "volume", v):
        raise HTTPException(403, "só o dono do schema (ou quem tem MANAGE) remove volumes")
    name = v.full_name
    db.delete(v)
    db.commit()
    audit.record(db, category="structure", action="volume_dropped", username=p.username, object_type="volume", object_name=name)
    return {"ok": True, "message": "removido do catálogo; os arquivos continuam no storage"}


@router.get("/browse")
def browse(path: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    try:
        r = files.resolve(db, p, path)
        entries = files.list_dir(db, r)
    except (files.FileError, PermissionDenied) as e:
        raise _err(e)
    writable = bool(r.volume and can_on_volume(db, p, r.volume, "WRITE_VOLUME"))
    return {"path": r.display, "writable": writable,
            "entries": [{"name": e.name, "is_dir": e.is_dir, "size": e.size, "modified_at": e.modified_at,
                         "path": f"{r.display.rstrip('/')}/{e.name}"} for e in entries]}


@router.post("/upload")
async def upload(path: str = Form(...), overwrite: bool = Form(False), file: UploadFile = File(...),
                 db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    try:
        r = files.resolve(db, p, path, write=True)
        if file.size is not None and file.size > MAX_UPLOAD:
            raise files.FileError("arquivo maior que 512 MB: envie direto para o storage e use um local externo")
        target = files.upload(db, r, file.filename or "arquivo", file.file, overwrite=overwrite)
    except (files.FileError, PermissionDenied) as e:
        raise _err(e)
    audit.record(db, category="data", action="file_uploaded", username=p.username, object_type="volume",
                 object_name=r.volume.full_name if r.volume else None, detail={"file": file.filename, "path": r.display})
    return {"ok": True, "path": f"{r.display}/{file.filename}", "stored": bool(target)}


@router.get("/download")
def download(path: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    try:
        r = files.resolve(db, p, path)
        gen = files.download(db, r)
        first = next(gen, b"")
    except (files.FileError, PermissionDenied) as e:
        raise _err(e)
    audit.record(db, category="data", action="file_downloaded", username=p.username, object_type="volume",
                 object_name=r.volume.full_name if r.volume else (r.location.name if r.location else None),
                 detail={"path": r.display})
    name = r.display.rsplit("/", 1)[-1]

    def stream():
        yield first
        yield from gen
    return StreamingResponse(stream(), media_type=mimetypes.guess_type(name)[0] or "application/octet-stream",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.delete("/file")
def delete_file(path: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    try:
        r = files.resolve(db, p, path, write=True)
        if r.display.count("/") <= 4:
            raise files.FileError("não é possível apagar a raiz do volume")
        files.delete(db, r)
    except (files.FileError, PermissionDenied) as e:
        raise _err(e)
    audit.record(db, category="data", action="file_deleted", username=p.username, object_type="volume",
                 object_name=r.volume.full_name if r.volume else None, detail={"path": r.display})
    return {"ok": True}


# ----------------------------------------------------------------------------- locais externos
@router.get("/locations")
def list_locations(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    return [{"id": x.id, "name": x.name, "url": x.url, "comment": x.comment, "storage_id": x.storage_id,
             "created_by": x.created_by}
            for x in db.execute(select(ExternalLocation).order_by(ExternalLocation.name)).scalars()
            if can_on_location(db, p, x, "READ_FILES")]


class LocationIn(BaseModel):
    name: str
    url: str
    storage_id: int | None = None
    comment: str | None = None


@router.post("/locations")
def create_location(body: LocationIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if not p.is_admin:
        raise HTTPException(403, "só administradores criam locais externos")
    url = body.url.strip().rstrip("/")
    if not (url.startswith("abfss://") or url.startswith("/")):
        raise HTTPException(400, "use abfss://contêiner@conta.dfs.core.windows.net/pasta ou um caminho local")
    if body.storage_id and db.get(Storage, body.storage_id) is None:
        raise HTTPException(400, "storage não existe")
    try:
        name = cat_mod.norm_ident(body.name, "nome")
    except cat_mod.CatalogError as e:
        raise HTTPException(400, str(e))
    if db.execute(select(ExternalLocation).where(ExternalLocation.name == name)).scalar():
        raise HTTPException(400, "já existe um local externo com esse nome")
    loc = ExternalLocation(name=name, url=url, storage_id=body.storage_id, comment=body.comment, created_by=p.username)
    db.add(loc)
    db.commit()
    audit.record(db, category="governance", action="external_location_created", username=p.username,
                 object_type="external_location", object_name=name, detail={"url": url})
    return {"id": loc.id, "name": name}


@router.delete("/locations/{lid}")
def drop_location(lid: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if not p.is_admin:
        raise HTTPException(403)
    loc = db.get(ExternalLocation, lid)
    if loc is None:
        raise HTTPException(404)
    db.delete(loc)
    db.commit()
    audit.record(db, category="governance", action="external_location_dropped", username=p.username,
                 object_type="external_location", object_name=loc.name)
    return {"ok": True}
