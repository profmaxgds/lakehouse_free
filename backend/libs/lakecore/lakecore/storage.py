"""Resolve o caminho base do lake e a configuração Spark para acessar o ADLS Gen2."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Catalog, Credential, Storage
from .vault import read_credential


class StorageError(RuntimeError):
    pass


def default_storage(db: Session) -> Storage:
    st = db.execute(select(Storage).where(Storage.is_default.is_(True))).scalar()
    if st is None:
        st = db.execute(select(Storage).order_by(Storage.id)).scalar()
    if st is None:
        raise StorageError("nenhum storage configurado: cadastre um em Configurações > Storage")
    return st


def storage_for_catalog(db: Session, catalog: Catalog) -> Storage:
    if catalog.storage_id:
        st = db.get(Storage, catalog.storage_id)
        if st:
            return st
    return default_storage(db)


def base_path(st: Storage) -> str:
    c = st.config or {}
    if st.kind == "adls":
        acct, cont = c.get("account"), c.get("container")
        if not acct or not cont:
            raise StorageError("storage ADLS exige account e container")
        base = (c.get("base_path") or "").strip("/")
        root = f"abfss://{cont}@{acct}.dfs.core.windows.net"
        return f"{root}/{base}" if base else root
    if st.kind == "local":
        return (c.get("path") or "/data/lake").rstrip("/")
    raise StorageError(f"tipo de storage desconhecido: {st.kind}")


def table_location(st: Storage, catalog: str, schema: str, table: str) -> str:
    return f"{base_path(st)}/{catalog}/{schema}/{table}"


def spark_conf(db: Session, st: Storage) -> dict[str, str]:
    """Chaves de configuração Hadoop/ABFS que a sessão Spark precisa para ler/gravar no ADLS.

    Segredos são lidos do cofre na hora e passados só à sessão Spark (nunca persistidos).
    """
    if st.kind != "adls":
        return {}
    c = st.config or {}
    acct = c["account"]
    host = f"{acct}.dfs.core.windows.net"
    mode = c.get("auth_mode", "managed_identity")
    if mode == "account_key":
        cred = db.get(Credential, c.get("credential_id")) if c.get("credential_id") else None
        if cred is None:
            raise StorageError("account_key exige uma credencial do cofre")
        val = read_credential(db, cred)
        key = val.get("account_key") or val.get("value")
        return {f"fs.azure.account.key.{host}": key}
    conf = {f"fs.azure.account.auth.type.{host}": "OAuth"}
    if mode == "service_principal":
        cred = db.get(Credential, c.get("credential_id")) if c.get("credential_id") else None
        if cred is None:
            raise StorageError("service_principal exige uma credencial do cofre")
        val = read_credential(db, cred)
        tenant = val.get("tenant_id") or c.get("tenant_id")
        conf.update({
            f"fs.azure.account.oauth.provider.type.{host}": "org.apache.hadoop.fs.azurebfs.oauth2.ClientCredsTokenProvider",
            f"fs.azure.account.oauth2.client.id.{host}": val.get("client_id") or c.get("client_id"),
            f"fs.azure.account.oauth2.client.secret.{host}": val["client_secret"],
            f"fs.azure.account.oauth2.client.endpoint.{host}": f"https://login.microsoftonline.com/{tenant}/oauth2/token",
        })
    else:  # managed identity / workload identity do AKS
        conf[f"fs.azure.account.oauth.provider.type.{host}"] = (
            "org.apache.hadoop.fs.azurebfs.oauth2.MsiTokenProvider" if mode == "managed_identity"
            else "org.apache.hadoop.fs.azurebfs.oauth2.WorkloadIdentityTokenProvider")
        if c.get("client_id"):
            conf[f"fs.azure.account.oauth2.client.id.{host}"] = c["client_id"]
        if c.get("tenant_id"):
            conf[f"fs.azure.account.oauth2.msi.tenant.{host}"] = c["tenant_id"]
    return conf


def describe(st: Storage) -> dict[str, Any]:
    return {"id": st.id, "name": st.name, "kind": st.kind, "config": st.config, "is_default": st.is_default,
            "base_path": base_path(st)}
