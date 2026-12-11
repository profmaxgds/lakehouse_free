"""Requisitos de segurança: sessão, escopos restritos, política de senha, endereço, cabeçalhos e verificação."""
import os
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

DB = "postgresql+psycopg://lake:lake@localhost:5432/lake_sec_test"


@pytest.fixture(scope="module")
def client():
    eng = create_engine("postgresql+psycopg://lake:lake@localhost:5432/lake", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lake_sec_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE lake_sec_test"))
    eng.dispose()
    os.environ.update({"LAKE_DATABASE_URL": DB, "LAKE_SPARK_MODE": "local", "LAKE_TABLE_FORMAT": "parquet",
                       "LAKE_ENV": "dev", "LAKE_INLINE_RUNNER": "false"})
    from lakecore.config import reset_settings
    from lakecore.db import reset_engine
    reset_settings()
    reset_engine()
    from app.main import app
    with TestClient(app) as c:
        yield c
    reset_engine()


def _login(c, u="admin", pw="Admin@12345"):
    r = c.post("/api/auth/login", json={"username": u, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _put(c, H, key, **changes):
    cur = c.get("/api/settings", headers=H).json().get(key, {})
    r = c.put(f"/api/settings/{key}", headers=H, json={**cur, **changes})
    return r


def test_headers_and_public(client):
    r = client.get("/api/public/appearance")
    assert r.status_code == 200 and r.json()["default_theme"]
    h = client.get("/api/health").headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
    assert h["cache-control"] == "no-store"
    # token na URL não é aceito (fica em logs e no histórico do navegador)
    H = _login(client)
    tok = H["Authorization"][7:]
    assert client.get(f"/api/auth/me?access_token={tok}").status_code == 401


def test_logout_refresh_and_logout_all(client):
    H = _login(client)
    assert client.get("/api/auth/me", headers=H).status_code == 200
    r = client.post("/api/auth/refresh", headers=H)
    H2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=H).status_code == 401  # o token antigo caiu na renovação
    assert client.get("/api/auth/me", headers=H2).status_code == 200
    assert client.post("/api/auth/logout", headers=H2).status_code == 200
    assert client.get("/api/auth/me", headers=H2).status_code == 401
    A, B = _login(client), _login(client)
    assert client.post("/api/auth/logout-all", headers=A).status_code == 200
    assert client.get("/api/auth/me", headers=B).status_code == 401


def test_password_policy_and_forced_change(client):
    H = _login(client)
    r = client.post("/api/admin/users", headers=H, json={"username": "bruno", "password": "curta1A", "profile": "analyst"})
    assert r.status_code == 400 and "mínimo" in r.text
    r = client.post("/api/admin/users", headers=H, json={"username": "bruno", "password": "Bruno#Senha2026", "profile": "analyst"})
    assert r.status_code == 400 and "nome de usuário" in r.text
    r = client.post("/api/admin/users", headers=H, json={"username": "bruno", "password": "Rio#Claro-2026z", "profile": "analyst"})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/login", json={"username": "bruno", "password": "Rio#Claro-2026z"}).json()
    assert r["password_change_required"]
    R = {"Authorization": f"Bearer {r['access_token']}"}
    assert client.get("/api/catalog/tree", headers=R).status_code == 403
    assert client.post("/api/auth/refresh", headers=R).status_code == 403
    assert client.post("/api/auth/change-password", headers=R,
                       json={"current": "Rio#Claro-2026z", "new": "Rio#Claro-2026z"}).status_code == 400
    r = client.post("/api/auth/change-password", headers=R, json={"current": "Rio#Claro-2026z", "new": "Mar#Verde-2027w"})
    assert r.status_code == 200 and not r.json().get("password_change_required")
    F = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/catalog/tree", headers=F).status_code == 200
    assert client.get("/api/catalog/tree", headers=R).status_code == 401  # sessão antiga encerrada


def test_mfa_required_for_admins(client):
    import pyotp
    H = _login(client)
    assert _put(client, H, "security", require_mfa_admins=True).status_code == 200
    r = client.post("/api/admin/users", headers=H, json={"username": "carla", "password": "Ceu#Limpo-2026q", "profile": "admin"})
    assert r.status_code == 200
    with __import__("lakecore.db", fromlist=["session_scope"]).session_scope() as db:
        from lakecore.models import User
        u = db.query(User).filter_by(username="carla").one()
        u.prefs = {}  # sem troca obrigatória, para isolar o MFA
    r = client.post("/api/auth/login", json={"username": "carla", "password": "Ceu#Limpo-2026q"}).json()
    assert r["mfa_setup_required"]
    R = {"Authorization": f"Bearer {r['access_token']}"}
    assert client.get("/api/admin/users", headers=R).status_code == 403
    sec = client.post("/api/auth/mfa/setup", headers=R).json()["secret"]
    r = client.post("/api/auth/mfa/enable", headers=R, json={"code": pyotp.TOTP(sec).now()}).json()
    F = {"Authorization": f"Bearer {r['access_token']}"}
    assert client.get("/api/admin/users", headers=F).status_code == 200
    assert client.post("/api/auth/mfa/setup", headers=F).status_code == 400  # não troca o MFA sem o administrador
    _put(client, H, "security", require_mfa_admins=False)


def test_ip_rate_limit(client):
    H = _login(client)
    _put(client, H, "security", login_attempts_per_ip=3)
    for _ in range(3):
        assert client.post("/api/auth/login", json={"username": "ninguem", "password": "x"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "Admin@12345"}).status_code == 429
    from app.routers.auth import _limiter
    _limiter._hits.clear()
    _put(client, _login(client), "security", login_attempts_per_ip=30)


def test_network_settings_and_hosts(client):
    H = _login(client)
    assert _put(client, H, "network", public_url="lakehouse.empresa").status_code == 400
    assert _put(client, H, "network", public_url="https://lake.empresa.com.br/app").status_code == 400
    assert _put(client, H, "network", public_url="http://lake.empresa.com.br", force_https=True).status_code == 400
    r = _put(client, H, "network", public_url="https://lake.empresa.com.br/", allowed_hosts="lake2.empresa.com.br, outro",
             enforce_hosts=True)
    assert r.status_code == 200, r.text
    assert r.json()["value"]["public_url"] == "https://lake.empresa.com.br"
    assert r.json()["value"]["allowed_hosts"] == ["lake2.empresa.com.br", "outro"]
    assert client.get("/api/health", headers={"host": "atacante.com"}).status_code == 200  # health sempre responde
    assert client.get("/api/public/appearance", headers={"host": "atacante.com"}).status_code == 421
    assert client.get("/api/public/appearance", headers={"host": "lake.empresa.com.br"}).status_code == 200
    assert client.get("/api/public/appearance", headers={"host": "lake2.empresa.com.br"}).status_code == 200
    # Power BI passa a usar o endereço configurado
    assert client.get("/api/bi/odata", headers=H).json()["@odata.context"].startswith("https://lake.empresa.com.br/")
    d = client.get("/api/network/detect", headers=H).json()
    assert d["public_url_in_use"] == "https://lake.empresa.com.br"
    _put(client, H, "network", public_url="", allowed_hosts=[], enforce_hosts=False)


def test_x_forwarded_for_only_with_trusted_proxy(client):
    H = _login(client)
    hdr = {**H, "x-forwarded-for": "1.2.3.4, 10.0.0.9"}
    assert client.get("/api/network/detect", headers=hdr).json()["client_ip_used"] != "1.2.3.4"
    _put(client, H, "network", trusted_proxies=1)
    assert client.get("/api/network/detect", headers=hdr).json()["client_ip_used"] == "10.0.0.9"
    _put(client, H, "network", trusted_proxies=0)


def test_tokens_expire_and_prefs(client):
    H = _login(client)
    r = client.post("/api/auth/tokens", headers=H, json={"name": "pbi", "days": None}).json()
    from datetime import datetime, timezone
    exp = datetime.fromisoformat(r["expires_at"].replace("Z", "+00:00"))
    assert (exp - datetime.now(timezone.utc)).days <= 365
    assert client.put("/api/auth/prefs", headers=H, json={"theme": "dracula", "sidebar_collapsed": True}).json()["theme"] == "dracula"
    assert client.get("/api/auth/me", headers=H).json()["prefs"]["sidebar_collapsed"] is True


def test_sso_code_is_single_use(client):
    from lakecore.config import get_settings
    code = jwt.encode({"typ": "sso_code", "sub": "admin", "jti": "abc123", "exp": int(time.time()) + 60},
                      get_settings().jwt_secret, algorithm="HS256")
    assert client.post("/api/auth/oidc/exchange", json={"code": code}).status_code == 200
    assert client.post("/api/auth/oidc/exchange", json={"code": code}).status_code == 401


def test_hub_token_not_accepted_by_api(client):
    from lakecore.security import create_access_token
    t = create_access_token("admin", "admin", 2, {"aud_hub": True, "typ": "hub"})
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_security_check(client):
    H = _login(client)
    r = client.get("/api/security/check", headers=H)
    assert r.status_code == 200, r.text
    ids = {i["id"]: i for i in r.json()["items"]}
    assert ids["known_passwords"]["status"] == "falha"  # admin ainda com a senha inicial
    assert ids["audit_chain"]["status"] == "ok"
    assert 0 <= r.json()["score"] <= 100


def test_gateway_page_headers_and_https(client):
    """O gateway (frontend) pede os cabeçalhos das páginas à API: CSP com a URL dos notebooks, HSTS e, com
    HTTPS obrigatório, 403 + X-Lake-Redirect (o Nginx transforma em 308)."""
    H = _login(client)
    r = client.get("/api/public/page-headers", headers={"host": "localhost:8080"})
    assert r.status_code == 204
    csp = r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "frame-src 'self' http://localhost:8000" in csp
    # host não autorizado: 403 sem redirecionamento (o gateway responde 421)
    _put(client, H, "network", public_url="https://lake.empresa.com.br", allowed_hosts=[], enforce_hosts=True)
    r = client.get("/api/public/page-headers", headers={"host": "atacante.com"})
    assert r.status_code == 403 and "x-lake-redirect" not in r.headers
    # HTTPS obrigatório: o redirecionamento leva o caminho original da página
    _put(client, H, "network", enforce_hosts=False, force_https=True, hsts=True)
    r = client.get("/api/public/page-headers", headers={"host": "lake.empresa.com.br", "x-original-uri": "/#/sql?x=1"})
    assert r.status_code == 403 and r.headers["x-lake-redirect"] == "https://lake.empresa.com.br/#/sql?x=1"
    r = client.get("/api/public/page-headers", headers={"host": "lake.empresa.com.br", "x-original-uri": "//evil.com/x"})
    assert r.headers["x-lake-redirect"] == "https://lake.empresa.com.br/"  # sem redirecionamento aberto
    r = client.get("/api/public/page-headers", headers={"host": "lake.empresa.com.br", "x-forwarded-proto": "https"})
    assert r.status_code == 204 and r.headers["strict-transport-security"].startswith("max-age=")
    # chamadas internas pelo nome do serviço não são redirecionadas
    assert client.get("/api/public/appearance", headers={"host": "api:8080"}).status_code == 200
    r = _put(client, {**H, "x-forwarded-proto": "https"}, "network", public_url="", force_https=False, hsts=False)
    assert r.status_code == 200, r.text


def test_client_ip_behind_gateway(client, monkeypatch):
    from app import deps
    H = _login(client)
    monkeypatch.setattr(deps, "BEHIND_GATEWAY", True)
    # o gateway informa quem o chamou em X-Real-IP
    assert client.get("/api/network/detect", headers={**H, "x-real-ip": "10.1.2.3"}).json()["client_ip_used"] == "10.1.2.3"
    # com um proxy HTTPS na frente (1 proxy confiável), vale o X-Forwarded-For que ele mandou, repassado pelo gateway
    _put(client, H, "network", trusted_proxies=1)
    hdr = {**H, "x-real-ip": "172.18.0.9", "x-forwarded-for": "1.2.3.4, 192.168.0.50"}
    assert client.get("/api/network/detect", headers=hdr).json()["client_ip_used"] == "192.168.0.50"
    _put(client, H, "network", trusted_proxies=0)
