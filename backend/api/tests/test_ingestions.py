"""Rotas da gestão de ingestões: execução por conector, ações sobre a execução e painel."""
import os
import tempfile

os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_ing_test"
os.environ["LAKE_SPARK_MODE"] = "local"
os.environ["LAKE_TABLE_FORMAT"] = "parquet"
os.environ["LAKE_ENV"] = "dev"
os.environ["LAKE_INLINE_RUNNER"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402


@pytest.fixture(scope="module")
def client():
    eng = create_engine("postgresql+psycopg://lake:lake@localhost:5432/lake", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lake_ing_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE lake_ing_test"))
    eng.dispose()
    os.environ.update({"LAKE_DATABASE_URL": "postgresql+psycopg://lake:lake@localhost:5432/lake_ing_test",
                       "LAKE_INLINE_RUNNER": "false", "LAKE_ENV": "dev", "LAKE_SPARK_MODE": "local"})
    from lakecore.config import reset_settings
    from lakecore.db import reset_engine
    reset_settings()
    reset_engine()
    from app.main import app
    with TestClient(app) as c:
        yield c
    reset_engine()


def test_execution_actions_and_overview(client):
    c = client
    H = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"username": "admin", "password": "Admin@12345"}).json()["access_token"]}
    st = c.get("/api/storages", headers=H).json()[0]
    c.put(f"/api/storages/{st['id']}", headers=H, json={"name": "l", "kind": "local", "path": tempfile.mkdtemp(), "is_default": True})
    meta = c.get("/api/connectors/meta", headers=H).json()
    assert meta["execution_defaults"]["retention_days"] == 7 and meta["execution_limits"]["memory_mb"]["min"] == 256
    body = {"name": "qualys-hosts", "kind": "http", "template": None, "config": {"base_url": "https://qualys.test",
            "endpoints": [{"name": "hosts", "path": "/h", "records_path": "data"}]},
            "target_catalog": "infra", "target_schema": "bronze", "write_mode": "append"}
    r = c.post("/api/connectors", headers=H, json=body)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["execution"]["load_batch_mb"] == 1024

    r = c.put(f"/api/connectors/{cid}/execution", headers=H, json={"memory_mb": 2048, "load_batch_mb": 512, "retention_days": 3})
    assert r.status_code == 200, r.text
    assert r.json()["execution"]["memory_mb"] == 2048 and r.json()["execution"]["retention_days"] == 3
    assert c.put(f"/api/connectors/{cid}/execution", headers=H, json={"memory_mb": 1}).status_code == 400
    # salvar o conector pela tela principal não apaga a aba Execução
    r = c.put(f"/api/connectors/{cid}", headers=H, json={**body, "description": "x"})
    assert r.status_code == 200 and r.json()["execution"]["memory_mb"] == 2048

    run = c.post(f"/api/connectors/{cid}/run", headers=H, json={}).json()
    assert run["status"] == "queued"
    ov = c.get("/api/ingestions", headers=H).json()
    assert ov["usage"]["queued"] == 1 and ov["items"][0]["connector_name"] == "qualys-hosts"
    assert ov["items"][0]["actions"] == ["cancel"] and ov["capacity"]["executor"] == "pool"
    assert c.post(f"/api/connectors/runs/{run['id']}/pause", headers=H).status_code == 409  # não está rodando
    r = c.post(f"/api/connectors/runs/{run['id']}/cancel", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert c.post(f"/api/connectors/runs/{run['id']}/explodir", headers=H).status_code == 400
    assert c.get(f"/api/connectors/runs/{run['id']}/streams", headers=H).json() == []
    ev = c.get("/api/audit?category=connector", headers=H)
    if ev.status_code == 200:
        assert "connector_run_cancel" in ev.text
