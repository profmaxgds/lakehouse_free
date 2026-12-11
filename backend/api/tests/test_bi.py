"""Feed OData para Power BI: autenticação Básica com token, $metadata, paginação e governança."""
import base64
import os
import tempfile

os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_bi_test"
os.environ["LAKE_SPARK_MODE"] = "local"
os.environ["LAKE_TABLE_FORMAT"] = "parquet"
os.environ["LAKE_ENV"] = "dev"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

LAKE = tempfile.mkdtemp(prefix="lake-bi-")


@pytest.fixture(scope="module")
def client():
    eng = create_engine("postgresql+psycopg://lake:lake@localhost:5432/lake", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lake_bi_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE lake_bi_test"))
    eng.dispose()
    os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_bi_test"
    from lakecore.config import reset_settings
    from lakecore.db import reset_engine
    reset_settings()
    reset_engine()
    from app.main import app
    with TestClient(app) as c:
        yield c
    reset_engine()


def basic(user, secret):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()}


def test_power_bi_odata(client, monkeypatch):
    c = client
    H = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": "admin", "password": "Admin@12345"}).json()["access_token"]}
    st = c.get("/api/storages", headers=H).json()[0]
    c.put(f"/api/storages/{st['id']}", headers=H, json={"name": "lake-local", "kind": "local", "path": LAKE, "is_default": True})
    r = c.post("/api/demo/generate", headers=H, json={"machines": 200})
    assert r.status_code == 200
    import time
    for _ in range(120):
        s = c.get("/api/demo", headers=H).json()
        if s["status"] in ("done", "failed"):
            break
        time.sleep(1)
    assert s["status"] == "done", s.get("error")

    ds = {d["name"]: d for d in c.get("/api/bi/datasets", headers=H).json()}
    assert {"exemplo_ativos", "exemplo_vulnerabilidades", "exemplo_cobertura"} <= set(ds)

    # sem credencial: desafio Basic (o Power BI pede usuário e senha)
    r = c.get("/api/bi/odata")
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
    # senha normal não serve, só token
    assert c.get("/api/bi/odata", headers=basic("admin", "Admin@12345")).status_code == 401

    tok = c.post("/api/auth/tokens", headers=H, json={"name": "Power BI", "days": 30}).json()["token"]
    B = basic("admin", tok)
    assert c.get("/api/bi/odata", headers=basic("outro", tok)).status_code == 401
    svc = c.get("/api/bi/odata", headers=B).json()
    assert {v["name"] for v in svc["value"]} >= {"exemplo_ativos", "exemplo_cobertura"}
    meta = c.get("/api/bi/odata/$metadata", headers=B).text
    assert '<EntityType Name="exemplo_ativos">' in meta and 'Name="risco" Type="Edm.Double"' in meta
    assert 'Name="tem_edr" Type="Edm.Boolean"' in meta and 'Name="ultimo_contato" Type="Edm.DateTimeOffset"' in meta

    # paginação com nextLink (página pequena para testar)
    import app.routers.bi as bi
    monkeypatch.setattr(bi, "PAGE", 70)
    url, rows = "/api/bi/odata/exemplo_ativos", []
    while url:
        page = c.get(url, headers=B).json()
        rows += page["value"]
        url = page.get("@odata.nextLink", "").replace("http://testserver", "") or None
    total = c.post("/api/sql/execute", headers=H, json={"sql": "SELECT count(*) FROM exemplo.gold.ativo_360"}).json()["rows"][0][0]
    assert len(rows) == total and rows[0]["_linha"] == 1 and rows[-1]["_linha"] == total
    assert len({r["hostname"] for r in rows}) == total

    # $top / $select (pré-visualização do Power BI) e $filter não suportado
    top = c.get("/api/bi/odata/exemplo_ativos?$top=5&$select=hostname,risco", headers=B).json()["value"]
    assert len(top) == 5 and set(top[0]) == {"_linha", "hostname", "risco"}
    assert c.get("/api/bi/odata/exemplo_ativos?$filter=risco gt 50", headers=B).status_code == 501

    # governança: Ana (SOC SP) só vê SP e o e-mail mascarado
    A = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": "exemplo.ana", "password": "Exemplo@2026"}).json()["access_token"]}
    atok = c.post("/api/auth/tokens", headers=A, json={"name": "PBI Ana"}).json()["token"]
    arows = c.get("/api/bi/odata/exemplo_ativos", headers=basic("exemplo.ana", atok)).json()["value"]
    assert arows and {r["unidade"] for r in arows} == {"SP"} and {r["responsavel_email"] for r in arows} == {"***"}

    # leitor de relatórios também consegue (só leitura)
    G = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": "exemplo.gestor", "password": "Exemplo@2026"}).json()["access_token"]}
    gtok = c.post("/api/auth/tokens", headers=G, json={"name": "PBI gestor"}).json()["token"]
    assert len(c.get("/api/bi/odata/exemplo_cobertura", headers=basic("exemplo.gestor", gtok)).json()["value"]) >= 5

    # CSV e .pbids
    csv_text = c.get("/api/bi/csv/exemplo_cobertura", headers=B).text
    assert csv_text.lstrip("﻿").startswith("unidade;ativos")
    pb = c.get("/api/bi/pbids/exemplo_ativos", headers=H).json()
    assert pb["connections"][0]["details"]["protocol"] == "odata"

    # dataset precisa ser SELECT
    assert c.post("/api/bi/datasets", headers=H, json={"name": "x", "label": "x", "sql": "DROP TABLE a.b.c"}).status_code == 400
    # auditoria registra as leituras do BI
    ev = c.get("/api/audit?action=bi_read", headers=H).json()
    assert ev["total"] >= 3
