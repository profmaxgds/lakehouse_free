"""Cria as tabelas do banco da aplicação e os dados iniciais (idempotente)."""
from __future__ import annotations

import logging

from sqlalchemy import select, text

from . import models  # noqa: F401  (registra os modelos)
from .config import get_settings
from .db import Base, get_engine, session_scope
from .models import Group, MaskPolicy, Setting, Storage, User, Vault
from .security import hash_password

log = logging.getLogger("lakecore.bootstrap")

DEFAULT_SETTINGS = {
    "security": {"session_minutes": 60, "max_session_hours": 12, "idle_minutes": 30,
                 "max_failed_logins": 5, "lockout_minutes": 15, "login_attempts_per_ip": 30,
                 "require_mfa_local": False, "require_mfa_admins": False,
                 "password_min_length": 12, "password_require_symbol": True, "password_expiry_days": 0,
                 "force_change_on_reset": True},
    # "network" e "appearance" não são gravados aqui: até alguém salvar pela tela valem os padrões de
    # lakecore.runtime (que leem o .env, ex.: LAKE_PUBLIC_URL e LAKE_TRUSTED_PROXIES)
    "oidc": {"enabled": False, "issuer": "https://login.microsoftonline.com/<tenant-id>/v2.0", "client_id": "",
             "client_secret_credential_id": None, "scopes": "openid profile email", "groups_claim": "groups",
             "default_profile": "analyst", "group_mapping": {}},
    "notifications": {"smtp_host": "", "smtp_port": 587, "smtp_user": "", "smtp_password_credential_id": None,
                      "smtp_from": "", "teams_webhook_credential_id": None},
    "cluster": {"workers": 2, "worker_memory": "4g", "worker_cores": 2, "max_rows_per_query": 5000,
                "idle_shutdown_minutes": 30},
    "retention": {"audit_days": 365, "bronze_days": 0, "query_history_days": 180},
}


_INIT_LOCK = 7_310_000


def init_db() -> None:
    """Idempotente e seguro com vários processos subindo juntos (workers do uvicorn, Dagster):
    um lock do PostgreSQL faz cada processo esperar a sua vez para criar tabelas e dados iniciais."""
    engine = get_engine()
    if engine.dialect.name != "postgresql":
        _init_db()
        return
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _INIT_LOCK})
        conn.commit()
        try:
            _init_db()
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _INIT_LOCK})
            conn.commit()


# Colunas acrescentadas depois da primeira versão (create_all não altera tabelas que já existem)
_MIGRATIONS = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS prefs JSONB NOT NULL DEFAULT '{}'::jsonb",
    "ALTER TABLE tables ADD COLUMN IF NOT EXISTS properties JSONB NOT NULL DEFAULT '{}'::jsonb",
    # zona de pouso: controle do extrator retomável
    "ALTER TABLE connector_runs ADD COLUMN IF NOT EXISTS control VARCHAR(20)",
    "ALTER TABLE connector_runs ADD COLUMN IF NOT EXISTS attempt INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE connector_runs ADD COLUMN IF NOT EXISTS not_before TIMESTAMPTZ",
    "ALTER TABLE connector_runs ADD COLUMN IF NOT EXISTS worker VARCHAR(160)",
    "ALTER TABLE connector_runs ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ",
    "ALTER TABLE connector_runs ADD COLUMN IF NOT EXISTS progress JSONB NOT NULL DEFAULT '{}'::jsonb",
    "CREATE INDEX IF NOT EXISTS ix_connector_runs_status ON connector_runs (status)",
]


def _migrate() -> None:
    engine = get_engine()
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        for stmt in _MIGRATIONS:
            conn.execute(text(stmt))
        conn.execute(text("DELETE FROM revoked_tokens WHERE expires_at < now()"))


def _init_db() -> None:
    Base.metadata.create_all(get_engine())
    _migrate()
    s = get_settings()
    with session_scope() as db:
        admins = db.execute(select(Group).where(Group.name == "admins")).scalar()
        if admins is None:
            admins = Group(name="admins", description="Administradores da plataforma")
            db.add(admins)
            for name, desc in [("auditores", "Leitura da auditoria"), ("engenharia_dados", "Engenheiros de dados"),
                               ("analistas", "Analistas")]:
                db.add(Group(name=name, description=desc))
            db.flush()
        if db.execute(select(User).where(User.username == s.admin_username)).scalar() is None:
            u = User(username=s.admin_username, full_name="Administrador", profile="admin",
                     password_hash=hash_password(s.admin_password))
            u.groups.append(admins)
            db.add(u)
            log.warning("usuário administrador '%s' criado; troque a senha no primeiro acesso", s.admin_username)
        if db.execute(select(MaskPolicy)).first() is None:
            db.add(MaskPolicy(tag="pii", mask_expression="'***'"))
            db.add(MaskPolicy(tag="confidencial", mask_expression="sha2(cast({col} as string), 256)"))
        for k, v in DEFAULT_SETTINGS.items():
            if db.get(Setting, k) is None:
                db.add(Setting(key=k, value=v))
        if s.environment == "dev":
            if db.execute(select(Storage)).first() is None:
                db.add(Storage(name="lake-local", kind="local", config={"path": "/data/lake"}, is_default=True))
            if db.execute(select(Vault)).first() is None:
                db.add(Vault(name="cofre-dev", provider="local", config={}, is_default=True))
