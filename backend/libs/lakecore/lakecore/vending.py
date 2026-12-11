"""Fornecimento de credenciais temporárias (credential vending), como no Unity Catalog.

No modo de acesso "governado" de um Storage ADLS, o Spark dos notebooks NÃO usa a identidade do servidor:
a cada leitura/escrita autorizada pelo gateway, a plataforma emite um SAS de delegação de usuário
(assinado com a identidade do servidor, sem chave de conta) válido só para a pasta daquela tabela, só
com as operações permitidas (leitura: r+l; escrita: r+l+w+a+c+d) e por poucos minutos.

O Spark recebe os tokens na chave de sessão `fs.azure.lake.sas.tokens` e o provedor
`lake.LakeSasTokenProvider` (compilado na imagem do Spark) entrega o token certo para cada caminho.

Regras:
- tabelas com filtro de linha ou máscara de coluna NUNCA recebem credencial direta (ler os arquivos
  pularia o filtro): o notebook precisa consultar pelo gateway (resultado calculado pela plataforma);
- toda emissão é auditada (quem, qual tabela, quais permissões, validade);
- Storage local (desenvolvimento) não tem credencial a emitir: o Spark lê o disco direto.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, catalog as cat_mod
from .models import MaskPolicy, RowFilter, Storage, Table
from .permissions import Principal, can_on_table
from .storage import storage_for_catalog

READ_PERMS = "rl"
WRITE_PERMS = "rlwacd"
DEFAULT_MINUTES = 15
MAX_MINUTES = 60


class VendingError(PermissionError):
    pass


@dataclass
class Vended:
    account: str
    container: str
    prefix: str          # caminho dentro do contêiner (sem barra inicial)
    token: str
    permissions: str
    expires_at: datetime

    def as_dict(self) -> dict[str, Any]:
        return {"account": self.account, "container": self.container, "prefix": self.prefix, "token": self.token,
                "permissions": self.permissions, "expires_at": self.expires_at.isoformat()}


def governed(st: Storage | None) -> bool:
    return bool(st and st.kind == "adls" and (st.config or {}).get("access_mode") == "governado")


def _split(location: str) -> tuple[str, str, str]:
    rest = location[len("abfss://"):]
    container, _, tail = rest.partition("@")
    host, _, path = tail.partition("/")
    return host.split(".")[0], container, path.strip("/")


def has_fine_grained_policy(db: Session, t: Table) -> bool:
    if db.execute(select(RowFilter.id).where(RowFilter.table_id == t.id, RowFilter.enabled.is_(True))).first():
        return True
    mask_tags = {m.tag.lower() for m in db.execute(select(MaskPolicy).where(MaskPolicy.enabled.is_(True))).scalars()}
    for tags in (t.column_tags or {}).values():
        vals = tags if isinstance(tags, (list, tuple)) else [tags]
        if any(str(x).lower() in mask_tags for x in vals):
            return True
    return False


def _default_signer(db: Session, st: Storage, container: str, prefix: str, permissions: str,
                    start: datetime, expiry: datetime) -> str:
    from azure.storage.filedatalake import FileSystemSasPermissions, generate_directory_sas
    from .files import _adls
    svc = _adls(db, st)
    key = svc.get_user_delegation_key(start, expiry)
    perms = FileSystemSasPermissions(read="r" in permissions, list="l" in permissions, write="w" in permissions,
                                     add="a" in permissions, create="c" in permissions, delete="d" in permissions)
    return generate_directory_sas(svc.account_name, container, prefix, credential=key, permission=perms,
                                  expiry=expiry, start=start, protocol="https")


def vend_table(db: Session, p: Principal, t: Table, *, write: bool = False, minutes: int = DEFAULT_MINUTES,
               signer: Callable[..., str] | None = None, purpose: str = "notebook") -> Vended | None:
    """Emite a credencial da pasta da tabela, ou None se o storage não é governado."""
    st = storage_for_catalog(db, t.schema.catalog)
    if not governed(st):
        return None
    if t.kind != "table" or not t.location or not t.location.startswith("abfss://"):
        raise VendingError(f"{t.full_name} não tem pasta própria no ADLS")
    need = "MODIFY" if write else "SELECT"
    if not can_on_table(db, p, t, need):
        raise VendingError(f"sem {need} em {t.full_name}")
    if has_fine_grained_policy(db, t):
        raise VendingError(f"{t.full_name} tem filtro de linha ou máscara: leia pelo gateway (lake.sql), não pelos arquivos")
    minutes = max(1, min(int(minutes), MAX_MINUTES))
    now = datetime.now(timezone.utc)
    start, expiry = now - timedelta(minutes=2), now + timedelta(minutes=minutes)
    account, container, prefix = _split(t.location)
    perms = WRITE_PERMS if write else READ_PERMS
    token = (signer or _default_signer)(db, st, container, prefix, perms, start, expiry)
    audit.record(db, category="data", action="credential_vended", username=p.username, ip=p.ip, object_type="table",
                 object_name=t.full_name, detail={"permissions": perms, "minutes": minutes, "purpose": purpose,
                                                  "path": f"{container}/{prefix}"})
    return Vended(account, container, prefix, token, perms, expiry)


def vend_names(db: Session, p: Principal, names: list[str], *, write: bool = False, **kw) -> list[dict[str, Any]]:
    out = []
    for name in names:
        parts = name.lower().split(".")
        if len(parts) != 3:
            continue
        t = cat_mod.get_table(db, *parts)
        if t is None or t.kind != "table":
            continue
        v = vend_table(db, p, t, write=write, **kw)
        if v:
            out.append(v.as_dict())
    return out


def spark_conf_value(creds: list[dict[str, Any]]) -> str:
    """Valor de `fs.azure.lake.sas.tokens`: entradas 'conta/contêiner/prefixo::token' separadas por espaço
    (tokens SAS são codificados para URL e não têm espaços)."""
    return " ".join(f"{c['account']}/{c['container']}/{c['prefix']}::{c['token']}" for c in creds)


def spark_session_conf(creds: list[dict[str, Any]]) -> dict[str, str]:
    conf: dict[str, str] = {"fs.azure.lake.sas.tokens": spark_conf_value(creds)}
    for acct in sorted({c["account"] for c in creds}):
        host = f"{acct}.dfs.core.windows.net"
        conf[f"fs.azure.account.auth.type.{host}"] = "SAS"
        conf[f"fs.azure.sas.token.provider.type.{host}"] = "lake.LakeSasTokenProvider"
    conf["fs.abfss.impl.disable.cache"] = "true"   # cada sessão com seus tokens (sem reaproveitar o FileSystem)
    return conf
