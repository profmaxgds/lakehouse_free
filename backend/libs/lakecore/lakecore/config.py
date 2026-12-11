"""Configuração da plataforma lida de variáveis de ambiente.

Tudo que é configurável pela tela fica no PostgreSQL (tabela settings); aqui ficam só
os parâmetros de infraestrutura necessários para o processo subir.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "sim", "on"}


@dataclass(frozen=True)
class Settings:
    # Banco da aplicação (usuários, logins, permissões, configurações, painéis)
    database_url: str = field(default_factory=lambda: os.getenv(
        "LAKE_DATABASE_URL", "postgresql+psycopg://lake:lake@localhost:5432/lake"))

    # Segurança
    jwt_secret: str = field(default_factory=lambda: os.getenv("LAKE_JWT_SECRET", "troque-este-segredo-em-producao-0123456789"))
    # Chave Fernet (base64 32 bytes) usada só para o cofre local de desenvolvimento
    # e para o segredo de bootstrap do Service Principal do Key Vault.
    master_key: str = field(default_factory=lambda: os.getenv("LAKE_MASTER_KEY", ""))
    session_minutes: int = field(default_factory=lambda: int(os.getenv("LAKE_SESSION_MINUTES", "60")))
    admin_username: str = field(default_factory=lambda: os.getenv("LAKE_ADMIN_USER", "admin"))
    admin_password: str = field(default_factory=lambda: os.getenv("LAKE_ADMIN_PASSWORD", "Admin@12345"))

    # Spark
    # spark_mode: "connect" (produção, Spark Connect) ou "local" (testes)
    spark_mode: str = field(default_factory=lambda: os.getenv("LAKE_SPARK_MODE", "connect"))
    spark_remote: str = field(default_factory=lambda: os.getenv("LAKE_SPARK_REMOTE", "sc://spark-connect:15002"))
    table_format: str = field(default_factory=lambda: os.getenv("LAKE_TABLE_FORMAT", "delta"))

    # Ingestão (serviço ingestor)
    # ingest_executor: "pool" (serviço ingestor executa a fila; o Dagster só agenda) ou "dagster" (modo antigo)
    ingest_executor: str = field(default_factory=lambda: os.getenv("LAKE_INGEST_EXECUTOR", "pool"))
    # ingest_launcher: "process" (cada execução num processo filho do ingestor) ou "k8s" (um Job por execução)
    ingest_launcher: str = field(default_factory=lambda: os.getenv("LAKE_INGEST_LAUNCHER", "process"))
    ingest_slots: int = field(default_factory=lambda: int(os.getenv("LAKE_INGEST_SLOTS", "4")))
    ingest_memory_mb: int = field(default_factory=lambda: int(os.getenv("LAKE_INGEST_MEMORY_MB", "6144")))
    ingest_image: str = field(default_factory=lambda: os.getenv("LAKE_INGEST_IMAGE", "lakehouse/ingestor:latest"))
    ingest_namespace: str = field(default_factory=lambda: os.getenv("LAKE_INGEST_NAMESPACE", "lakehouse"))
    max_result_rows: int = field(default_factory=lambda: int(os.getenv("LAKE_MAX_RESULT_ROWS", "5000")))

    # Execução de conectores: se true, a API executa na hora (útil sem Dagster no dev)
    inline_runner: bool = field(default_factory=lambda: _bool("LAKE_INLINE_RUNNER", False))

    # Integrações
    public_url: str = field(default_factory=lambda: os.getenv("LAKE_PUBLIC_URL", "http://localhost:8080"))
    jupyterhub_url: str = field(default_factory=lambda: os.getenv("LAKE_JUPYTERHUB_URL", "http://localhost:8000"))
    # endereço do hub visto de dentro da rede dos contêineres e token de serviço (estado e reinício dos servidores)
    jupyterhub_internal_url: str = field(default_factory=lambda: os.getenv("LAKE_JUPYTERHUB_INTERNAL_URL", ""))
    hub_api_token: str = field(default_factory=lambda: os.getenv("LAKE_HUB_API_TOKEN", ""))
    environment: str = field(default_factory=lambda: os.getenv("LAKE_ENV", "dev"))


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Usado nos testes para reler o ambiente."""
    global _settings
    _settings = None
