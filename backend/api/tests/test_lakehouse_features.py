"""Rotas novas: volumes (envio, navegação, download), conector de arquivos, busca, linhagem, selo/clusterização,
desempenho e pipelines, de ponta a ponta pela API."""
import os
import tempfile
import time

os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_api_feat"
os.environ["LAKE_SPARK_MODE"] = "local"
os.environ["LAKE_TABLE_FORMAT"] = "parquet"
os.environ["LAKE_ENV"] = "dev"
os.environ["LAKE_INLINE_RUNNER"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

LAKE = tempfile.mkdtemp(prefix="lake-feat-")


@pytest.fixture(scope="module")
def c():
    eng = create_engine("postgresql+psycopg://lake:lake@localhost:5432/lake", isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS lake_api_feat WITH (FORCE)"))
        conn.execute(text("CREATE DATABASE lake_api_feat"))
    eng.dispose()
    os.environ["LAKE_DATABASE_URL"] = "postgresql+psycopg://lake:lake@localhost:5432/lake_api_feat"
    os.environ["LAKE_INLINE_RUNNER"] = "true"
    from lakecore.config import reset_settings
    from lakecore.db import reset_engine
    reset_settings()
    reset_engine()
    from app.main import app
    with TestClient(app) as client:
        yield client
    reset_engine()


def H(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "Admin@12345"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def sql(c, h, q):
    r = c.post("/api/sql/execute", headers=h, json={"sql": q})
    assert r.status_code == 200, r.text
    return r.json()


def wait_run(c, h, cid):
    for _ in range(120):
        runs = c.get(f"/api/connectors/{cid}/runs", headers=h).json()
        if runs and runs[0]["status"] not in ("queued", "running"):
            return runs[0]
        time.sleep(0.5)
    raise AssertionError("execução não terminou")


def test_volumes_files_connector_and_catalog(c):
    h = H(c)
    st = c.get("/api/storages", headers=h).json()[0]
    assert c.put(f"/api/storages/{st['id']}", headers=h, json={"name": "lake-local", "kind": "local", "path": LAKE, "is_default": True}).status_code == 200
    for q in ["CREATE CATALOG feat", "CREATE SCHEMA feat.landing", "CREATE SCHEMA feat.gold"]:
        sql(c, h, q)

    # volume pela API, envio e navegação
    r = c.post("/api/volumes", headers=h, json={"catalog": "feat", "schema_name": "landing", "name": "entrada", "comment": "teste"})
    assert r.status_code == 200, r.text
    base = r.json()["path"]
    assert base == "/Volumes/feat/landing/entrada"
    up = c.post("/api/volumes/upload", headers=h, data={"path": base + "/hosts", "overwrite": "false"},
                files={"file": ("a.json", b'{"id": 1, "host": "srv-a", "cvss": 9.1}\n{"id": 2, "host": "srv-b", "cvss": 4}\n')})
    assert up.status_code == 200, up.text
    br = c.get("/api/volumes/browse", headers=h, params={"path": base}).json()
    assert br["writable"] and [e["name"] for e in br["entries"]] == ["hosts"]
    dl = c.get("/api/volumes/download", headers=h, params={"path": base + "/hosts/a.json"})
    assert dl.status_code == 200 and b"srv-a" in dl.content
    assert c.get("/api/volumes/browse", headers=h, params={"path": "/etc"}).status_code == 403
    assert c.get("/api/volumes/browse", headers=h, params={"path": base + "/../../x"}).status_code == 400
    tree = c.get("/api/catalog/tree", headers=h).json()
    assert any(v["name"] == "entrada" for cat in tree for s in cat["schemas"] for v in s.get("volumes", []))

    # conector de arquivos: valida pasta e executa
    bad = c.post("/api/connectors", headers=h, json={"name": "arq-ruim", "kind": "files", "target_catalog": "feat", "target_schema": "bronze",
                                                      "config": {"source": "/Volumes/feat/landing/nao_existe", "format": "json"}})
    assert bad.status_code == 400
    meta = c.get("/api/connectors/meta", headers=h).json()
    assert "json_exportacoes" in meta["templates"]["files"] and "azure_event_hubs" in meta["templates"]["events"]
    r = c.post("/api/connectors", headers=h, json={"name": "arq-hosts", "kind": "files", "target_catalog": "feat", "target_schema": "bronze",
                                                    "write_mode": "append",
                                                    "config": {"source": base + "/hosts", "format": "json", "pattern": "*.json", "target_table": "hosts"}})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    t = c.post("/api/connectors/test", headers=h, json={"kind": "files", "config": {"source": base + "/hosts", "pattern": "*.json"}}).json()
    assert t["ok"] and t["files"] == 1
    assert c.post(f"/api/connectors/{cid}/run", headers=h, json={}).status_code == 200
    run = wait_run(c, h, cid)
    assert run["status"] == "success" and run["rows"] == 2
    files = c.get(f"/api/connectors/{cid}/files", headers=h).json()
    assert files[0]["status"] == "done"

    # tabela derivada → linhagem, impacto, busca, selo e clusterização
    sql(c, h, "CREATE TABLE feat.gold.criticos AS SELECT host, cast(cvss AS double) AS cvss FROM feat.bronze.hosts WHERE cast(cvss AS double) >= 7")
    tid = next(t["id"] for cat in c.get("/api/catalog/tree", headers=h).json() for s in cat["schemas"] for t in s["tables"] if t["full_name"] == "feat.gold.criticos")
    lin = c.get(f"/api/catalog/tables/{tid}/lineage", headers=h).json()
    assert any(e["from"] == "feat.bronze.hosts" and e["to"] == "feat.gold.criticos" for e in lin["edges"])
    assert any(n["id"].startswith("files:") for n in c.get(f"/api/catalog/tables/{tid}/lineage?depth=3", headers=h).json()["nodes"])
    assert {"column": "cvss", "source_table": "feat.bronze.hosts", "source_column": "cvss"}.items() <= \
        next(x for x in lin["columns"] if x["column"] == "cvss").items()
    src_id = next(t["id"] for cat in c.get("/api/catalog/tree", headers=h).json() for s in cat["schemas"] for t in s["tables"] if t["full_name"] == "feat.bronze.hosts")
    imp = c.get(f"/api/catalog/tables/{src_id}/impact", headers=h, params={"column": "cvss"}).json()
    assert any(d["table"] == "feat.gold.criticos" for d in imp["downstream"])
    r = c.put(f"/api/catalog/tables/{tid}/properties", headers=h, json={"selo": "certificada", "clustering_columns": ["host"]})
    assert r.status_code == 200 and r.json()["clustering_columns"] == ["host"]
    assert c.put(f"/api/catalog/tables/{tid}/properties", headers=h, json={"clustering_columns": ["nao_existe"]}).status_code == 400
    res = c.get("/api/catalog/search", headers=h, params={"q": "cvss"}).json()["results"]
    assert res[0]["full_name"] == "feat.gold.criticos" and res[0]["selo"] == "certificada"
    assert c.get("/api/catalog/search", headers=h, params={"seal": "certificada"}).json()["total"] == 1

    # desempenho e manutenção
    acc = c.get("/api/performance/accelerator", headers=h).json()
    assert acc["kind"] == "none"
    b = c.post("/api/performance/benchmark", headers=h, json={"sql": "SELECT host FROM feat.gold.criticos", "repeats": 1})
    assert b.status_code == 200 and b.json()["runs"]["spark"]["median_ms"] >= 0
    assert c.post("/api/performance/benchmark", headers=h, json={"sql": "DROP TABLE feat.gold.criticos"}).status_code == 400
    assert c.put("/api/performance/maintenance", headers=h, json={"targets": "feat.*", "vacuum_hours": 24}).status_code == 400
    m = c.put("/api/performance/maintenance", headers=h, json={"targets": "feat.*,-feat.bronze*", "vacuum_hours": 168}).json()
    assert [p["table"] for p in m["plan"]] == ["feat.gold.criticos"] and m["plan"][0]["clustering"] == ["host"]

    # SQL: volumes e locais externos
    assert sql(c, h, "SHOW VOLUMES IN feat.landing")["rows"][0][0] == "entrada"
    os.makedirs(LAKE + "/externo", exist_ok=True)
    assert c.post("/api/volumes/locations", headers=h, json={"name": "externo", "url": LAKE + "/externo"}).status_code == 200
    assert c.get("/api/volumes/browse", headers=h, params={"path": LAKE + "/externo"}).status_code == 200
