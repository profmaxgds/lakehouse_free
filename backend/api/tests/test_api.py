import os
import tempfile

os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_api_test"
os.environ["LAKE_SPARK_MODE"] = "local"
os.environ["LAKE_TABLE_FORMAT"] = "parquet"
os.environ["LAKE_ENV"] = "dev"
os.environ["LAKE_INLINE_RUNNER"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

LAKE = tempfile.mkdtemp(prefix="lake-api-")


@pytest.fixture(scope="module")
def client():
    eng = create_engine("postgresql+psycopg://lake:lake@localhost:5432/lake", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lake_api_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE lake_api_test"))
    eng.dispose()
    os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_api_test"
    from lakecore.config import reset_settings
    from lakecore.db import reset_engine
    reset_settings()
    reset_engine()
    from app.main import app
    with TestClient(app) as c:
        yield c
    reset_engine()


def login(c, u="admin", pw="Admin@12345"):
    r = c.post("/api/auth/login", json={"username": u, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_full_flow(client):
    c = client
    assert c.post("/api/auth/login", json={"username": "admin", "password": "errada"}).status_code == 401
    H = login(c)
    me = c.get("/api/auth/me", headers=H).json()
    assert me["profile"] == "admin" and "manage_vaults" in me["capabilities"]

    # storage local apontando para pasta temporária + teste via Spark
    st = c.get("/api/storages", headers=H).json()[0]
    r = c.put(f"/api/storages/{st['id']}", headers=H, json={"name": "lake-local", "kind": "local", "path": LAKE, "is_default": True})
    assert r.status_code == 200, r.text
    assert c.post(f"/api/storages/{st['id']}/test", headers=H).json()["ok"]

    # cofre local + credencial (valor nunca volta na API)
    vault = c.get("/api/vaults", headers=H).json()[0]
    assert c.post(f"/api/vaults/{vault['id']}/test", headers=H).json()["ok"]
    r = c.post("/api/credentials", headers=H, json={"name": "crowdstrike", "vault_id": vault["id"], "kind": "oauth2_client",
                                                     "value": {"client_id": "id1", "client_secret": "s3gr3d0"}})
    assert r.status_code == 200, r.text
    assert "s3gr3d0" not in r.text
    assert "s3gr3d0" not in c.get("/api/credentials", headers=H).text

    # catálogo e schema por SQL, tabela por CTAS
    for q in ["CREATE CATALOG seguranca", "CREATE SCHEMA seguranca.gold"]:
        r = c.post("/api/sql/execute", headers=H, json={"sql": q})
        assert r.status_code == 200, r.text
    r = c.post("/api/sql/execute", headers=H, json={"sql": "SELECT 1 AS x"})
    assert r.json()["rows"] == [[1]]
    tree = c.get("/api/catalog/tree", headers=H).json()
    assert tree[0]["name"] == "seguranca"

    # usuário analista sem acesso → negado; com grant → permitido
    groups = {g["name"]: g for g in c.get("/api/admin/groups", headers=H).json()}
    r = c.post("/api/admin/users", headers=H, json={"username": "ana", "password": "Sol#Verde-2026x", "profile": "analyst",
                                                     "group_ids": [groups["analistas"]["id"]], "attributes": {"unidade": "SP"}})
    assert r.status_code == 200, r.text
    # senha definida pelo administrador: o primeiro login só permite trocar a senha
    r = c.post("/api/auth/login", json={"username": "ana", "password": "Sol#Verde-2026x"})
    assert r.json()["password_change_required"]
    R = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.get("/api/catalog/tree", headers=R).status_code == 403
    r = c.post("/api/auth/change-password", headers=R, json={"current": "Sol#Verde-2026x", "new": "Lua#Azul-2027y"})
    assert r.status_code == 200, r.text
    A = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.get("/api/catalog/tree", headers=A).json() == []
    assert c.post("/api/sql/execute", headers=A, json={"sql": "CREATE CATALOG x"}).status_code == 403
    r = c.post("/api/sql/execute", headers=H, json={"sql": "GRANT USE_CATALOG, USE_SCHEMA, SELECT ON CATALOG seguranca TO analistas"})
    assert r.status_code == 200, r.text
    assert c.get("/api/catalog/tree", headers=A).json()[0]["schemas"][0]["name"] == "gold"
    assert c.get("/api/vaults/1/secrets", headers=A).status_code == 403

    # conectores: metadados e cadastro
    meta = c.get("/api/connectors/meta", headers=H).json()
    assert "crowdstrike_falcon" in meta["templates"]["http"]
    tpl = meta["templates"]["http"]["crowdstrike_falcon"]
    creds = c.get("/api/credentials", headers=H).json()
    r = c.post("/api/connectors", headers=H, json={"name": "cs-hosts", "kind": "http", "template": "crowdstrike_falcon",
                                                    "config": tpl["config"], "credential_id": creds[0]["id"],
                                                    "target_catalog": "seguranca", "target_schema": "bronze_crowdstrike",
                                                    "schedule_cron": "0 */2 * * *"})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    run = c.post(f"/api/connectors/{cid}/run", headers=H).json()
    assert run["status"] == "queued"
    assert c.get(f"/api/connectors/{cid}/versions", headers=H).json()[0]["version"] == 1

    # painel com widget
    r = c.post("/api/dashboards", headers=H, json={"name": "Cobertura", "widgets": [
        {"id": "w1", "type": "kpi", "title": "Teste", "sql": "SELECT 42 AS value", "x": 0, "y": 0, "w": 3, "h": 2}]})
    assert r.status_code == 200
    q = c.post("/api/dashboards/query", headers=H, json={"sql": "SELECT {{n}} AS value", "params": {"n": 7}}).json()
    assert q["rows"] == [[7]]
    assert c.post("/api/dashboards/query", headers=H, json={"sql": "DROP TABLE seguranca.gold.x"}).status_code == 400

    # auditoria íntegra e com eventos
    v = c.get("/api/audit/verify", headers=H).json()
    assert v["ok"] and v["checked"] > 5
    ev = c.get("/api/audit?category=access", headers=H).json()
    assert any(e["action"] == "login_failed" for e in ev["events"])
    assert c.get("/api/audit", headers=A).status_code == 403

    ov = c.get("/api/overview", headers=H).json()
    assert ov["connectors"] == 1

    # bloqueio após 5 tentativas
    for _ in range(5):
        c.post("/api/auth/login", json={"username": "ana", "password": "x"})
    assert c.post("/api/auth/login", json={"username": "ana", "password": "Lua#Azul-2027y"}).status_code == 423

    # export de configuração não contém segredos
    exp = c.get("/api/config/export", headers=H).text
    assert "s3gr3d0" not in exp and "cs-hosts" in exp
