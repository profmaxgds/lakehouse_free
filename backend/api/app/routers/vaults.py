"""Cofres (Azure Key Vault), credenciais e storage — tudo configurado pela tela."""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit
from lakecore.models import Connector, Credential, Storage, Vault
from lakecore.permissions import Principal
from lakecore.security import encrypt
from lakecore.spark import get_spark
from lakecore.storage import StorageError, base_path, describe
from lakecore.vault import CREDENTIAL_FIELDS, VaultError, client_for, normalize_secret_name, write_credential

from ..deps import current_principal, get_db, require, save_version

router = APIRouter(prefix="/api", tags=["vaults"])


# ----------------------------------------------------------------------------- cofres
def vault_out(v: Vault) -> dict:
    cfg = {k: val for k, val in (v.config or {}).items() if k != "client_secret_enc"}
    cfg["has_client_secret"] = bool((v.config or {}).get("client_secret_enc"))
    return {"id": v.id, "name": v.name, "provider": v.provider, "config": cfg, "is_default": v.is_default,
            "created_at": v.created_at}


class VaultIn(BaseModel):
    name: str
    provider: str = "azure_keyvault"
    vault_url: str | None = None
    auth_mode: str = "managed_identity"  # managed_identity | service_principal | default
    tenant_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = None  # só gravado cifrado, nunca devolvido
    is_default: bool = False


@router.get("/vaults")
def list_vaults(db: Session = Depends(get_db), _: Principal = Depends(current_principal)):
    return [vault_out(v) for v in db.execute(select(Vault).order_by(Vault.name)).scalars()]


def _apply_vault(v: Vault, body: VaultIn) -> None:
    if body.provider not in {"azure_keyvault", "local"}:
        raise HTTPException(400, "provider inválido")
    if body.provider == "azure_keyvault" and not (body.vault_url or "").startswith("https://"):
        raise HTTPException(400, "informe a URL do Key Vault (https://<nome>.vault.azure.net/)")
    cfg = dict(v.config or {})
    cfg.update({"vault_url": body.vault_url, "auth_mode": body.auth_mode, "tenant_id": body.tenant_id,
                "client_id": body.client_id})
    if body.client_secret:
        cfg["client_secret_enc"] = encrypt(body.client_secret)
    v.name, v.provider, v.config, v.is_default = body.name, body.provider, cfg, body.is_default


@router.post("/vaults")
def create_vault(body: VaultIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_vaults"))):
    v = Vault()
    _apply_vault(v, body)
    if body.is_default:
        for o in db.execute(select(Vault)).scalars():
            o.is_default = False
    db.add(v)
    db.flush()
    save_version(db, "vault", v.id, vault_out(v), p.username)
    db.commit()
    audit.record(db, category="config", action="vault_created", username=p.username, ip=p.ip, object_type="vault",
                 object_name=v.name, detail={"provider": v.provider, "auth_mode": body.auth_mode})
    return vault_out(v)


@router.put("/vaults/{vid}")
def update_vault(vid: int, body: VaultIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_vaults"))):
    v = db.get(Vault, vid)
    if v is None:
        raise HTTPException(404)
    if body.is_default:
        for o in db.execute(select(Vault)).scalars():
            o.is_default = False
    _apply_vault(v, body)
    save_version(db, "vault", v.id, vault_out(v), p.username)
    db.commit()
    audit.record(db, category="config", action="vault_updated", username=p.username, ip=p.ip, object_type="vault", object_name=v.name)
    return vault_out(v)


@router.delete("/vaults/{vid}")
def delete_vault(vid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_vaults"))):
    v = db.get(Vault, vid)
    if v is None:
        raise HTTPException(404)
    if db.execute(select(Credential).where(Credential.vault_id == vid)).first():
        raise HTTPException(400, "há credenciais usando este cofre")
    db.delete(v)
    db.commit()
    audit.record(db, category="config", action="vault_deleted", username=p.username, object_type="vault", object_name=v.name)
    return {"ok": True}


@router.post("/vaults/{vid}/test")
def test_vault(vid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_vaults"))):
    v = db.get(Vault, vid)
    if v is None:
        raise HTTPException(404)
    try:
        res = client_for(db, v).test()
    except Exception as e:
        res = {"ok": False, "error": str(e)[:1000]}
    audit.record(db, category="config", action="vault_tested", username=p.username, object_name=v.name,
                 result="success" if res.get("ok") else "error")
    return res


@router.get("/vaults/{vid}/secrets")
def vault_secret_names(vid: int, db: Session = Depends(get_db), _: Principal = Depends(require("manage_credentials"))):
    """Só os NOMES dos segredos (para vincular uma credencial a um segredo já existente)."""
    v = db.get(Vault, vid)
    if v is None:
        raise HTTPException(404)
    try:
        return {"names": client_for(db, v).list_names()}
    except Exception as e:
        raise HTTPException(400, f"não foi possível listar: {e}")


# ----------------------------------------------------------------------------- credenciais
def cred_out(c: Credential) -> dict:
    return {"id": c.id, "name": c.name, "vault_id": c.vault_id, "vault_name": c.vault.name, "secret_name": c.secret_name,
            "kind": c.kind, "description": c.description, "allowed_group_ids": c.allowed_group_ids or [],
            "expires_at": c.expires_at, "created_by": c.created_by, "updated_at": c.updated_at}


@router.get("/credentials/kinds")
def credential_kinds(_: Principal = Depends(current_principal)):
    return CREDENTIAL_FIELDS


@router.get("/credentials")
def list_credentials(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    out = []
    for c in db.execute(select(Credential).order_by(Credential.name)).scalars():
        if p.can("manage_credentials") or not c.allowed_group_ids or set(c.allowed_group_ids) & p.group_ids:
            out.append(cred_out(c))
    return out


class CredentialIn(BaseModel):
    name: str
    vault_id: int
    kind: str
    secret_name: str | None = None  # vazio = gerado a partir do nome
    use_existing_secret: bool = False  # true = só vincula a um segredo que já existe no Key Vault
    value: dict | None = None  # campos do segredo; gravados direto no cofre
    description: str | None = None
    allowed_group_ids: list[int] = []
    expires_at: datetime | None = None


@router.post("/credentials")
def create_credential(body: CredentialIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_credentials"))):
    if body.kind not in CREDENTIAL_FIELDS:
        raise HTTPException(400, "tipo de credencial inválido")
    if db.execute(select(Credential).where(Credential.name == body.name)).scalar():
        raise HTTPException(409, "já existe uma credencial com esse nome")
    v = db.get(Vault, body.vault_id)
    if v is None:
        raise HTTPException(400, "cofre não existe")
    try:
        sname = normalize_secret_name(body.secret_name or f"lake-{body.name}")
    except VaultError as e:
        raise HTTPException(400, str(e))
    c = Credential(name=body.name, vault_id=v.id, secret_name=sname, kind=body.kind, description=body.description,
                   allowed_group_ids=body.allowed_group_ids, expires_at=body.expires_at, created_by=p.username)
    db.add(c)
    db.flush()
    db.refresh(c)
    if not body.use_existing_secret:
        if not body.value:
            raise HTTPException(400, "informe os campos do segredo ou marque 'usar segredo existente'")
        try:
            write_credential(db, c, {k: v for k, v in body.value.items() if v not in (None, "")})
        except Exception as e:
            db.rollback()
            raise HTTPException(400, f"não foi possível gravar no cofre: {e}")
    db.commit()
    audit.record(db, category="config", action="credential_created", username=p.username, ip=p.ip,
                 object_type="credential", object_name=c.name, detail={"vault": v.name, "secret_name": sname, "kind": c.kind})
    return cred_out(c)


class CredentialUpdateIn(BaseModel):
    description: str | None = None
    allowed_group_ids: list[int] = []
    expires_at: datetime | None = None
    value: dict | None = None  # se enviado, rotaciona o segredo no cofre


@router.put("/credentials/{cid}")
def update_credential(cid: int, body: CredentialUpdateIn, db: Session = Depends(get_db),
                      p: Principal = Depends(require("manage_credentials"))):
    c = db.get(Credential, cid)
    if c is None:
        raise HTTPException(404)
    c.description, c.allowed_group_ids, c.expires_at = body.description, body.allowed_group_ids, body.expires_at
    rotated = False
    if body.value:
        try:
            write_credential(db, c, {k: v for k, v in body.value.items() if v not in (None, "")})
            rotated = True
        except Exception as e:
            raise HTTPException(400, f"não foi possível gravar no cofre: {e}")
    db.commit()
    audit.record(db, category="config", action="credential_rotated" if rotated else "credential_updated",
                 username=p.username, ip=p.ip, object_type="credential", object_name=c.name)
    return cred_out(c)


@router.delete("/credentials/{cid}")
def delete_credential(cid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_credentials"))):
    c = db.get(Credential, cid)
    if c is None:
        raise HTTPException(404)
    used = [x.name for x in db.execute(select(Connector).where(Connector.credential_id == cid)).scalars()]
    if used:
        raise HTTPException(400, f"credencial em uso pelos conectores: {', '.join(used)}")
    db.delete(c)
    db.commit()
    audit.record(db, category="config", action="credential_deleted", username=p.username, object_type="credential",
                 object_name=c.name, detail={"note": "o segredo permanece no cofre"})
    return {"ok": True}


# ----------------------------------------------------------------------------- storage
class StorageIn(BaseModel):
    name: str
    kind: str = "adls"
    account: str | None = None
    container: str | None = None
    base_path: str | None = None
    auth_mode: str = "managed_identity"  # managed_identity | workload_identity | service_principal | account_key
    credential_id: int | None = None
    tenant_id: str | None = None
    client_id: str | None = None
    path: str | None = None  # kind=local
    is_default: bool = False
    # identidade_do_servidor: o Spark dos notebooks usa a identidade do cluster (padrão)
    # governado: notebooks recebem SAS temporário só das pastas autorizadas (credential vending)
    access_mode: str = "identidade_do_servidor"


def _apply_storage(s: Storage, body: StorageIn) -> None:
    if body.kind == "adls":
        if not body.account or not body.container:
            raise HTTPException(400, "informe a conta e o contêiner do ADLS")
        if body.auth_mode in {"service_principal", "account_key"} and not body.credential_id:
            raise HTTPException(400, "esse modo de autenticação exige uma credencial do cofre")
        cfg = {"account": body.account, "container": body.container, "base_path": body.base_path,
               "auth_mode": body.auth_mode, "credential_id": body.credential_id, "tenant_id": body.tenant_id,
               "client_id": body.client_id, "access_mode": body.access_mode}
        if body.access_mode not in {"identidade_do_servidor", "governado"}:
            raise HTTPException(400, "modo de acesso: identidade_do_servidor ou governado")
        if body.access_mode == "governado" and body.auth_mode == "account_key":
            raise HTTPException(400, "o modo governado emite SAS de delegação de usuário: use uma identidade (não account key)")
    elif body.kind == "local":
        cfg = {"path": body.path or "/data/lake"}
    else:
        raise HTTPException(400, "tipo de storage inválido")
    s.name, s.kind, s.config, s.is_default = body.name, body.kind, cfg, body.is_default


@router.get("/storages")
def list_storages(db: Session = Depends(get_db), _: Principal = Depends(current_principal)):
    out = []
    for s in db.execute(select(Storage).order_by(Storage.name)).scalars():
        try:
            out.append(describe(s))
        except StorageError as e:
            out.append({"id": s.id, "name": s.name, "kind": s.kind, "config": s.config, "error": str(e)})
    return out


@router.post("/storages")
def create_storage(body: StorageIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_storage"))):
    s = Storage()
    _apply_storage(s, body)
    if body.is_default:
        for o in db.execute(select(Storage)).scalars():
            o.is_default = False
    db.add(s)
    db.flush()
    save_version(db, "storage", s.id, describe(s), p.username)
    db.commit()
    audit.record(db, category="config", action="storage_created", username=p.username, object_type="storage",
                 object_name=s.name, detail=s.config)
    return describe(s)


@router.put("/storages/{sid}")
def update_storage(sid: int, body: StorageIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_storage"))):
    s = db.get(Storage, sid)
    if s is None:
        raise HTTPException(404)
    if body.is_default:
        for o in db.execute(select(Storage)).scalars():
            o.is_default = False
    _apply_storage(s, body)
    save_version(db, "storage", s.id, describe(s), p.username)
    db.commit()
    audit.record(db, category="config", action="storage_updated", username=p.username, object_type="storage",
                 object_name=s.name, detail=s.config)
    return describe(s)


@router.post("/storages/{sid}/test")
def test_storage(sid: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_storage"))):
    """Grava e lê uma pequena tabela de teste no storage pelo Spark."""
    s = db.get(Storage, sid)
    if s is None:
        raise HTTPException(404)
    try:
        spark = get_spark(db, key="storage-test")
        from lakecore.config import get_settings
        fmt = get_settings().table_format
        path = f"{base_path(s)}/_lake_healthcheck/{uuid.uuid4().hex[:8]}"
        spark.createDataFrame([(1, "ok")], "id INT, status STRING").write.format(fmt).mode("overwrite").save(path)
        n = spark.read.format(fmt).load(path).count()
        res = {"ok": n == 1, "path": path}
    except Exception as e:
        res = {"ok": False, "error": str(e).split("\n")[0][:1000]}
    audit.record(db, category="config", action="storage_tested", username=p.username, object_name=s.name,
                 result="success" if res.get("ok") else "error")
    return res
