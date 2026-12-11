from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit, runtime
from lakecore.config import get_settings
from lakecore.models import ApiToken, Credential, Group, RevokedToken, Setting, User
from lakecore.permissions import PROFILE_CAPS
from lakecore.security import (create_access_token, decode_token, decrypt, encrypt, hash_password, new_pat,
                               new_totp_secret, password_policy_errors, totp_uri, verify_password, verify_totp)
from lakecore.vault import read_credential

from ..deps import client_ip, current_user, get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Hash válido usado quando o usuário não existe: o tempo de resposta fica igual e não revela quem existe
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
PAT_MAX_DAYS = 365


class LoginIn(BaseModel):
    username: str
    password: str
    totp: str | None = None


def _security(_db: Session | None = None) -> dict:
    return runtime.setting("security")


# ----------------------------------------------------------------------------- limite por IP
class _IpLimiter:
    """Conta falhas de login por IP numa janela de 10 minutos (por processo). Complementa o bloqueio
    por usuário: impede que alguém teste muitas contas diferentes a partir do mesmo endereço."""

    WINDOW = 600

    def __init__(self) -> None:
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def blocked(self, ip: str | None, limit: int) -> bool:
        if not ip or limit <= 0:
            return False
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(ip)
            while q and now - q[0] > self.WINDOW:
                q.popleft()
            return bool(q) and len(q) >= limit

    def fail(self, ip: str | None) -> None:
        if not ip:
            return
        with self._lock:
            self._hits.setdefault(ip, deque(maxlen=1000)).append(time.monotonic())
            if len(self._hits) > 50_000:  # não deixa crescer sem limite
                self._hits.clear()

    def clear(self, ip: str | None) -> None:
        with self._lock:
            self._hits.pop(ip or "", None)


_limiter = _IpLimiter()


# ----------------------------------------------------------------------------- sessão
def _session_payload(u: User, *, scope: str | None = None, auth_time: int | None = None) -> dict:
    sec = _security()
    minutes = int(sec.get("session_minutes") or get_settings().session_minutes)
    extra: dict = {"sv": int(u.session_version or 0)}
    if auth_time:
        extra["auth_time"] = auth_time
    if scope:
        extra["scp"] = scope
        minutes = min(minutes, 15)
    out = {"access_token": create_access_token(u.username, u.profile, minutes, extra), "expires_in": minutes * 60,
           "user": me_payload(u), "idle_minutes": int(sec.get("idle_minutes") or 0)}
    if scope == "mfa_setup":
        out["mfa_setup_required"] = True
    if scope == "password_change":
        out["password_change_required"] = True
    return out


def me_payload(u: User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email, "profile": u.profile,
            "groups": [g.name for g in u.groups], "capabilities": sorted(PROFILE_CAPS.get(u.profile, set())),
            "mfa_enabled": u.mfa_enabled, "auth_source": u.auth_source, "prefs": u.prefs or {}}


def _mfa_required(u: User, sec: dict) -> bool:
    if u.auth_source != "local" or u.mfa_enabled:
        return False
    return bool(sec.get("require_mfa_local") or (sec.get("require_mfa_admins") and u.profile == "admin"))


def _password_expired(u: User, sec: dict) -> bool:
    if u.auth_source != "local":
        return False
    if (u.prefs or {}).get("must_change_password"):
        return True  # senha definida por um administrador: a pessoa troca no primeiro acesso
    days = int(sec.get("password_expiry_days") or 0)
    if days <= 0:
        return False
    changed = u.password_changed_at or u.created_at
    return changed is not None and changed < datetime.now(timezone.utc) - timedelta(days=days)


def _revoke(db: Session, claims: dict) -> None:
    jti = claims.get("jti")
    if jti and db.get(RevokedToken, jti) is None:
        db.add(RevokedToken(jti=jti, expires_at=datetime.fromtimestamp(int(claims["exp"]), timezone.utc)))
        db.commit()


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    sec = _security()
    ip = client_ip(request)
    if _limiter.blocked(ip, int(sec.get("login_attempts_per_ip") or 0)):
        audit.record(db, category="access", action="login_rate_limited", username=body.username, ip=ip, result="denied")
        raise HTTPException(429, "muitas tentativas a partir deste endereço; aguarde alguns minutos",
                            headers={"Retry-After": str(_IpLimiter.WINDOW)})
    u = db.execute(select(User).where(User.username == body.username.strip().lower())).scalar()
    now = datetime.now(timezone.utc)
    if u is not None and u.locked_until and u.locked_until > now:
        audit.record(db, category="access", action="login_locked", username=body.username, ip=ip, result="denied")
        raise HTTPException(423, "usuário bloqueado temporariamente por tentativas inválidas")
    ok = verify_password(body.password, u.password_hash if u is not None and u.password_hash else _DUMMY_HASH)
    if u is None or not u.is_active or u.auth_source != "local" or not ok:
        _limiter.fail(ip)
        if u is not None:
            u.failed_logins += 1
            if u.failed_logins >= int(sec.get("max_failed_logins", 5)):
                u.locked_until = now + timedelta(minutes=int(sec.get("lockout_minutes", 15)))
                u.failed_logins = 0
            db.commit()
        audit.record(db, category="access", action="login_failed", username=body.username, ip=ip, result="denied")
        raise HTTPException(401, "usuário ou senha inválidos")
    if u.mfa_enabled:
        if not body.totp:
            return {"mfa_required": True}
        if not verify_totp(decrypt(u.mfa_secret_enc), body.totp):
            _limiter.fail(ip)
            audit.record(db, category="access", action="mfa_failed", username=u.username, ip=ip, result="denied")
            raise HTTPException(401, "código MFA inválido")
    u.failed_logins, u.locked_until, u.last_login = 0, None, now
    db.commit()
    _limiter.clear(ip)
    audit.record(db, category="access", action="login", username=u.username, groups=[g.name for g in u.groups], ip=ip)
    if _mfa_required(u, sec):
        return _session_payload(u, scope="mfa_setup")
    if _password_expired(u, sec):
        return _session_payload(u, scope="password_change")
    return _session_payload(u)


@router.post("/refresh")
def refresh(u: User = Depends(current_user), db: Session = Depends(get_db)):
    claims = getattr(u, "_claims", None) or {}
    if claims.get("scp"):
        raise HTTPException(403, "sessão restrita não pode ser renovada")
    max_h = int(_security().get("max_session_hours") or 0)
    auth_time = int(claims.get("auth_time") or claims.get("iat") or time.time())
    if max_h > 0 and time.time() - auth_time > max_h * 3600:
        raise HTTPException(401, f"a sessão passou de {max_h} horas; entre de novo")
    _revoke(db, claims)  # o token antigo deixa de valer assim que o novo é emitido
    return _session_payload(u, auth_time=auth_time)


@router.get("/me")
def me(u: User = Depends(current_user)):
    return me_payload(u)


@router.post("/logout")
def logout(request: Request, u: User = Depends(current_user), db: Session = Depends(get_db)):
    _revoke(db, getattr(u, "_claims", None) or {})
    audit.record(db, category="access", action="logout", username=u.username, ip=client_ip(request))
    return {"ok": True}


@router.post("/logout-all")
def logout_all(request: Request, u: User = Depends(current_user), db: Session = Depends(get_db)):
    """Encerra todas as sessões abertas do usuário, em qualquer navegador."""
    u.session_version = int(u.session_version or 0) + 1
    db.commit()
    audit.record(db, category="access", action="logout_all", username=u.username, ip=client_ip(request))
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str
    new: str


@router.post("/change-password")
def change_password(body: PasswordIn, request: Request, u: User = Depends(current_user), db: Session = Depends(get_db)):
    if u.auth_source != "local":
        raise HTTPException(400, "a senha desta conta é gerenciada pelo login Microsoft")
    if not verify_password(body.current, u.password_hash):
        raise HTTPException(400, "senha atual incorreta")
    if body.new == body.current:
        raise HTTPException(400, "a nova senha deve ser diferente da atual")
    errs = password_policy_errors(body.new, username=u.username)
    if errs:
        raise HTTPException(400, "senha fraca: " + ", ".join(errs))
    u.password_hash = hash_password(body.new)
    u.password_changed_at = datetime.now(timezone.utc)
    u.prefs = {k: v for k, v in (u.prefs or {}).items() if k != "must_change_password"}
    u.session_version = int(u.session_version or 0) + 1  # outras sessões abertas caem
    db.commit()
    audit.record(db, category="access", action="password_changed", username=u.username, ip=client_ip(request))
    sec = _security()
    return _session_payload(u, scope="mfa_setup" if _mfa_required(u, sec) else None)


@router.get("/password-policy")
def password_policy():
    sec = _security()
    return {"min_length": max(8, int(sec.get("password_min_length") or 12)),
            "require_symbol": bool(sec.get("password_require_symbol", True))}


# ----------------------------------------------------------------------------- preferências
class PrefsIn(BaseModel):
    theme: str | None = None
    sidebar_collapsed: bool | None = None


@router.get("/prefs")
def get_prefs(u: User = Depends(current_user)):
    return u.prefs or {}


@router.put("/prefs")
def put_prefs(body: PrefsIn, u: User = Depends(current_user), db: Session = Depends(get_db)):
    prefs = dict(u.prefs or {})
    for k, v in body.model_dump(exclude_none=True).items():
        prefs[k] = v
    if "theme" in prefs and (not isinstance(prefs["theme"], str) or len(prefs["theme"]) > 40):
        raise HTTPException(400, "tema inválido")
    u.prefs = prefs
    db.commit()
    return prefs


# ----------------------------------------------------------------------------- MFA
@router.post("/mfa/setup")
def mfa_setup(u: User = Depends(current_user), db: Session = Depends(get_db)):
    if u.mfa_enabled:
        # trocar o MFA exige que um administrador o redefina: impede que uma sessão roubada troque o segundo fator
        raise HTTPException(400, "o MFA já está ativo; para trocar de aparelho peça ao administrador para redefini-lo")
    secret = new_totp_secret()
    u.mfa_secret_enc = encrypt(secret)
    db.commit()
    return {"secret": secret, "otpauth_uri": totp_uri(secret, u.username)}


class CodeIn(BaseModel):
    code: str


@router.post("/mfa/enable")
def mfa_enable(body: CodeIn, request: Request, u: User = Depends(current_user), db: Session = Depends(get_db)):
    if u.mfa_enabled:
        raise HTTPException(400, "o MFA já está ativo")
    if not u.mfa_secret_enc or not verify_totp(decrypt(u.mfa_secret_enc), body.code):
        raise HTTPException(400, "código inválido")
    u.mfa_enabled = True
    db.commit()
    audit.record(db, category="access", action="mfa_enabled", username=u.username, ip=client_ip(request))
    claims = getattr(u, "_claims", None) or {}
    if claims.get("scp") == "mfa_setup":
        _revoke(db, claims)
        sec = _security()
        return {"ok": True, **_session_payload(u, scope="password_change" if _password_expired(u, sec) else None)}
    return {"ok": True}


# ----------------------------------------------------------------------------- tokens pessoais
class PatIn(BaseModel):
    name: str
    days: int | None = 90


@router.get("/tokens")
def list_tokens(u: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(ApiToken).where(ApiToken.user_id == u.id).order_by(ApiToken.id.desc())).scalars()
    return [{"id": t.id, "name": t.name, "prefix": t.prefix, "expires_at": t.expires_at, "last_used": t.last_used,
             "created_at": t.created_at} for t in rows]


@router.post("/tokens")
def create_token(body: PatIn, request: Request, u: User = Depends(current_user), db: Session = Depends(get_db)):
    name = body.name.strip()[:120]
    if not name:
        raise HTTPException(400, "dê um nome ao token")
    days = max(1, min(int(body.days or PAT_MAX_DAYS), PAT_MAX_DAYS))  # todo token expira (no máximo 1 ano)
    raw, h, prefix = new_pat()
    exp = datetime.now(timezone.utc) + timedelta(days=days)
    db.add(ApiToken(user_id=u.id, name=name, token_hash=h, prefix=prefix, expires_at=exp))
    db.commit()
    audit.record(db, category="access", action="pat_created", username=u.username, ip=client_ip(request),
                 object_name=name, detail={"days": days})
    return {"token": raw, "expires_at": exp, "note": "copie agora: o token não será mostrado de novo"}


@router.delete("/tokens/{token_id}")
def delete_token(token_id: int, request: Request, u: User = Depends(current_user), db: Session = Depends(get_db)):
    t = db.get(ApiToken, token_id)
    if t is None or t.user_id != u.id:
        raise HTTPException(404, "token não encontrado")
    name = t.name
    db.delete(t)
    db.commit()
    audit.record(db, category="access", action="pat_revoked", username=u.username, ip=client_ip(request),
                 object_name=name)
    return {"ok": True}


# ----------------------------------------------------------------------------- SSO Entra ID (OIDC)
# O "state" é um JWT assinado (vale em qualquer processo da API) e vai junto com um cookie que amarra
# o retorno ao mesmo navegador que começou o login (proteção contra CSRF de login).
_STATE_COOKIE = "lake_oidc"


def _oidc(db: Session) -> dict:
    s = db.get(Setting, "oidc")
    cfg = s.value if s else {}
    if not cfg.get("enabled"):
        raise HTTPException(400, "SSO não habilitado (Configurações > Login)")
    return cfg


_DISCOVERY: dict[str, tuple[float, dict]] = {}


def _discovery(issuer: str) -> dict:
    hit = _DISCOVERY.get(issuer)
    if hit and time.monotonic() - hit[0] < 3600:
        return hit[1]
    r = httpx.get(issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=15)
    r.raise_for_status()
    _DISCOVERY[issuer] = (time.monotonic(), r.json())
    return _DISCOVERY[issuer][1]


def _redirect_uri() -> str:
    return f"{runtime.public_url()}/api/auth/oidc/callback"


@router.get("/oidc/enabled")
def oidc_enabled(db: Session = Depends(get_db)):
    s = db.get(Setting, "oidc")
    return {"enabled": bool(s and s.value.get("enabled")), "label": (s.value.get("label") if s else None) or "Entrar com Microsoft"}


@router.get("/oidc/login")
def oidc_login(db: Session = Depends(get_db)):
    cfg = _oidc(db)
    disc = _discovery(cfg["issuer"])
    nonce = secrets.token_urlsafe(24)
    state = jwt.encode({"typ": "oidc_state", "n": nonce, "exp": int(time.time()) + 600}, get_settings().jwt_secret,
                       algorithm="HS256")
    q = {"client_id": cfg["client_id"], "response_type": "code", "scope": cfg.get("scopes", "openid profile email"),
         "redirect_uri": _redirect_uri(), "state": state, "nonce": nonce, "response_mode": "query"}
    resp = RedirectResponse(disc["authorization_endpoint"] + "?" + urlencode(q))
    resp.set_cookie(_STATE_COOKIE, nonce, max_age=600, httponly=True, secure=runtime.is_https(), samesite="lax",
                    path="/api/auth/oidc")
    return resp


@router.get("/oidc/callback")
def oidc_callback(request: Request, code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    if error:
        return RedirectResponse(f"{runtime.public_url()}/#/?sso_error={error[:60]}")
    cfg = _oidc(db)
    try:
        st = decode_token(state)
    except jwt.PyJWTError:
        raise HTTPException(400, "login Microsoft expirou ou é inválido; tente de novo")
    nonce = request.cookies.get(_STATE_COOKIE)
    if st.get("typ") != "oidc_state" or not nonce or not secrets.compare_digest(st.get("n", ""), nonce):
        raise HTTPException(400, "o retorno do login não corresponde a este navegador; tente de novo")
    disc = _discovery(cfg["issuer"])
    secret = ""
    if cfg.get("client_secret_credential_id"):
        cred = db.get(Credential, cfg["client_secret_credential_id"])
        v = read_credential(db, cred)
        secret = v.get("client_secret") or v.get("value", "")
    r = httpx.post(disc["token_endpoint"], data={
        "grant_type": "authorization_code", "code": code, "client_id": cfg["client_id"], "client_secret": secret,
        "redirect_uri": _redirect_uri()}, timeout=15)
    if r.status_code >= 400:
        raise HTTPException(401, f"falha no SSO: {r.text[:200]}")
    id_token = r.json()["id_token"]
    jwks = jwt.PyJWKClient(disc["jwks_uri"])
    key = jwks.get_signing_key_from_jwt(id_token).key
    claims = jwt.decode(id_token, key, algorithms=["RS256"], audience=cfg["client_id"], issuer=disc.get("issuer"))
    if claims.get("nonce") != nonce:
        raise HTTPException(401, "resposta do SSO inválida (nonce)")
    username = (claims.get("preferred_username") or claims.get("email") or claims["sub"]).lower()
    u = db.execute(select(User).where(User.username == username)).scalar()
    ip = client_ip(request)
    if u is None:
        u = User(username=username, email=claims.get("email") or username, full_name=claims.get("name"),
                 auth_source="oidc", profile=cfg.get("default_profile", "analyst"))
        db.add(u)
    elif not u.is_active:
        audit.record(db, category="access", action="login_sso_denied", username=username, ip=ip, result="denied",
                     detail={"motivo": "usuário desativado"})
        return RedirectResponse(f"{runtime.public_url()}/#/?sso_error=usuario_desativado")
    u.last_login = datetime.now(timezone.utc)
    # sincroniza grupos pelo mapeamento objectId → grupo da plataforma
    mapping = cfg.get("group_mapping") or {}
    ext = claims.get(cfg.get("groups_claim", "groups")) or []
    if ext and mapping:
        names = {mapping[g] for g in ext if g in mapping}
        u.groups = list(db.execute(select(Group).where(Group.name.in_(names))).scalars())
    db.commit()
    audit.record(db, category="access", action="login_sso", username=u.username, ip=ip)
    # código de uso único (60 s) trocado pela sessão via POST: o token de sessão nunca aparece na URL
    one_time = jwt.encode({"typ": "sso_code", "sub": u.username, "jti": secrets.token_hex(16),
                           "exp": int(time.time()) + 60}, get_settings().jwt_secret, algorithm="HS256")
    resp = RedirectResponse(f"{runtime.public_url()}/#/sso?code={one_time}")
    resp.delete_cookie(_STATE_COOKIE, path="/api/auth/oidc")
    return resp


class SsoCodeIn(BaseModel):
    code: str


@router.post("/oidc/exchange")
def oidc_exchange(body: SsoCodeIn, db: Session = Depends(get_db)):
    try:
        c = decode_token(body.code)
    except jwt.PyJWTError:
        raise HTTPException(401, "código do SSO expirado; entre de novo")
    if c.get("typ") != "sso_code" or db.get(RevokedToken, c["jti"]) is not None:
        raise HTTPException(401, "código do SSO inválido ou já usado")
    db.add(RevokedToken(jti=c["jti"], expires_at=datetime.fromtimestamp(int(c["exp"]), timezone.utc)))
    db.commit()
    u = db.execute(select(User).where(User.username == c["sub"])).scalar()
    if u is None or not u.is_active:
        raise HTTPException(401, "usuário inativo")
    return _session_payload(u)
