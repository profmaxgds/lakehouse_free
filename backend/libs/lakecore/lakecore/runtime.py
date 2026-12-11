"""Configurações feitas pela tela que o servidor precisa ler a cada requisição.

Ficam na tabela settings (PostgreSQL). Para não consultar o banco em toda chamada, cada processo
guarda uma cópia por alguns segundos; uma alteração na tela vale para todos os processos em até
CACHE_SECONDS segundos (o processo que salvou vê na hora).
"""
from __future__ import annotations

import threading
import time
from urllib.parse import urlsplit

from .config import get_settings

CACHE_SECONDS = 15
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()

import os  # noqa: E402

NETWORK_DEFAULTS = {"public_url": "", "jupyterhub_url": "", "allowed_hosts": [], "enforce_hosts": False,
                    "force_https": False, "hsts": False,
                    # o proxy HTTPS local (./iniciar.sh endereco) define LAKE_TRUSTED_PROXIES=1
                    "trusted_proxies": int(os.getenv("LAKE_TRUSTED_PROXIES", "0") or 0)}
SECURITY_DEFAULTS = {"session_minutes": 60, "max_session_hours": 12, "idle_minutes": 30, "max_failed_logins": 5,
                     "lockout_minutes": 15, "login_attempts_per_ip": 30, "require_mfa_local": False,
                     "require_mfa_admins": False, "password_min_length": 12, "password_require_symbol": True,
                     "password_expiry_days": 0, "force_change_on_reset": True}
APPEARANCE_DEFAULTS = {"default_theme": "azul-claro", "platform_name": "Lakehouse"}
_DEFAULTS = {"network": NETWORK_DEFAULTS, "security": SECURITY_DEFAULTS, "appearance": APPEARANCE_DEFAULTS}


def setting(key: str) -> dict:
    """Valor da configuração `key` somado aos padrões (chaves novas valem mesmo em bancos antigos)."""
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    value: dict = {}
    try:
        from .db import session_scope
        from .models import Setting
        with session_scope() as db:
            row = db.get(Setting, key)
            value = dict(row.value or {}) if row else {}
    except Exception:  # banco fora do ar: segue com o último valor conhecido ou os padrões
        if hit:
            return hit[1]
    merged = {**_DEFAULTS.get(key, {}), **{k: v for k, v in value.items() if v is not None}}
    with _lock:
        _cache[key] = (now, merged)
    return merged


def invalidate(key: str | None = None) -> None:
    with _lock:
        if key:
            _cache.pop(key, None)
        else:
            _cache.clear()


def _clean(url: str) -> str:
    return url.strip().rstrip("/")


def public_url() -> str:
    """Endereço pelo qual as pessoas acessam a plataforma (links, SSO, Power BI)."""
    return _clean(setting("network").get("public_url") or "") or _clean(get_settings().public_url)


def jupyterhub_url() -> str:
    return _clean(setting("network").get("jupyterhub_url") or "") or _clean(get_settings().jupyterhub_url)


def is_https() -> bool:
    return public_url().lower().startswith("https://")


def allowed_hosts() -> set[str]:
    """Hosts aceitos quando a restrição está ligada. Os nomes internos sempre valem
    (outros serviços da plataforma chamam a API por eles)."""
    net = setting("network")
    hosts = {"localhost", "127.0.0.1", "::1", "platform", "testserver"}
    for u in (public_url(), get_settings().public_url):
        h = urlsplit(u).hostname
        if h:
            hosts.add(h.lower())
    for h in net.get("allowed_hosts") or []:
        h = str(h).strip().lower()
        if h:
            hosts.add(h.split(":")[0] if not h.startswith("[") else h)
    return hosts


def origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else ""
