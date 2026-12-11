"""Perfis (o que a pessoa pode fazer) e privilégios no catálogo (sobre o quê)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import Catalog, Grant, Schema, Table, User

ALL_CAPS = {
    "manage_users", "manage_vaults", "manage_credentials", "manage_storage", "manage_settings",
    "manage_connectors", "run_connectors", "create_catalog", "manage_policies",
    "sql_read", "sql_write", "sql_ddl", "notebooks", "dashboards_edit", "dashboards_view", "audit_read",
}

PROFILE_CAPS: dict[str, set[str]] = {
    "admin": set(ALL_CAPS),
    "catalog_owner": {"sql_read", "sql_write", "sql_ddl", "notebooks", "dashboards_edit", "dashboards_view",
                      "manage_policies", "run_connectors"},
    "data_engineer": {"sql_read", "sql_write", "sql_ddl", "notebooks", "dashboards_edit", "dashboards_view",
                      "manage_connectors", "run_connectors"},
    "analyst": {"sql_read", "notebooks", "dashboards_edit", "dashboards_view"},
    "report_viewer": {"dashboards_view"},
    "auditor": {"audit_read"},
}


@dataclass
class Principal:
    user_id: int
    username: str
    profile: str
    group_ids: set[int] = field(default_factory=set)
    group_names: list[str] = field(default_factory=list)
    attributes: dict[str, Any] = field(default_factory=dict)
    ip: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.profile == "admin"

    def can(self, cap: str) -> bool:
        return cap in PROFILE_CAPS.get(self.profile, set())

    @classmethod
    def from_user(cls, u: User, ip: str | None = None) -> "Principal":
        return cls(user_id=u.id, username=u.username, profile=u.profile,
                   group_ids={g.id for g in u.groups}, group_names=[g.name for g in u.groups],
                   attributes=u.attributes or {}, ip=ip)


class PermissionDenied(Exception):
    pass


def _active_grants(db: Session, p: Principal, pairs: list[tuple[str, int]]) -> list[Grant]:
    if not p.group_ids or not pairs:
        return []
    now = datetime.now(timezone.utc)
    conds = [(Grant.securable_type == t) & (Grant.securable_id == i) for t, i in pairs]
    q = select(Grant).where(Grant.group_id.in_(p.group_ids), or_(*conds),
                            or_(Grant.expires_at.is_(None), Grant.expires_at > now))
    return list(db.execute(q).scalars())


def _has(grants: list[Grant], levels: list[tuple[str, int]], priv: str) -> bool:
    keys = set(levels)
    return any((g.securable_type, g.securable_id) in keys and g.privilege in (priv, "ALL_PRIVILEGES") for g in grants)


def is_catalog_owner(p: Principal, cat: Catalog) -> bool:
    return p.is_admin or (cat.owner_group_id is not None and cat.owner_group_id in p.group_ids)


def is_schema_owner(p: Principal, sch: Schema) -> bool:
    return is_catalog_owner(p, sch.catalog) or (sch.owner_group_id is not None and sch.owner_group_id in p.group_ids)


def can_on_catalog(db: Session, p: Principal, cat: Catalog, priv: str) -> bool:
    if is_catalog_owner(p, cat):
        return True
    g = _active_grants(db, p, [("catalog", cat.id)])
    return _has(g, [("catalog", cat.id)], priv)


def can_on_schema(db: Session, p: Principal, sch: Schema, priv: str) -> bool:
    if is_schema_owner(p, sch):
        return True
    cat = sch.catalog
    levels = [("catalog", cat.id), ("schema", sch.id)]
    g = _active_grants(db, p, levels)
    return (_has(g, [("catalog", cat.id)], "USE_CATALOG") and
            (_has(g, levels, "USE_SCHEMA")) and _has(g, levels, priv))


def can_on_table(db: Session, p: Principal, tbl: Table, priv: str) -> bool:
    sch = tbl.schema
    if is_schema_owner(p, sch):
        return True
    cat = sch.catalog
    levels = [("catalog", cat.id), ("schema", sch.id), ("table", tbl.id)]
    g = _active_grants(db, p, levels)
    return (_has(g, [("catalog", cat.id)], "USE_CATALOG") and
            _has(g, [("catalog", cat.id), ("schema", sch.id)], "USE_SCHEMA") and
            _has(g, levels, priv))


def can_see_catalog(db: Session, p: Principal, cat: Catalog) -> bool:
    return can_on_catalog(db, p, cat, "USE_CATALOG")


def can_see_schema(db: Session, p: Principal, sch: Schema) -> bool:
    if is_schema_owner(p, sch):
        return True
    cat = sch.catalog
    g = _active_grants(db, p, [("catalog", cat.id), ("schema", sch.id)])
    return _has(g, [("catalog", cat.id)], "USE_CATALOG") and _has(g, [("catalog", cat.id), ("schema", sch.id)], "USE_SCHEMA")


def can_manage(db: Session, p: Principal, securable_type: str, obj) -> bool:
    """Quem pode conceder acesso: admin, dono, ou quem tem MANAGE."""
    if securable_type == "catalog":
        return can_on_catalog(db, p, obj, "MANAGE")
    if securable_type == "schema":
        return can_on_schema(db, p, obj, "MANAGE")
    if securable_type == "volume":
        return can_on_volume(db, p, obj, "MANAGE")
    if securable_type == "external_location":
        return can_on_location(db, p, obj, "MANAGE")
    return can_on_table(db, p, obj, "MANAGE")


def can_on_volume(db: Session, p: Principal, vol, priv: str) -> bool:
    """READ_VOLUME / WRITE_VOLUME no volume, no schema ou no catálogo (com USE_CATALOG e USE_SCHEMA)."""
    sch = vol.schema
    if is_schema_owner(p, sch):
        return True
    cat = sch.catalog
    levels = [("catalog", cat.id), ("schema", sch.id), ("volume", vol.id)]
    g = _active_grants(db, p, levels)
    return (_has(g, [("catalog", cat.id)], "USE_CATALOG") and
            _has(g, [("catalog", cat.id), ("schema", sch.id)], "USE_SCHEMA") and _has(g, levels, priv))


def can_on_location(db: Session, p: Principal, loc, priv: str) -> bool:
    if p.is_admin or (loc.owner_group_id is not None and loc.owner_group_id in p.group_ids):
        return True
    return _has(_active_grants(db, p, [("external_location", loc.id)]), [("external_location", loc.id)], priv)
