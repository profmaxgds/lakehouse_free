from __future__ import annotations

import os

from datetime import datetime, timezone
from typing import Iterator

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore.db import SessionLocal
from lakecore.models import ApiToken, ConfigVersion, RevokedToken, User
from lakecore.runtime import setting
from lakecore.permissions import Principal
from lakecore.security import decode_token, hash_pat


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


BEHIND_GATEWAY = os.getenv("LAKE_BEHIND_GATEWAY", "false").lower() in ("1", "true", "yes")


def client_ip(request: Request) -> str | None:
    """IP de quem chamou. O cabeçalho X-Forwarded-For só é considerado quando há proxies reversos
    confiáveis configurados (Configurações → Endereço de acesso), e lido da direita para a esquerda:
    os valores mais à esquerda podem ser forjados por quem faz a requisição."""
    direct = request.client.host if request.client else None
    if BEHIND_GATEWAY:
        # a API só é alcançada pelo gateway (serviço frontend), que informa em X-Real-IP quem o chamou e
        # repassa o X-Forwarded-For de proxies anteriores sem alterar: os "proxies confiáveis" continuam
        # contando só os proxies na frente da plataforma (Caddy, Ingress, balanceador)
        direct = request.headers.get("x-real-ip") or direct
    hops = int(setting("network").get("trusted_proxies") or 0)
    fwd = request.headers.get("x-forwarded-for")
    if hops > 0 and fwd:
        chain = [x.strip() for x in fwd.split(",") if x.strip()]
        if chain:
            return chain[-hops] if len(chain) >= hops else chain[0]
    return direct


# Sessões com escopo restrito só podem chamar estes caminhos
_RESTRICTED_PATHS = {
    "mfa_setup": {"/api/auth/me", "/api/auth/mfa/setup", "/api/auth/mfa/enable", "/api/auth/logout",
                  "/api/auth/prefs", "/api/public/appearance"},
    "password_change": {"/api/auth/me", "/api/auth/change-password", "/api/auth/logout", "/api/auth/prefs",
                        "/api/public/appearance"},
}


def _user_from_token(db: Session, token: str) -> User:
    if token.startswith("lkp_"):
        pat = db.execute(select(ApiToken).where(ApiToken.token_hash == hash_pat(token))).scalar()
        now = datetime.now(timezone.utc)
        if pat is None or (pat.expires_at and pat.expires_at < now):
            raise HTTPException(401, "token inválido ou expirado")
        pat.last_used = now
        db.commit()
        user = db.get(User, pat.user_id)
    else:
        try:
            claims = decode_token(token)
        except jwt.ExpiredSignatureError:
            raise HTTPException(401, "sessão expirada")
        except jwt.PyJWTError:
            raise HTTPException(401, "token inválido")
        if claims.get("typ") != "access":
            raise HTTPException(401, "token inválido")
        user = db.execute(select(User).where(User.username == claims["sub"])).scalar()
        if user is not None:
            # tokens dos kernels de notebook (emitidos pelo JupyterHub, 12 h) não carregam a versão da sessão
            if claims.get("src") != "notebook" and int(claims.get("sv", 0)) != int(user.session_version or 0):
                raise HTTPException(401, "sessão encerrada; entre de novo")
            if claims.get("jti") and db.get(RevokedToken, claims["jti"]) is not None:
                raise HTTPException(401, "sessão encerrada; entre de novo")
            user._claims = claims  # type: ignore[attr-defined]
    if user is None or not user.is_active:
        raise HTTPException(401, "usuário inativo")
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    # O token vai só no cabeçalho Authorization (nunca na URL, que fica em logs e histórico)
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    if not token:
        raise HTTPException(401, "não autenticado")
    user = _user_from_token(db, token)
    scope = (getattr(user, "_claims", None) or {}).get("scp")
    if scope and request.url.path not in _RESTRICTED_PATHS.get(scope, set()):
        msg = {"mfa_setup": "cadastre o MFA para continuar", "password_change": "troque a senha para continuar"}
        raise HTTPException(403, msg.get(scope, "sessão restrita"))
    return user


def current_principal(request: Request, user: User = Depends(current_user)) -> Principal:
    return Principal.from_user(user, ip=client_ip(request))


def require(cap: str):
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.can(cap):
            raise HTTPException(403, f"seu perfil não permite esta ação ({cap})")
        return p
    return dep


def save_version(db: Session, object_type: str, object_id, snapshot: dict, user: str) -> None:
    db.add(ConfigVersion(object_type=object_type, object_id=str(object_id), snapshot=snapshot, changed_by=user))
