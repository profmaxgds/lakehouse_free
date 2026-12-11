"""Conexão de ferramentas de BI (Power BI, Excel) à plataforma.

Feed OData v4 (o conector "Feed OData" do Power BI) e CSV, com autenticação Básica:
usuário = login da plataforma, senha = token de acesso pessoal (PAT). A senha real nunca é usada,
o que funciona com MFA/SSO e permite revogar o acesso do Power BI sem trocar a senha da pessoa.

Os dados passam pelo gateway SQL com as permissões do dono do token: GRANTs, filtros de linha,
máscaras de coluna e auditoria valem igual ao editor SQL.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import math
import re
import threading
import time
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlencode
from xml.sax.saxutils import escape

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit
from lakecore.executor import json_safe, query_frame
from lakecore.models import ApiToken, BiDataset, User
from lakecore.permissions import PermissionDenied, Principal
from lakecore.security import hash_pat
from lakecore.sqlgateway import GatewayError, is_read_only

from lakecore import runtime

from ..deps import _user_from_token, client_ip, current_principal, get_db, require

router = APIRouter(prefix="/api/bi", tags=["bi"])
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,119}$")
PAGE = 50_000
CACHE_TTL = 600
_cache: dict[tuple[int, int], tuple[float, list[dict], pd.DataFrame]] = {}
_cache_lock = threading.Lock()


# ----------------------------------------------------------------------------- autenticação do feed
def _unauthorized(msg: str) -> HTTPException:
    return HTTPException(401, msg, headers={"WWW-Authenticate": 'Basic realm="Lakehouse", charset="UTF-8"'})


def bi_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            username, _, secret = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
        except Exception:
            raise _unauthorized("credencial Básica inválida")
        if not secret.startswith("lkp_"):
            raise _unauthorized("use seu usuário e um TOKEN de acesso pessoal como senha (Configurações > Minha conta)")
        try:
            user = _user_from_token(db, secret)
        except HTTPException as e:
            raise _unauthorized(str(e.detail))
        if user.username != username.strip().lower():
            raise _unauthorized("o token não pertence a este usuário")
    elif auth.lower().startswith("bearer "):
        user = _user_from_token(db, auth[7:].strip())
        if (getattr(user, "_claims", None) or {}).get("scp"):
            raise HTTPException(403, "sessão restrita: conclua o MFA ou a troca de senha")
    else:
        raise _unauthorized("autenticação necessária")
    p = Principal.from_user(user, ip=client_ip(request))
    if not (p.can("sql_read") or p.can("dashboards_view")):
        raise HTTPException(403, "seu perfil não permite ler dados para BI")
    return p


def _reader(p: Principal) -> Principal:
    """Leitor de relatórios lê pelo gateway como analista (somente SELECT; GRANTs e filtros continuam valendo)."""
    if p.can("sql_read"):
        return p
    return Principal(user_id=p.user_id, username=p.username, profile="analyst", group_ids=p.group_ids,
                     group_names=p.group_names, attributes=p.attributes, ip=p.ip)


def _visible(d: BiDataset, p: Principal) -> bool:
    return p.is_admin or d.owner_id == p.user_id or bool(set(d.shared_group_ids or []) & p.group_ids)


# ----------------------------------------------------------------------------- conversão de tipos
EDM = {"string": "Edm.String", "boolean": "Edm.Boolean", "tinyint": "Edm.Int32", "smallint": "Edm.Int32",
       "int": "Edm.Int32", "bigint": "Edm.Int64", "float": "Edm.Double", "double": "Edm.Double",
       "date": "Edm.Date", "timestamp": "Edm.DateTimeOffset", "timestamp_ntz": "Edm.DateTimeOffset"}


def edm_type(spark_type: str) -> str:
    t = spark_type.lower()
    if t.startswith("decimal"):
        return "Edm.Decimal"
    return EDM.get(t, "Edm.String")


def prop_name(col: str) -> str:
    n = re.sub(r"[^A-Za-z0-9_]", "_", col)
    return n if n and not n[0].isdigit() else f"c_{n}"


def _value(v: Any, edm: str) -> Any:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return None
    if v is pd.NaT:
        return None
    if edm == "Edm.DateTimeOffset":
        if isinstance(v, (pd.Timestamp, datetime)):
            ts = pd.Timestamp(v)
            ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
            return ts.strftime("%Y-%m-%dT%H:%M:%SZ")
        return str(v)
    if edm == "Edm.Date":
        return v.isoformat() if isinstance(v, (date, datetime, pd.Timestamp)) else str(v)
    if edm == "Edm.String":
        return v if isinstance(v, str) else json.dumps(json_safe(v), ensure_ascii=False) if isinstance(v, (dict, list)) else str(json_safe(v))
    if edm in ("Edm.Int32", "Edm.Int64"):
        return int(v)
    if edm in ("Edm.Double", "Edm.Decimal"):
        return float(v)
    if edm == "Edm.Boolean":
        return bool(v)
    return json_safe(v)


def _load(db: Session, d: BiDataset, p: Principal, fresh: bool) -> tuple[list[dict], pd.DataFrame]:
    key = (d.id, p.user_id)
    with _cache_lock:
        hit = _cache.get(key)
    if hit and not fresh and hit[0] > time.time():
        return hit[1], hit[2]
    try:
        cols, pdf, _ = query_frame(db, _reader(p), d.sql, source="bi", max_rows=d.max_rows,
                                   audit_detail={"dataset": d.name})
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    except GatewayError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, str(e).split("\n\nJVM stacktrace")[0][:1500])
    with _cache_lock:
        _cache[key] = (time.time() + CACHE_TTL, cols, pdf)
        for k in [k for k, v in _cache.items() if v[0] < time.time()]:
            _cache.pop(k, None)
    return cols, pdf


def _schema(db: Session, d: BiDataset, p: Principal) -> list[dict]:
    with _cache_lock:
        hit = _cache.get((d.id, p.user_id))
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        cols, _, _ = query_frame(db, _reader(p), d.sql, source="bi_schema", max_rows=0)
    except Exception:
        return []  # sem acesso ou SQL quebrado: o dataset some do $metadata deste usuário
    return cols


def _base(request: Request) -> str:
    # Endereço configurado na tela; sem ele, o endereço pelo qual a pessoa chegou
    configured = (runtime.setting("network").get("public_url") or "").strip().rstrip("/")
    return (configured or str(request.base_url).rstrip("/")) + "/api/bi/odata"


def _odata_json(data: dict) -> JSONResponse:
    return JSONResponse(data, headers={"OData-Version": "4.0"}, media_type="application/json;odata.metadata=minimal")


# ----------------------------------------------------------------------------- feed OData
@router.get("/odata")
@router.get("/odata/")
def service_document(request: Request, db: Session = Depends(get_db), p: Principal = Depends(bi_principal)):
    sets = [d for d in db.execute(select(BiDataset).order_by(BiDataset.name)).scalars() if _visible(d, p)]
    return _odata_json({"@odata.context": f"{_base(request)}/$metadata",
                        "value": [{"name": d.name, "kind": "EntitySet", "url": d.name, "title": d.label} for d in sets]})


@router.get("/odata/$metadata")
def metadata(request: Request, db: Session = Depends(get_db), p: Principal = Depends(bi_principal)):
    types, sets = [], []
    for d in db.execute(select(BiDataset).order_by(BiDataset.name)).scalars():
        if not _visible(d, p):
            continue
        cols = _schema(db, d, p)
        if not cols:
            continue
        props = ['<Property Name="_linha" Type="Edm.Int64" Nullable="false"/>'] + [
            f'<Property Name="{escape(prop_name(c["name"]))}" Type="{edm_type(c["type"])}"/>' for c in cols]
        types.append(f'<EntityType Name="{d.name}"><Key><PropertyRef Name="_linha"/></Key>{"".join(props)}</EntityType>')
        sets.append(f'<EntitySet Name="{d.name}" EntityType="Lakehouse.{d.name}"/>')
    xml = ('<?xml version="1.0" encoding="utf-8"?>'
           '<edmx:Edmx xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx" Version="4.0"><edmx:DataServices>'
           '<Schema xmlns="http://docs.oasis-open.org/odata/ns/edm" Namespace="Lakehouse">'
           + "".join(types) + '<EntityContainer Name="Container">' + "".join(sets) + "</EntityContainer></Schema>"
           "</edmx:DataServices></edmx:Edmx>")
    return Response(xml, media_type="application/xml", headers={"OData-Version": "4.0"})


def _dataset(db: Session, name: str, p: Principal) -> BiDataset:
    d = db.execute(select(BiDataset).where(BiDataset.name == name)).scalar()
    if d is None or not _visible(d, p):
        raise HTTPException(404, f"conjunto de dados '{name}' não encontrado ou não compartilhado com você")
    return d


@router.get("/odata/{name}")
def entity_set(name: str, request: Request, db: Session = Depends(get_db), p: Principal = Depends(bi_principal)):
    q = request.query_params
    if q.get("$filter") or q.get("$orderby") or q.get("$apply") or q.get("$expand"):
        return JSONResponse({"error": {"code": "501", "message": "filtros, ordenação e agregações no OData ainda não são suportados: "
                                       "coloque-os no SQL do conjunto de dados ou aplique no Power BI depois de carregar"}},
                            status_code=501, headers={"OData-Version": "4.0"})
    d = _dataset(db, name, p)
    skip = int(q.get("$skiptoken") or q.get("$skip") or 0)
    top = int(q["$top"]) if q.get("$top") else None
    cols, pdf = _load(db, d, p, fresh=skip == 0)
    edms = [edm_type(c["type"]) for c in cols]
    names = [prop_name(c["name"]) for c in cols]
    select_ = [s.strip() for s in q.get("$select", "").split(",") if s.strip()]
    size = min(top, PAGE) if top else PAGE
    chunk = pdf.iloc[skip: skip + size]
    rows = []
    for i, rec in enumerate(chunk.itertuples(index=False, name=None)):
        row = {"_linha": skip + i + 1}
        for n, e, v in zip(names, edms, rec):
            if not select_ or n in select_:
                row[n] = _value(v, e)
        rows.append(row)
    out = {"@odata.context": f"{_base(request)}/$metadata#{d.name}", "value": rows}
    end = skip + len(rows)
    limit = min(len(pdf), skip + top) if top else len(pdf)
    if end < limit:
        params = {"$skiptoken": end}
        if top:
            params["$top"] = top - (end - skip)
        if select_:
            params["$select"] = ",".join(select_)
        out["@odata.nextLink"] = f"{_base(request)}/{d.name}?{urlencode(params)}"
    return _odata_json(out)


@router.get("/csv/{name}")
def csv_export(name: str, db: Session = Depends(get_db), p: Principal = Depends(bi_principal)):
    d = _dataset(db, name, p)
    cols, pdf = _load(db, d, p, fresh=True)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([c["name"] for c in cols])
    edms = [edm_type(c["type"]) for c in cols]
    for rec in pdf.itertuples(index=False, name=None):
        w.writerow(["" if (x := _value(v, e)) is None else x for v, e in zip(rec, edms)])
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename={d.name}.csv"})


# ----------------------------------------------------------------------------- cadastro (tela)
def ds_out(d: BiDataset, p: Principal) -> dict:
    return {"id": d.id, "name": d.name, "label": d.label, "description": d.description, "sql": d.sql,
            "shared_group_ids": d.shared_group_ids or [], "max_rows": d.max_rows, "updated_at": d.updated_at,
            "can_edit": d.owner_id == p.user_id or p.is_admin}


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_view"))):
    return [ds_out(d, p) for d in db.execute(select(BiDataset).order_by(BiDataset.name)).scalars() if _visible(d, p)]


class DatasetIn(BaseModel):
    name: str
    label: str
    description: str | None = None
    sql: str
    shared_group_ids: list[int] = []
    max_rows: int = Field(2_000_000, ge=1, le=20_000_000)


@router.post("/datasets")
def save_dataset(body: DatasetIn, did: int | None = None, db: Session = Depends(get_db),
                 p: Principal = Depends(require("dashboards_edit"))):
    if not _NAME.match(body.name):
        raise HTTPException(400, "nome inválido: use letras, números e _ (será o nome da tabela no Power BI)")
    if not is_read_only(body.sql):
        raise HTTPException(400, "o conjunto de dados precisa ser um SELECT")
    if did:
        d = db.get(BiDataset, did)
        if d is None or (d.owner_id != p.user_id and not p.is_admin):
            raise HTTPException(403)
    else:
        if db.execute(select(BiDataset).where(BiDataset.name == body.name)).scalar():
            raise HTTPException(409, "já existe um conjunto com esse nome")
        d = BiDataset(owner_id=p.user_id)
    for k, v in body.model_dump().items():
        setattr(d, k, v)
    db.add(d)
    db.commit()
    with _cache_lock:
        for k in [k for k in _cache if k[0] == d.id]:
            _cache.pop(k, None)
    audit.record(db, category="config", action="bi_dataset_saved", username=p.username, ip=p.ip, object_name=d.name,
                 detail={"sql": d.sql[:2000], "shared_group_ids": d.shared_group_ids})
    return ds_out(d, p)


@router.delete("/datasets/{did}")
def delete_dataset(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_edit"))):
    d = db.get(BiDataset, did)
    if d is None or (d.owner_id != p.user_id and not p.is_admin):
        raise HTTPException(403)
    db.delete(d)
    db.commit()
    audit.record(db, category="config", action="bi_dataset_deleted", username=p.username, object_name=d.name)
    return {"ok": True}


class PreviewIn(BaseModel):
    sql: str


@router.post("/datasets/preview")
def preview(body: PreviewIn, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_view"))):
    try:
        cols, pdf, truncated = query_frame(db, _reader(p), body.sql, source="bi_preview", max_rows=50)
    except PermissionDenied as e:
        raise HTTPException(403, str(e))
    except Exception as e:
        raise HTTPException(400, str(e).split("\n\nJVM stacktrace")[0][:1500])
    edms = [edm_type(c["type"]) for c in cols]
    return {"columns": [{**c, "edm": e} for c, e in zip(cols, edms)],
            "rows": [[_value(v, e) for v, e in zip(r, edms)] for r in pdf.itertuples(index=False, name=None)]}


@router.get("/pbids/{name}")
def pbids(name: str, request: Request, db: Session = Depends(get_db), p: Principal = Depends(require("dashboards_view"))):
    """Arquivo .pbids: dois cliques abrem o Power BI Desktop já apontando para o feed."""
    _dataset(db, name, p)
    content = {"version": "0.1", "connections": [{"details": {"protocol": "odata", "address": {"url": f"{_base(request)}/{name}"}},
                                                  "options": {}, "mode": "Import"}]}
    return Response(json.dumps(content, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename=lakehouse-{name}.pbids"})
