"""Modelo do banco da aplicação (PostgreSQL).

Aqui ficam somente dados da aplicação: usuários, logins, grupos, permissões, catálogo,
conectores, cofres (apenas referências), consultas salvas, painéis, alertas e auditoria.
Dados analíticos ficam exclusivamente em tabelas Delta no ADLS.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- identidade
PROFILES = {
    "admin": "Administrador da plataforma",
    "catalog_owner": "Dono de catálogo",
    "data_engineer": "Engenheiro de dados",
    "analyst": "Analista",
    "report_viewer": "Leitor de relatórios",
    "auditor": "Auditor",
}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255))
    full_name: Mapped[str | None] = mapped_column(String(255))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    auth_source: Mapped[str] = mapped_column(String(20), default="local")  # local | oidc
    profile: Mapped[str] = mapped_column(String(30), default="analyst")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    attributes: Mapped[dict] = mapped_column(JSONType, default=dict)  # ex.: {"unidade": "SP"}
    mfa_secret_enc: Mapped[str | None] = mapped_column(Text)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Incrementado para encerrar todas as sessões do usuário (troca de senha, desativação, "sair de todos")
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prefs: Mapped[dict] = mapped_column(JSONType, default=dict)  # tema, menu recolhido

    groups: Mapped[list["Group"]] = relationship(secondary="user_groups", back_populates="members", lazy="selectin")


class Group(Base):
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(String(255))  # objectId do Entra ID
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    members: Mapped[list[User]] = relationship(secondary="user_groups", back_populates="groups", lazy="selectin")


class UserGroup(Base):
    __tablename__ = "user_groups"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)


class ApiToken(Base):
    """Token de acesso pessoal (PAT) para jobs e integrações."""
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RevokedToken(Base):
    """Sessões encerradas antes de expirar (logout) e códigos de uso único do SSO já usados."""
    __tablename__ = "revoked_tokens"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


# ----------------------------------------------------------------------------- cofre e storage
class Vault(Base):
    """Cofre de segredos. Produção: Azure Key Vault. Dev: 'local' (cifrado no Postgres)."""
    __tablename__ = "vaults"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    provider: Mapped[str] = mapped_column(String(30))  # azure_keyvault | local
    # azure_keyvault: vault_url, auth_mode (managed_identity|service_principal|default),
    #                 tenant_id, client_id, client_secret_enc (cifrado com LAKE_MASTER_KEY)
    config: Mapped[dict] = mapped_column(JSONType, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LocalSecret(Base):
    """Somente para o provider 'local' (desenvolvimento). Nunca usado com Key Vault."""
    __tablename__ = "local_secrets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vault_id: Mapped[int] = mapped_column(ForeignKey("vaults.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    ciphertext: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("vault_id", "name"),)


class Credential(Base):
    """Referência a um segredo do cofre. O valor nunca é gravado aqui."""
    __tablename__ = "credentials"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    vault_id: Mapped[int] = mapped_column(ForeignKey("vaults.id"))
    secret_name: Mapped[str] = mapped_column(String(200))
    # api_key | basic | bearer | oauth2_client | jwt_key | azure_ad | password | account_key
    kind: Mapped[str] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)
    allowed_group_ids: Mapped[list] = mapped_column(JSONType, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    vault: Mapped[Vault] = relationship(lazy="joined")


class Storage(Base):
    __tablename__ = "storages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # adls | local
    # adls: account, container, base_path, auth_mode (managed_identity|service_principal|account_key),
    #       credential_id (para account_key ou service_principal), tenant_id, client_id
    # local: path
    config: Mapped[dict] = mapped_column(JSONType, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ----------------------------------------------------------------------------- catálogo
class Catalog(Base):
    __tablename__ = "catalogs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    comment: Mapped[str | None] = mapped_column(Text)
    owner_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"))
    storage_id: Mapped[int | None] = mapped_column(ForeignKey("storages.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    schemas: Mapped[list["Schema"]] = relationship(back_populates="catalog", cascade="all, delete-orphan")


class Schema(Base):
    __tablename__ = "schemas"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    catalog_id: Mapped[int] = mapped_column(ForeignKey("catalogs.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    comment: Mapped[str | None] = mapped_column(Text)
    owner_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    catalog: Mapped[Catalog] = relationship(back_populates="schemas", lazy="joined")
    tables: Mapped[list["Table"]] = relationship(back_populates="schema", cascade="all, delete-orphan")
    __table_args__ = (UniqueConstraint("catalog_id", "name"),)


class Table(Base):
    __tablename__ = "tables"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    schema_id: Mapped[int] = mapped_column(ForeignKey("schemas.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="table")  # table | view
    format: Mapped[str] = mapped_column(String(20), default="delta")
    location: Mapped[str | None] = mapped_column(Text)
    view_sql: Mapped[str | None] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    columns: Mapped[list] = mapped_column(JSONType, default=list)  # [{name, type, comment}]
    column_tags: Mapped[dict] = mapped_column(JSONType, default=dict)  # {coluna: ["pii", ...]}
    tags: Mapped[list] = mapped_column(JSONType, default=list)
    source_connector_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    dropped: Mapped[bool] = mapped_column(Boolean, default=False)
    # pipeline de origem, colunas de clusterização (manutenção), selo (certificada/obsoleta)
    properties: Mapped[dict] = mapped_column(JSONType, default=dict)
    schema: Mapped[Schema] = relationship(back_populates="tables", lazy="joined")
    __table_args__ = (UniqueConstraint("schema_id", "name"),)

    @property
    def full_name(self) -> str:
        return f"{self.schema.catalog.name}.{self.schema.name}.{self.name}"


PRIVILEGES = ["USE_CATALOG", "USE_SCHEMA", "SELECT", "MODIFY", "CREATE_TABLE", "CREATE_SCHEMA", "MANAGE", "ALL_PRIVILEGES",
              "READ_VOLUME", "WRITE_VOLUME", "CREATE_VOLUME", "READ_FILES", "CREATE_EXTERNAL_TABLE"]


class Grant(Base):
    __tablename__ = "grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    securable_type: Mapped[str] = mapped_column(String(20))  # catalog | schema | table
    securable_id: Mapped[int] = mapped_column(Integer)
    privilege: Mapped[str] = mapped_column(String(30))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    granted_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    group: Mapped[Group] = relationship(lazy="joined")
    __table_args__ = (UniqueConstraint("group_id", "securable_type", "securable_id", "privilege"),)


class AccessRequest(Base):
    __tablename__ = "access_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    securable_type: Mapped[str] = mapped_column(String(20))
    securable_id: Mapped[int] = mapped_column(Integer)
    privilege: Mapped[str] = mapped_column(String(30))
    justification: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|denied
    decided_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RowFilter(Base):
    """Filtro de linha. A expressão aceita {user} e {attr:nome} (atributos do usuário)."""
    __tablename__ = "row_filters"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    expression: Mapped[str] = mapped_column(Text)
    exempt_group_ids: Mapped[list] = mapped_column(JSONType, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class MaskPolicy(Base):
    """Máscara aplicada a toda coluna com a tag indicada."""
    __tablename__ = "mask_policies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tag: Mapped[str] = mapped_column(String(60), unique=True)
    mask_expression: Mapped[str] = mapped_column(Text, default="'***'")  # {col} = coluna original
    exempt_group_ids: Mapped[list] = mapped_column(JSONType, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


# ----------------------------------------------------------------------------- conectores
class Connector(Base):
    __tablename__ = "connectors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # http | jdbc
    template: Mapped[str | None] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSONType, default=dict)
    credential_id: Mapped[int | None] = mapped_column(ForeignKey("credentials.id", ondelete="SET NULL"))
    target_catalog: Mapped[str] = mapped_column(String(120))
    target_schema: Mapped[str] = mapped_column(String(120))
    table_prefix: Mapped[str | None] = mapped_column(String(120))
    write_mode: Mapped[str] = mapped_column(String(20), default="append")  # append|overwrite|merge
    schedule_cron: Mapped[str | None] = mapped_column(String(60))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credential: Mapped[Credential | None] = relationship(lazy="joined")


class ConnectorVersion(Base):
    __tablename__ = "connector_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    connector_id: Mapped[int] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSONType)
    changed_by: Mapped[str | None] = mapped_column(String(120))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConnectorState(Base):
    """Marca d'água incremental por conector e endpoint."""
    __tablename__ = "connector_state"
    connector_id: Mapped[int] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"), primary_key=True)
    stream: Mapped[str] = mapped_column(String(200), primary_key=True)
    watermark: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ConnectorRun(Base):
    __tablename__ = "connector_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    connector_id: Mapped[int] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"), index=True)
    # queued|running|paused|success|failed|cancelled  (fila → extrator → carga)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual|schedule|retry|reprocess
    requested_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    log: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict] = mapped_column(JSONType, default=dict)
    # controle do extrator
    control: Mapped[str | None] = mapped_column(String(20))  # pedido da tela: pause | cancel
    attempt: Mapped[int] = mapped_column(Integer, default=0)  # tentativas (retomadas automáticas e manuais)
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # nova tentativa só depois disto
    worker: Mapped[str | None] = mapped_column(String(160))  # extrator que está com a execução
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    progress: Mapped[dict] = mapped_column(JSONType, default=dict)  # páginas, bytes, linhas, velocidade, previsão


class IngestStream(Base):
    """Checkpoint de cada endpoint numa execução: de onde continuar e o que já foi extraído e carregado."""
    __tablename__ = "ingest_streams"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("connector_runs.id", ondelete="CASCADE"), index=True)
    connector_id: Mapped[int] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"), index=True)
    stream: Mapped[str] = mapped_column(String(200))
    table_name: Mapped[str | None] = mapped_column(String(400))
    location: Mapped[str | None] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(20), default="append")
    # extracting | extracted | loading | loaded | failed | rolled_back
    status: Mapped[str] = mapped_column(String(20), default="extracting")
    resume: Mapped[dict] = mapped_column(JSONType, default=dict)  # estado da paginação depois da última página salva
    extract_done: Mapped[bool] = mapped_column(Boolean, default=False)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    records: Mapped[int] = mapped_column(BigInteger, default=0)
    raw_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    stored_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    loaded_records: Mapped[int] = mapped_column(BigInteger, default=0)
    watermark: Mapped[str | None] = mapped_column(Text)  # maior valor do campo incremental visto até aqui
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("run_id", "stream"),)


class IngestPage(Base):
    """Manifesto da zona de pouso: cada página da API salva no storage e se já entrou na tabela."""
    __tablename__ = "ingest_pages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("connector_runs.id", ondelete="CASCADE"), index=True)
    connector_id: Mapped[int] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"), index=True)
    stream: Mapped[str] = mapped_column(String(200))
    seq: Mapped[int] = mapped_column(Integer)
    path: Mapped[str | None] = mapped_column(Text)  # vazio quando a página não trouxe registros
    records: Mapped[int] = mapped_column(Integer, default=0)
    raw_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    stored_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(20), default="landed")  # landed | loading | loaded | expired
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("run_id", "stream", "seq"),)


# ----------------------------------------------------------------------------- SQL e notebooks
class SavedQuery(Base):
    __tablename__ = "saved_queries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    folder: Mapped[str | None] = mapped_column(String(200))
    sql: Mapped[str] = mapped_column(Text)
    shared_group_ids: Mapped[list] = mapped_column(JSONType, default=list)
    schedule_cron: Mapped[str | None] = mapped_column(String(60))
    target_table: Mapped[str | None] = mapped_column(String(400))  # resultado agendado gravado em gold
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class QueryHistory(Base):
    __tablename__ = "query_history"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sql: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="sql_editor")  # sql_editor|notebook|dashboard
    status: Mapped[str] = mapped_column(String(20))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    tables: Mapped[list] = mapped_column(JSONType, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class NotebookJob(Base):
    __tablename__ = "notebook_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    owner: Mapped[str] = mapped_column(String(120))
    path: Mapped[str] = mapped_column(Text)
    parameters: Mapped[dict] = mapped_column(JSONType, default=dict)
    schedule_cron: Mapped[str | None] = mapped_column(String(60))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(20))


# ----------------------------------------------------------------------------- painéis e alertas
class Metric(Base):
    """Camada semântica: cada indicador definido uma única vez."""
    __tablename__ = "metrics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    label: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    sql: Mapped[str] = mapped_column(Text)  # SELECT que retorna value (+ dimensões)
    format: Mapped[str] = mapped_column(String(20), default="number")  # number|percent|currency|duration
    owner: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Dashboard(Base):
    __tablename__ = "dashboards"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    shared_group_ids: Mapped[list] = mapped_column(JSONType, default=list)
    # widgets: [{id, type: kpi|line|bar|pie|table|heatmap|gauge|text, title, sql|metric, x,y,w,h, options}]
    widgets: Mapped[list] = mapped_column(JSONType, default=list)
    filters: Mapped[list] = mapped_column(JSONType, default=list)  # [{name, label, default}]
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    sql: Mapped[str] = mapped_column(Text)  # deve retornar uma coluna 'value'
    operator: Mapped[str] = mapped_column(String(4))  # > >= < <= == !=
    threshold: Mapped[float] = mapped_column()
    channel: Mapped[str] = mapped_column(String(20), default="teams")  # teams|email
    target: Mapped[str | None] = mapped_column(Text)
    schedule_cron: Mapped[str] = mapped_column(String(60), default="*/15 * * * *")
    owner: Mapped[str | None] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_state: Mapped[str | None] = mapped_column(String(20))
    last_value: Mapped[float | None] = mapped_column()
    last_checked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BiDataset(Base):
    """Conjunto de dados publicado para ferramentas de BI (Power BI, Excel) via feed OData/CSV."""
    __tablename__ = "bi_datasets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)  # nome da tabela no Power BI
    label: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    sql: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    shared_group_ids: Mapped[list] = mapped_column(JSONType, default=list)
    max_rows: Mapped[int] = mapped_column(Integer, default=2_000_000)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ----------------------------------------------------------------------------- configuração e auditoria
class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ConfigVersion(Base):
    """Histórico de toda mudança de configuração feita pela tela (com botão reverter)."""
    __tablename__ = "config_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    object_type: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[str] = mapped_column(String(120))
    snapshot: Mapped[dict] = mapped_column(JSONType)
    changed_by: Mapped[str | None] = mapped_column(String(120))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    """Trilha de auditoria só-append com encadeamento por hash.

    É exportada de hora em hora para a tabela Delta system.audit.events pelo Dagster.
    """
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    username: Mapped[str | None] = mapped_column(String(120), index=True)
    groups: Mapped[list] = mapped_column(JSONType, default=list)
    ip: Mapped[str | None] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(30), index=True)  # access|governance|data|structure|connector|export|config
    action: Mapped[str] = mapped_column(String(60), index=True)
    object_type: Mapped[str | None] = mapped_column(String(40))
    object_name: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str] = mapped_column(String(20), default="success")
    detail: Mapped[dict] = mapped_column(JSONType, default=dict)
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    exported: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


# ----------------------------------------------------------------------------- pipelines declarativos
class Pipeline(Base):
    """Pipeline declarativo (estilo Delta Live Tables): SQL com MATERIALIZED VIEW / STREAMING TABLE e expectativas."""
    __tablename__ = "pipelines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    catalog: Mapped[str] = mapped_column(String(120))          # catálogo padrão dos nomes sem catálogo
    target_schema: Mapped[str] = mapped_column(String(120))    # schema padrão dos nomes sem schema
    definition: Mapped[str] = mapped_column(Text, default="")
    schedule_cron: Mapped[str | None] = mapped_column(String(120))
    trigger_connector_ids: Mapped[list] = mapped_column(JSONType, default=list)  # roda quando estes conectores terminam
    quarantine: Mapped[bool] = mapped_column(Boolean, default=False)  # linhas descartadas vão para <tabela>_quarentena
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    state: Mapped[dict] = mapped_column(JSONType, default=dict)  # marcas d'água das tabelas de streaming
    version: Mapped[int] = mapped_column(Integer, default=1)
    last_scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pipeline_id: Mapped[int] = mapped_column(ForeignKey("pipelines.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|success|partial|failed
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual|schedule|connector|api
    requested_by: Mapped[str | None] = mapped_column(String(120))
    full_refresh: Mapped[bool] = mapped_column(Boolean, default=False)
    only: Mapped[str | None] = mapped_column(Text)  # "a partir de" um dataset (ele e os que dependem dele)
    stats: Mapped[dict] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    log: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LineageEdge(Base):
    """Linhagem: a coluna (ou tabela) de destino veio da coluna (ou tabela) de origem, por meio de `via`."""
    __tablename__ = "lineage_edges"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_table: Mapped[str] = mapped_column(String(400), index=True)
    target_column: Mapped[str | None] = mapped_column(String(200))
    source_table: Mapped[str] = mapped_column(String(400), index=True)
    source_column: Mapped[str | None] = mapped_column(String(200))
    via: Mapped[str] = mapped_column(String(200))  # sql | pipeline:<nome> | connector:<nome> | view
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ----------------------------------------------------------------------------- volumes, locais externos, arquivos
class Volume(Base):
    """Pasta de arquivos governada pelo catálogo: /Volumes/<catálogo>/<schema>/<volume>/…"""
    __tablename__ = "volumes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    schema_id: Mapped[int] = mapped_column(ForeignKey("schemas.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    schema: Mapped[Schema] = relationship(lazy="joined")
    __table_args__ = (UniqueConstraint("schema_id", "name"),)

    @property
    def full_name(self) -> str:
        return f"{self.schema.catalog.name}.{self.schema.name}.{self.name}"


class ExternalLocation(Base):
    """Prefixo do storage liberado para leitura de arquivos e tabelas externas (ex.: a pasta onde outra equipe
    deposita exportações). Quem lê precisa de READ_FILES no local."""
    __tablename__ = "external_locations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    url: Mapped[str] = mapped_column(Text)  # abfss://contêiner@conta.dfs.core.windows.net/pasta ou /caminho/local
    storage_id: Mapped[int | None] = mapped_column(ForeignKey("storages.id", ondelete="SET NULL"))
    comment: Mapped[str | None] = mapped_column(Text)
    owner_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IngestedFile(Base):
    """Manifesto da ingestão de arquivos: cada arquivo entra uma única vez (exatamente uma vez, com recuperação)."""
    __tablename__ = "ingested_files"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    connector_id: Mapped[int] = mapped_column(ForeignKey("connectors.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="processing")  # processing | done | failed | skipped
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    run_id: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("connector_id", "path"),)
