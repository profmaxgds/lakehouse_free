"""Explorador do catálogo, acessos, filtros de linha, máscaras e pedidos de acesso."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit, catalog as cat_mod
from lakecore.executor import refresh_columns, run_sql
from lakecore.models import (PRIVILEGES, AccessRequest, Catalog, Grant, Group, MaskPolicy, RowFilter, Schema,
                             Table, User)
from lakecore.permissions import (PermissionDenied, Principal, can_manage, can_on_catalog, can_on_schema,
                                  can_on_table, can_on_volume, can_see_catalog, can_see_schema)
from lakecore.sqlgateway import GatewayError

from ..deps import current_principal, get_db, require

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


def _table_out(t: Table, full: bool = False) -> dict:
    d = {"id": t.id, "name": t.name, "full_name": t.full_name, "kind": t.kind, "comment": t.comment,
         "updated_at": t.updated_at, "source_connector_id": t.source_connector_id}
    if full:
        d.update({"columns": t.columns or [], "column_tags": t.column_tags or {}, "tags": t.tags or [],
                  "format": t.format, "location": t.location, "view_sql": t.view_sql, "created_by": t.created_by,
                  "created_at": t.created_at, "selo": (t.properties or {}).get("selo"),
                  "clustering_columns": (t.properties or {}).get("clustering_columns") or [],
                  "pipeline": (t.properties or {}).get("pipeline")})
    return d


@router.get("/tree")
def tree(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    out = []
    for c in db.execute(select(Catalog).order_by(Catalog.name)).scalars():
        if not can_see_catalog(db, p, c):
            continue
        schemas = []
        for s in sorted(c.schemas, key=lambda x: x.name):
            if not can_see_schema(db, p, s):
                continue
            tables = [_table_out(t) for t in sorted(s.tables, key=lambda x: x.name)
                      if not t.dropped and can_on_table(db, p, t, "SELECT")]
            vols = [{"id": v.id, "name": v.name, "comment": v.comment, "path": f"/Volumes/{c.name}/{s.name}/{v.name}"}
                    for v in cat_mod.list_volumes(db, s) if can_on_volume(db, p, v, "READ_VOLUME")]
            schemas.append({"id": s.id, "name": s.name, "comment": s.comment, "tables": tables, "volumes": vols})
        out.append({"id": c.id, "name": c.name, "comment": c.comment, "owner_group_id": c.owner_group_id,
                    "storage_id": c.storage_id, "schemas": schemas})
    return out


class CatalogIn(BaseModel):
    name: str
    comment: str | None = None
    owner_group_id: int | None = None
    storage_id: int | None = None


@router.post("/catalogs")
def create_catalog(body: CatalogIn, db: Session = Depends(get_db), p: Principal = Depends(require("create_catalog"))):
    try:
        c = cat_mod.create_catalog(db, body.name, comment=body.comment, owner_group_id=body.owner_group_id,
                                   storage_id=body.storage_id, created_by=p.username)
    except cat_mod.CatalogError as e:
        raise HTTPException(400, str(e))
    db.commit()
    audit.record(db, category="structure", action="catalog_created", username=p.username, ip=p.ip,
                 object_type="catalog", object_name=c.name)
    return {"id": c.id, "name": c.name}


@router.put("/catalogs/{catalog_id}")
def update_catalog(catalog_id: int, body: CatalogIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    c = db.get(Catalog, catalog_id)
    if c is None:
        raise HTTPException(404)
    if not can_manage(db, p, "catalog", c):
        raise HTTPException(403, "sem permissão MANAGE no catálogo")
    c.comment, c.owner_group_id = body.comment, body.owner_group_id
    if p.is_admin:
        c.storage_id = body.storage_id
    db.commit()
    audit.record(db, category="structure", action="catalog_updated", username=p.username, object_type="catalog",
                 object_name=c.name, detail={"owner_group_id": c.owner_group_id, "storage_id": c.storage_id})
    return {"ok": True}


@router.delete("/catalogs/{catalog_id}")
def delete_catalog(catalog_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("create_catalog"))):
    c = db.get(Catalog, catalog_id)
    if c is None:
        raise HTTPException(404)
    if any(not t.dropped for s in c.schemas for t in s.tables):
        raise HTTPException(400, "o catálogo ainda tem tabelas; remova-as antes")
    db.delete(c)
    db.commit()
    audit.record(db, category="structure", action="catalog_deleted", username=p.username, object_type="catalog", object_name=c.name)
    return {"ok": True}


class SchemaIn(BaseModel):
    catalog: str
    name: str
    comment: str | None = None
    owner_group_id: int | None = None


@router.post("/schemas")
def create_schema(body: SchemaIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    c = cat_mod.get_catalog(db, body.catalog)
    if c is None:
        raise HTTPException(404, "catálogo não existe")
    if not (p.can("sql_ddl") and can_on_catalog(db, p, c, "CREATE_SCHEMA")):
        raise HTTPException(403, "sem permissão CREATE_SCHEMA")
    try:
        s = cat_mod.create_schema(db, c.name, body.name, comment=body.comment, owner_group_id=body.owner_group_id,
                                  created_by=p.username)
    except cat_mod.CatalogError as e:
        raise HTTPException(400, str(e))
    db.commit()
    audit.record(db, category="structure", action="schema_created", username=p.username, object_type="schema",
                 object_name=f"{c.name}.{s.name}")
    return {"id": s.id, "name": s.name}


@router.put("/schemas/{schema_id}")
def update_schema(schema_id: int, body: SchemaIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    s = db.get(Schema, schema_id)
    if s is None:
        raise HTTPException(404)
    if not can_manage(db, p, "schema", s):
        raise HTTPException(403, "sem permissão MANAGE no schema")
    s.comment, s.owner_group_id = body.comment, body.owner_group_id
    db.commit()
    return {"ok": True}


@router.delete("/schemas/{schema_id}")
def delete_schema(schema_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    s = db.get(Schema, schema_id)
    if s is None:
        raise HTTPException(404)
    if not can_manage(db, p, "schema", s):
        raise HTTPException(403)
    if any(not t.dropped for t in s.tables):
        raise HTTPException(400, "o schema ainda tem tabelas")
    db.delete(s)
    db.commit()
    audit.record(db, category="structure", action="schema_deleted", username=p.username, object_type="schema",
                 object_name=f"{s.catalog.name}.{s.name}")
    return {"ok": True}


def _get_table(db: Session, p: Principal, table_id: int, priv: str = "SELECT") -> Table:
    t = db.get(Table, table_id)
    if t is None or t.dropped:
        raise HTTPException(404, "tabela não encontrada")
    if not can_on_table(db, p, t, priv):
        raise HTTPException(403, f"sem permissão {priv}")
    return t


@router.get("/tables/{table_id}")
def table_detail(table_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    t = _get_table(db, p, table_id)
    d = _table_out(t, full=True)
    d["can_manage"] = can_manage(db, p, "table", t)
    d["can_modify"] = can_on_table(db, p, t, "MODIFY")
    if not d["can_manage"]:
        d.pop("location", None)
    # linhagem simples: conector de origem e tabelas que a citam em views
    d["downstream_views"] = [x.full_name for x in db.execute(select(Table).where(Table.kind == "view", Table.dropped.is_(False))).scalars()
                             if x.view_sql and t.full_name in x.view_sql.lower()]
    return d


@router.post("/tables/{table_id}/refresh")
def table_refresh(table_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    t = _get_table(db, p, table_id)
    cols = refresh_columns(db, t)
    db.commit()
    return {"columns": cols}


@router.get("/tables/{table_id}/preview")
def table_preview(table_id: int, limit: int = 100, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    t = _get_table(db, p, table_id)
    try:
        r = run_sql(db, p, f"SELECT * FROM {t.full_name} LIMIT {min(limit, 1000)}", source="preview")
    except (PermissionDenied, GatewayError) as e:
        raise HTTPException(403 if isinstance(e, PermissionDenied) else 400, str(e))
    return {"columns": r.columns, "rows": r.rows}


@router.get("/tables/{table_id}/history")
def table_history(table_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    t = _get_table(db, p, table_id)
    if t.format != "delta":
        return {"columns": [], "rows": []}
    try:
        r = run_sql(db, p, f"DESCRIBE HISTORY {t.full_name}", source="catalog")
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"columns": r.columns, "rows": r.rows}


class TableMetaIn(BaseModel):
    comment: str | None = None
    tags: list[str] = []
    column_tags: dict[str, list[str]] = {}
    column_comments: dict[str, str] = {}


@router.put("/tables/{table_id}")
def table_update(table_id: int, body: TableMetaIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    t = _get_table(db, p, table_id)
    if not can_manage(db, p, "table", t):
        raise HTTPException(403, "só donos ou quem tem MANAGE altera metadados")
    t.comment, t.tags = body.comment, body.tags
    t.column_tags = {k: v for k, v in body.column_tags.items() if v}
    cols = [dict(c) for c in (t.columns or [])]
    for c in cols:
        if c["name"] in body.column_comments:
            c["comment"] = body.column_comments[c["name"]]
    t.columns = cols
    db.commit()
    audit.record(db, category="governance", action="table_metadata_updated", username=p.username,
                 object_type="table", object_name=t.full_name, detail={"column_tags": t.column_tags, "tags": t.tags})
    return {"ok": True}


@router.delete("/tables/{table_id}")
def table_drop(table_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    t = _get_table(db, p, table_id, "MANAGE")
    t.dropped = True
    db.commit()
    audit.record(db, category="structure", action="table_dropped", username=p.username, object_type="table", object_name=t.full_name)
    return {"ok": True}


# ----------------------------------------------------------------------------- acessos
def _securable(db: Session, typ: str, oid: int):
    from lakecore.models import ExternalLocation, Volume
    model = {"catalog": Catalog, "schema": Schema, "table": Table, "volume": Volume,
             "external_location": ExternalLocation}.get(typ)
    if model is None:
        raise HTTPException(400, "tipo inválido")
    obj = db.get(model, oid)
    if obj is None:
        raise HTTPException(404)
    return obj


def _sec_name(obj, typ) -> str:
    if typ == "volume":
        return obj.full_name
    if typ == "external_location":
        return obj.name
    if typ == "catalog":
        return obj.name
    if typ == "schema":
        return f"{obj.catalog.name}.{obj.name}"
    return obj.full_name


@router.get("/grants/{typ}/{oid}")
def list_grants(typ: str, oid: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    obj = _securable(db, typ, oid)
    if not (can_manage(db, p, typ, obj) or p.can("audit_read")):
        raise HTTPException(403)
    rows = db.execute(select(Grant).where(Grant.securable_type == typ, Grant.securable_id == oid)).scalars()
    return {"privileges": PRIVILEGES, "grants": [
        {"id": g.id, "group_id": g.group_id, "group": g.group.name, "privilege": g.privilege,
         "expires_at": g.expires_at, "granted_by": g.granted_by, "created_at": g.created_at} for g in rows]}


class GrantIn(BaseModel):
    securable_type: str
    securable_id: int
    group_id: int
    privileges: list[str]
    expires_at: datetime | None = None


@router.post("/grants")
def add_grant(body: GrantIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    obj = _securable(db, body.securable_type, body.securable_id)
    if not can_manage(db, p, body.securable_type, obj):
        raise HTTPException(403, "só administradores, donos ou quem tem MANAGE concede acesso")
    if db.get(Group, body.group_id) is None:
        raise HTTPException(404, "grupo não existe")
    for pv in body.privileges:
        if pv not in PRIVILEGES:
            raise HTTPException(400, f"privilégio inválido: {pv}")
        exists = db.execute(select(Grant).where(Grant.group_id == body.group_id, Grant.securable_type == body.securable_type,
                                                Grant.securable_id == body.securable_id, Grant.privilege == pv)).scalar()
        if exists:
            exists.expires_at = body.expires_at
        else:
            db.add(Grant(group_id=body.group_id, securable_type=body.securable_type, securable_id=body.securable_id,
                         privilege=pv, expires_at=body.expires_at, granted_by=p.username))
    db.commit()
    audit.record(db, category="governance", action="grant", username=p.username, ip=p.ip, object_type=body.securable_type,
                 object_name=_sec_name(obj, body.securable_type),
                 detail={"group_id": body.group_id, "privileges": body.privileges, "expires_at": body.expires_at})
    return {"ok": True}


@router.delete("/grants/{grant_id}")
def revoke(grant_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    g = db.get(Grant, grant_id)
    if g is None:
        raise HTTPException(404)
    obj = _securable(db, g.securable_type, g.securable_id)
    if not can_manage(db, p, g.securable_type, obj):
        raise HTTPException(403)
    db.delete(g)
    db.commit()
    audit.record(db, category="governance", action="revoke", username=p.username, ip=p.ip, object_type=g.securable_type,
                 object_name=_sec_name(obj, g.securable_type), detail={"group": g.group.name, "privilege": g.privilege})
    return {"ok": True}


# ----------------------------------------------------------------------------- pedidos de acesso
class AccessRequestIn(BaseModel):
    securable_type: str
    securable_id: int
    group_id: int
    privilege: str = "SELECT"
    justification: str | None = None


@router.post("/access-requests")
def request_access(body: AccessRequestIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    _securable(db, body.securable_type, body.securable_id)
    r = AccessRequest(user_id=p.user_id, **body.model_dump())
    db.add(r)
    db.commit()
    audit.record(db, category="governance", action="access_requested", username=p.username,
                 object_type=body.securable_type, object_name=str(body.securable_id), detail=body.model_dump())
    return {"id": r.id}


@router.get("/access-requests")
def list_requests(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    out = []
    for r in db.execute(select(AccessRequest).order_by(AccessRequest.id.desc()).limit(200)).scalars():
        obj = db.get({"catalog": Catalog, "schema": Schema, "table": Table}[r.securable_type], r.securable_id)
        if obj is None:
            continue
        mine = r.user_id == p.user_id
        if not (mine or can_manage(db, p, r.securable_type, obj)):
            continue
        u, g = db.get(User, r.user_id), db.get(Group, r.group_id)
        out.append({"id": r.id, "user": u.username if u else None, "group": g.name if g else None,
                    "object": _sec_name(obj, r.securable_type), "securable_type": r.securable_type,
                    "privilege": r.privilege, "justification": r.justification, "status": r.status,
                    "decided_by": r.decided_by, "created_at": r.created_at, "can_decide": not mine or p.is_admin})
    return out


class DecisionIn(BaseModel):
    approve: bool
    expires_at: datetime | None = None


@router.post("/access-requests/{rid}/decide")
def decide(rid: int, body: DecisionIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    r = db.get(AccessRequest, rid)
    if r is None or r.status != "pending":
        raise HTTPException(404)
    obj = _securable(db, r.securable_type, r.securable_id)
    if not can_manage(db, p, r.securable_type, obj):
        raise HTTPException(403)
    r.status, r.decided_by = ("approved" if body.approve else "denied"), p.username
    if body.approve:
        privs = {r.privilege}
        if r.securable_type in {"schema", "table"}:
            sch = obj if r.securable_type == "schema" else obj.schema
            for typ, oid, pv in [("catalog", sch.catalog_id, "USE_CATALOG"), ("schema", sch.id, "USE_SCHEMA")]:
                if not db.execute(select(Grant).where(Grant.group_id == r.group_id, Grant.securable_type == typ,
                                                      Grant.securable_id == oid, Grant.privilege == pv)).scalar():
                    db.add(Grant(group_id=r.group_id, securable_type=typ, securable_id=oid, privilege=pv,
                                 granted_by=p.username, expires_at=body.expires_at))
        for pv in privs:
            db.add(Grant(group_id=r.group_id, securable_type=r.securable_type, securable_id=r.securable_id,
                         privilege=pv, granted_by=p.username, expires_at=body.expires_at))
    db.commit()
    audit.record(db, category="governance", action="access_" + r.status, username=p.username,
                 object_type=r.securable_type, object_name=_sec_name(obj, r.securable_type), detail={"request_id": rid})
    return {"ok": True}


# ----------------------------------------------------------------------------- filtros e máscaras
class RowFilterIn(BaseModel):
    table_id: int
    name: str
    expression: str
    exempt_group_ids: list[int] = []
    enabled: bool = True


@router.get("/row-filters")
def list_row_filters(table_id: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    q = select(RowFilter)
    if table_id:
        q = q.where(RowFilter.table_id == table_id)
    out = []
    for rf in db.execute(q).scalars():
        t = db.get(Table, rf.table_id)
        if t and (can_manage(db, p, "table", t) or p.can("audit_read")):
            out.append({"id": rf.id, "table_id": rf.table_id, "table": t.full_name, "name": rf.name,
                        "expression": rf.expression, "exempt_group_ids": rf.exempt_group_ids, "enabled": rf.enabled})
    return out


@router.post("/row-filters")
def save_row_filter(body: RowFilterIn, rid: int | None = None, db: Session = Depends(get_db),
                    p: Principal = Depends(require("manage_policies"))):
    t = db.get(Table, body.table_id)
    if t is None or not can_manage(db, p, "table", t):
        raise HTTPException(403)
    import sqlglot
    try:
        sqlglot.parse_one("SELECT 1 WHERE " + body.expression.replace("{user}", "'u'").replace("{attr:", "'a").replace("}", "'"), read="spark")
    except Exception as e:
        raise HTTPException(400, f"expressão inválida: {e}")
    rf = db.get(RowFilter, rid) if rid else RowFilter()
    for k, v in body.model_dump().items():
        setattr(rf, k, v)
    db.add(rf)
    db.commit()
    audit.record(db, category="governance", action="row_filter_saved", username=p.username, object_type="table",
                 object_name=t.full_name, detail=body.model_dump())
    return {"id": rf.id}


@router.delete("/row-filters/{rid}")
def delete_row_filter(rid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_policies"))):
    rf = db.get(RowFilter, rid)
    if rf is None:
        raise HTTPException(404)
    db.delete(rf)
    db.commit()
    audit.record(db, category="governance", action="row_filter_deleted", username=p.username, object_name=str(rid))
    return {"ok": True}


class MaskIn(BaseModel):
    tag: str
    mask_expression: str = "'***'"
    exempt_group_ids: list[int] = []
    enabled: bool = True


@router.get("/masks")
def list_masks(db: Session = Depends(get_db), _: Principal = Depends(current_principal)):
    return [{"id": m.id, "tag": m.tag, "mask_expression": m.mask_expression, "exempt_group_ids": m.exempt_group_ids,
             "enabled": m.enabled} for m in db.execute(select(MaskPolicy).order_by(MaskPolicy.tag)).scalars()]


@router.post("/masks")
def save_mask(body: MaskIn, mid: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("manage_policies"))):
    m = db.get(MaskPolicy, mid) if mid else db.execute(select(MaskPolicy).where(MaskPolicy.tag == body.tag)).scalar() or MaskPolicy()
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    db.add(m)
    db.commit()
    audit.record(db, category="governance", action="mask_saved", username=p.username, object_name=body.tag, detail=body.model_dump())
    return {"id": m.id}


@router.delete("/masks/{mid}")
def delete_mask(mid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_policies"))):
    m = db.get(MaskPolicy, mid)
    if m is None:
        raise HTTPException(404)
    db.delete(m)
    db.commit()
    audit.record(db, category="governance", action="mask_deleted", username=p.username, object_name=m.tag)
    return {"ok": True}


# ----------------------------------------------------------------------------- descoberta e linhagem
@router.get("/search")
def search(q: str = "", seal: str | None = None, tag: str | None = None, limit: int = 50,
           db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore import discovery
    return discovery.search(db, p, q, seal=seal, tag=tag, limit=min(limit, 200))


@router.get("/tables/{table_id}/lineage")
def table_lineage(table_id: int, depth: int = 3, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore import lineage
    t = _get_table(db, p, table_id)
    g = lineage.graph(db, t.full_name, depth=max(1, min(depth, 6)))
    # nomes de tabelas que a pessoa não pode ver aparecem como "restrita" (sem expor o nome)
    visible = {}
    for n in g["nodes"]:
        nid = n["id"]
        if nid.count(".") == 2:
            c, s_, name = nid.split(".")
            other = cat_mod.get_table(db, c, s_, name)
            if other is not None:
                n["table_id"] = other.id
                n["kind"] = other.kind
                n["selo"] = (other.properties or {}).get("selo")
                if not can_on_table(db, p, other, "SELECT") and not p.is_admin:
                    visible[nid] = f"restrita #{other.id}"
                    n["restricted"] = True
            else:
                n["kind"] = "origem"
        else:
            n["kind"] = "origem"
    if visible:
        for n in g["nodes"]:
            n["id"] = visible.get(n["id"], n["id"])
        for e in g["edges"]:
            e["from"], e["to"] = visible.get(e["from"], e["from"]), visible.get(e["to"], e["to"])
        for c in g["columns"]:
            c["source_table"] = visible.get(c["source_table"], c["source_table"])
        for c in g["used_by"]:
            c["target_table"] = visible.get(c["target_table"], c["target_table"])
    g["table"] = t.full_name
    return g


@router.get("/tables/{table_id}/impact")
def table_impact(table_id: int, column: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore import lineage
    t = _get_table(db, p, table_id)
    return lineage.impact(db, t.full_name, column)


class TableProps(BaseModel):
    selo: str | None = None                       # certificada | obsoleta | None
    clustering_columns: list[str] | None = None   # usadas pela manutenção (OPTIMIZE ZORDER BY)


@router.put("/tables/{table_id}/properties")
def table_properties(table_id: int, body: TableProps, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    from lakecore.discovery import SEALS
    t = _get_table(db, p, table_id)
    if not can_manage(db, p, "table", t):
        raise HTTPException(403, "só o dono da tabela (ou quem tem MANAGE) muda selo e clusterização")
    props = dict(t.properties or {})
    fields = body.model_fields_set
    if "selo" in fields:
        if body.selo and body.selo not in SEALS:
            raise HTTPException(400, "selo: certificada ou obsoleta")
        if body.selo:
            props["selo"] = body.selo
        else:
            props.pop("selo", None)
    if "clustering_columns" in fields:
        names = {c["name"] for c in (t.columns or [])}
        cols = [c.strip() for c in (body.clustering_columns or []) if c.strip()]
        bad = [c for c in cols if c not in names]
        if bad:
            raise HTTPException(400, f"colunas inexistentes: {', '.join(bad)}")
        if len(cols) > 4:
            raise HTTPException(400, "use no máximo 4 colunas de clusterização")
        props["clustering_columns"] = cols
    t.properties = props
    db.commit()
    audit.record(db, category="structure", action="table_properties", username=p.username, object_type="table",
                 object_name=t.full_name, detail={k: props.get(k) for k in ("selo", "clustering_columns")})
    return {"selo": props.get("selo"), "clustering_columns": props.get("clustering_columns") or []}
