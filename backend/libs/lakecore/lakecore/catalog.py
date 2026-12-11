"""Catálogo da plataforma: catalogo.schema.tabela, guardado no PostgreSQL.

Cada tabela aponta para uma pasta Delta no storage: {base}/{catalogo}/{schema}/{tabela}.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Catalog, Schema, Table
from .storage import storage_for_catalog, table_location

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,119}$")


class CatalogError(ValueError):
    pass


def norm_ident(name: str, what: str = "nome") -> str:
    n = (name or "").strip().strip("`").lower()
    if not _IDENT.match(n):
        raise CatalogError(f"{what} inválido: '{name}'. Use letras minúsculas, números e _ (começando por letra).")
    return n


def get_catalog(db: Session, name: str) -> Catalog | None:
    return db.execute(select(Catalog).where(Catalog.name == name.lower())).scalar()


def get_schema(db: Session, catalog: str, schema: str) -> Schema | None:
    return db.execute(select(Schema).join(Catalog).where(Catalog.name == catalog.lower(),
                                                         Schema.name == schema.lower())).scalar()


def get_table(db: Session, catalog: str, schema: str, table: str, include_dropped: bool = False) -> Table | None:
    q = (select(Table).join(Schema).join(Catalog)
         .where(Catalog.name == catalog.lower(), Schema.name == schema.lower(), Table.name == table.lower()))
    if not include_dropped:
        q = q.where(Table.dropped.is_(False))
    return db.execute(q).scalar()


def create_catalog(db: Session, name: str, *, comment: str | None = None, owner_group_id: int | None = None,
                   storage_id: int | None = None, created_by: str | None = None, if_not_exists: bool = False) -> Catalog:
    n = norm_ident(name, "nome de catálogo")
    existing = get_catalog(db, n)
    if existing:
        if if_not_exists:
            return existing
        raise CatalogError(f"catálogo '{n}' já existe")
    cat = Catalog(name=n, comment=comment, owner_group_id=owner_group_id, storage_id=storage_id, created_by=created_by)
    db.add(cat)
    db.flush()
    return cat


def create_schema(db: Session, catalog: str, name: str, *, comment: str | None = None,
                  owner_group_id: int | None = None, created_by: str | None = None,
                  if_not_exists: bool = False) -> Schema:
    cat = get_catalog(db, catalog)
    if cat is None:
        raise CatalogError(f"catálogo '{catalog}' não existe")
    n = norm_ident(name, "nome de schema")
    existing = get_schema(db, cat.name, n)
    if existing:
        if if_not_exists:
            return existing
        raise CatalogError(f"schema '{cat.name}.{n}' já existe")
    sch = Schema(catalog_id=cat.id, name=n, comment=comment, owner_group_id=owner_group_id, created_by=created_by)
    db.add(sch)
    db.flush()
    return sch


def ensure_table(db: Session, catalog: str, schema: str, table: str, *, created_by: str | None = None,
                 comment: str | None = None, source_connector_id: int | None = None,
                 create_schema_if_missing: bool = False) -> Table:
    t = get_table(db, catalog, schema, table, include_dropped=True)
    if t is not None:
        if t.dropped:
            t.dropped = False
        return t
    sch = get_schema(db, catalog, schema)
    if sch is None:
        if not create_schema_if_missing:
            raise CatalogError(f"schema '{catalog}.{schema}' não existe")
        if get_catalog(db, catalog) is None:
            create_catalog(db, catalog, created_by=created_by)
        sch = create_schema(db, catalog, schema, created_by=created_by)
    name = norm_ident(table, "nome de tabela")
    st = storage_for_catalog(db, sch.catalog)
    t = Table(schema_id=sch.id, name=name, format=get_settings().table_format,
              location=table_location(st, sch.catalog.name, sch.name, name), comment=comment,
              created_by=created_by, source_connector_id=source_connector_id)
    db.add(t)
    db.flush()
    return t


def sanitize_column(name: str) -> str:
    """Delta não aceita espaço, vírgula, ponto-e-vírgula, chaves, parênteses, = e quebras de linha."""
    n = re.sub(r"[ ,;{}()\n\t=.\-/:@#$%&*+?!\[\]'\"]+", "_", str(name)).strip("_")
    return n or "col"


# ----------------------------------------------------------------------------- volumes
def get_volume(db: Session, catalog: str, schema: str, name: str):
    from .models import Volume
    sch = get_schema(db, catalog, schema)
    if sch is None:
        return None
    return db.execute(select(Volume).where(Volume.schema_id == sch.id, Volume.name == name.lower())).scalar()


def list_volumes(db: Session, sch: Schema):
    from .models import Volume
    return list(db.execute(select(Volume).where(Volume.schema_id == sch.id).order_by(Volume.name)).scalars())


def create_volume(db: Session, catalog: str, schema: str, name: str, *, comment: str | None = None,
                  created_by: str | None = None):
    from .models import Volume
    from .storage import base_path
    sch = get_schema(db, catalog, schema)
    if sch is None:
        raise CatalogError(f"schema '{catalog}.{schema}' não existe")
    n = norm_ident(name, "nome do volume")
    st = storage_for_catalog(db, sch.catalog)
    v = Volume(schema_id=sch.id, name=n, comment=comment, created_by=created_by,
               location=f"{base_path(st)}/_volumes/{sch.catalog.name}/{sch.name}/{n}")
    db.add(v)
    db.flush()
    return v
