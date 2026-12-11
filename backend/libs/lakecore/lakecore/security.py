from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
import pyotp
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

JWT_ALG = "HS256"


# ----------------------------------------------------------------------------- senhas
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


# Senhas muito usadas ou previsíveis (comparação sem maiúsculas, números e símbolos no fim)
_COMMON = {"password", "senha", "admin", "administrador", "qwerty", "abc123", "123456", "12345678", "123456789",
           "iloveyou", "welcome", "bemvindo", "mudar", "mudarsenha", "trocar", "trocarsenha", "lakehouse",
           "databricks", "brasil", "empresa", "teste", "changeme", "letmein", "p@ssw0rd", "passw0rd", "exemplo"}


def password_policy_errors(password: str, policy: dict | None = None, username: str | None = None) -> list[str]:
    """Regras da política de senha (Configurações → Segurança). Sem `policy`, usa a configuração atual."""
    if policy is None:
        from .runtime import setting
        policy = setting("security")
    min_len = max(8, int(policy.get("password_min_length") or 12))
    errors = []
    if len(password) < min_len:
        errors.append(f"mínimo de {min_len} caracteres")
    if len(password) > 128:
        errors.append("máximo de 128 caracteres")
    if not any(c.isupper() for c in password):
        errors.append("ao menos uma letra maiúscula")
    if not any(c.islower() for c in password):
        errors.append("ao menos uma letra minúscula")
    if not any(c.isdigit() for c in password):
        errors.append("ao menos um número")
    if policy.get("password_require_symbol", True) and all(c.isalnum() for c in password):
        errors.append("ao menos um símbolo (ex.: ! @ # $ %)")
    low = password.lower()
    if username and len(username) >= 3 and username.lower().split("@")[0] in low:
        errors.append("não pode conter o nome de usuário")
    if low.rstrip("0123456789!@#$%&*._-") in _COMMON or low in _COMMON:
        errors.append("senha muito comum")
    return errors


# ----------------------------------------------------------------------------- tokens
def create_access_token(username: str, profile: str, minutes: int | None = None, extra: dict | None = None) -> str:
    """Sessão (JWT HS256). Campos: jti (identifica a sessão para logout), sv (versão das sessões do
    usuário), auth_time (quando a pessoa digitou a senha; limita a duração máxima da sessão)."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "profile": profile,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes or s.session_minutes)).timestamp()),
        "typ": "access",
        "jti": secrets.token_hex(16),
        "auth_time": int(now.timestamp()),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, s.jwt_secret, algorithm=JWT_ALG)


def decode_token(token: str) -> dict:
    return jwt.decode(token, get_settings().jwt_secret, algorithms=[JWT_ALG])


def new_pat() -> tuple[str, str, str]:
    """Retorna (token_em_claro, hash, prefixo). Só o hash vai para o banco."""
    raw = "lkp_" + secrets.token_urlsafe(32)
    return raw, hash_pat(raw), raw[:10]


def hash_pat(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


# ----------------------------------------------------------------------------- cifra simétrica
def _fernet() -> Fernet:
    key = get_settings().master_key
    if not key:
        # Em dev derivamos do JWT secret; em produção LAKE_MASTER_KEY é obrigatória.
        key = get_settings().jwt_secret
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError):
        derived = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
        return Fernet(derived)


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(cipher: str) -> str:
    try:
        return _fernet().decrypt(cipher.encode()).decode()
    except InvalidToken as e:  # chave mestra trocada
        raise ValueError("não foi possível decifrar: LAKE_MASTER_KEY diferente da usada na gravação") from e


# ----------------------------------------------------------------------------- MFA (TOTP)
def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="Lakehouse")


def verify_totp(secret: str, code: str) -> bool:
    return pyotp.TOTP(secret).verify(code.strip(), valid_window=1)
