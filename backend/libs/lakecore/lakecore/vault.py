"""Acesso a cofres de segredos.

- azure_keyvault: produção. A plataforma guarda só (cofre, nome do segredo); o valor é lido
  na hora da execução pela identidade do pod (Managed Identity / Workload Identity) ou por
  Service Principal, mantido em memória e descartado.
- local: apenas desenvolvimento, cifrado com LAKE_MASTER_KEY no Postgres.

Segredos com vários campos (ex.: client_id + client_secret) são gravados como JSON.
"""
from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Credential, LocalSecret, Vault
from .security import decrypt, encrypt

_NAME_RE = re.compile(r"^[0-9a-zA-Z-]{1,127}$")


class VaultError(RuntimeError):
    pass


def normalize_secret_name(name: str) -> str:
    """Key Vault aceita só letras, números e hífen."""
    n = re.sub(r"[^0-9a-zA-Z-]", "-", name).strip("-")
    if not _NAME_RE.match(n):
        raise VaultError(f"nome de segredo inválido: {name}")
    return n


class _AzureKV:
    def __init__(self, cfg: dict[str, Any]):
        from azure.keyvault.secrets import SecretClient  # import tardio: opcional em testes

        url = cfg.get("vault_url")
        if not url:
            raise VaultError("vault_url não configurada")
        self.client = SecretClient(vault_url=url, credential=self._credential(cfg))

    @staticmethod
    def _credential(cfg: dict[str, Any]):
        from azure.identity import ClientSecretCredential, DefaultAzureCredential, ManagedIdentityCredential

        mode = cfg.get("auth_mode", "managed_identity")
        if mode == "service_principal":
            secret = decrypt(cfg["client_secret_enc"]) if cfg.get("client_secret_enc") else None
            if not (cfg.get("tenant_id") and cfg.get("client_id") and secret):
                raise VaultError("Service Principal exige tenant_id, client_id e client_secret")
            return ClientSecretCredential(cfg["tenant_id"], cfg["client_id"], secret)
        if mode == "managed_identity":
            return ManagedIdentityCredential(client_id=cfg.get("client_id") or None)
        return DefaultAzureCredential()

    def get(self, name: str) -> str:
        return self.client.get_secret(name).value

    def set(self, name: str, value: str) -> None:
        self.client.set_secret(name, value)

    def list_names(self) -> list[str]:
        return sorted(p.name for p in self.client.list_properties_of_secrets() if p.enabled)

    def test(self) -> dict[str, Any]:
        names = self.list_names()
        return {"ok": True, "secrets": len(names)}


class _LocalVault:
    def __init__(self, db: Session, vault: Vault):
        self.db, self.vault = db, vault

    def get(self, name: str) -> str:
        row = self.db.execute(select(LocalSecret).where(LocalSecret.vault_id == self.vault.id,
                                                        LocalSecret.name == name)).scalar()
        if row is None:
            raise VaultError(f"segredo '{name}' não encontrado no cofre local")
        return decrypt(row.ciphertext)

    def set(self, name: str, value: str) -> None:
        row = self.db.execute(select(LocalSecret).where(LocalSecret.vault_id == self.vault.id,
                                                        LocalSecret.name == name)).scalar()
        if row is None:
            self.db.add(LocalSecret(vault_id=self.vault.id, name=name, ciphertext=encrypt(value)))
        else:
            row.ciphertext = encrypt(value)
        self.db.flush()

    def list_names(self) -> list[str]:
        return sorted(self.db.execute(select(LocalSecret.name).where(LocalSecret.vault_id == self.vault.id)).scalars())

    def test(self) -> dict[str, Any]:
        return {"ok": True, "secrets": len(self.list_names()), "warning": "cofre local: use só em desenvolvimento"}


def client_for(db: Session, vault: Vault):
    if vault.provider == "azure_keyvault":
        return _AzureKV(vault.config or {})
    if vault.provider == "local":
        return _LocalVault(db, vault)
    raise VaultError(f"provider desconhecido: {vault.provider}")


def read_credential(db: Session, cred: Credential) -> dict[str, Any]:
    """Lê o valor do segredo e devolve sempre um dict (JSON ou {'value': texto})."""
    raw = client_for(db, cred.vault).get(cred.secret_name)
    try:
        val = json.loads(raw)
        if isinstance(val, dict):
            return val
    except (json.JSONDecodeError, TypeError):
        pass
    return {"value": raw}


def write_credential(db: Session, cred: Credential, value: dict[str, Any] | str) -> None:
    payload = value if isinstance(value, str) else json.dumps(value)
    client_for(db, cred.vault).set(cred.secret_name, payload)


# Campos esperados por tipo de credencial (para a tela montar o formulário)
CREDENTIAL_FIELDS: dict[str, list[str]] = {
    "api_key": ["api_key"],
    "basic": ["username", "password"],
    "bearer": ["token"],
    "oauth2_client": ["client_id", "client_secret"],
    "azure_ad": ["tenant_id", "client_id", "client_secret"],
    "jwt_key": ["key_id", "private_key"],
    "password": ["username", "password"],
    "account_key": ["account_key"],
    "service_principal": ["tenant_id", "client_id", "client_secret"],
    "api_key_pair": ["access_key", "secret_key"],          # Tenable (X-ApiKeys)
    "cortex": ["key_id", "api_key"],                         # Palo Alto Cortex XDR
    "duo": ["integration_key", "secret_key"],               # Cisco Duo Admin API
    "aws": ["access_key_id", "secret_access_key", "session_token"],  # AWS SigV4 (session_token opcional)
    "eventhub": ["connection_string"],                       # Azure Event Hubs (endpoint Kafka)
}
