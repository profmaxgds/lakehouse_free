"""Fluxo ponta a ponta com Spark local: conector → bronze → SQL com máscara/filtro → auditoria."""
import json

import httpx
import pytest
from sqlalchemy import select

from lakecore import audit, catalog as cat
from lakecore.connectors import runner as runner_mod
from lakecore.connectors.http_source import HttpSource
from lakecore.executor import run_sql
from lakecore.models import (Connector, Credential, Grant, Group, RowFilter, Storage, Vault)
from lakecore.permissions import PermissionDenied, Principal
from lakecore.vault import read_credential, write_credential


def test_local_vault_roundtrip(db):
    v = db.execute(select(Vault).where(Vault.name == "cofre-teste")).scalar() or Vault(name="cofre-teste", provider="local")
    db.add(v)
    db.flush()
    c = Credential(name="cs-api", vault_id=v.id, secret_name="cs-api", kind="oauth2_client")
    db.add(c)
    db.flush()
    write_credential(db, c, {"client_id": "abc", "client_secret": "xyz"})
    assert read_credential(db, c) == {"client_id": "abc", "client_secret": "xyz"}
    from lakecore.models import LocalSecret
    raw = db.execute(select(LocalSecret).where(LocalSecret.name == "cs-api")).scalar().ciphertext
    assert "xyz" not in raw


def test_audit_chain_detects_tampering(db):
    for i in range(3):
        audit.record(db, category="access", action="login", username=f"u{i}", detail={"password": "nao-grava"})
    assert audit.verify_chain(db)["ok"]
    from lakecore.models import AuditEvent
    last = db.execute(select(AuditEvent).order_by(AuditEvent.id.desc())).scalar()
    assert last.detail["password"] == "••••"
    last.username = "adulterado"
    db.flush()
    assert not audit.verify_chain(db)["ok"]
    db.rollback()


@pytest.fixture()
def lake(db, lake_dir):
    st = db.execute(select(Storage).where(Storage.name == "e2e")).scalar()
    if st is None:
        for s in db.execute(select(Storage)).scalars():
            s.is_default = False
        st = Storage(name="e2e", kind="local", config={"path": lake_dir + "/e2e"}, is_default=True)
        db.add(st)
        db.commit()
    return st


def test_connector_to_sql_with_governance(db, lake, monkeypatch):
    hosts = [{"id": i, "hostname": f"srv-{i:03d}", "owner": {"email": f"dono{i}@empresa.com"},
              "unidade": "SP" if i % 2 else "RJ", "modified": f"2026-12-0{1 + i % 5}"} for i in range(1, 11)]

    def handler(req: httpx.Request):
        page = int(req.url.params.get("page", 1))
        return httpx.Response(200, json={"data": hosts[(page - 1) * 4: page * 4]})

    real_init = HttpSource.__init__

    def fake_init(self, config, secret, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        real_init(self, config, secret, **kw)

    monkeypatch.setattr(HttpSource, "__init__", fake_init)

    conn = Connector(name="inventario-teste", kind="http", target_catalog="infra", target_schema="bronze_inv",
                     config={"base_url": "https://inv.test", "auth": {"type": "none"},
                             "endpoints": [{"name": "hosts", "path": "/hosts", "records_path": "data",
                                            "incremental": {"field": "modified"},
                                            "pagination": {"type": "page", "size": 4, "start": 1}}]})
    db.add(conn)
    db.commit()
    run = runner_mod.queue_run(db, conn, requested_by="admin")
    run = runner_mod.run_connector(db, run.id)
    assert run.status == "success", run.log
    assert run.rows == 10
    tbl = cat.get_table(db, "infra", "bronze_inv", "hosts")
    assert {"hostname", "owner_email", "_raw"} <= {c["name"] for c in tbl.columns}

    admin = Principal(user_id=1, username="admin", profile="admin")
    res = run_sql(db, admin, "SELECT count(*) AS n FROM infra.bronze_inv.hosts")
    assert res.rows == [[10]]

    # analista com SELECT, filtro por unidade e máscara de e-mail
    grp = db.execute(select(Group).where(Group.name == "time_sp")).scalar() or Group(name="time_sp")
    db.add(grp)
    db.flush()
    c = cat.get_catalog(db, "infra")
    for typ, oid, pv in [("catalog", c.id, "USE_CATALOG"), ("catalog", c.id, "USE_SCHEMA"), ("table", tbl.id, "SELECT")]:
        db.add(Grant(group_id=grp.id, securable_type=typ, securable_id=oid, privilege=pv))
    tbl.column_tags = {"owner_email": ["pii"]}
    db.add(RowFilter(table_id=tbl.id, name="unidade", expression="unidade = {attr:unidade}"))
    db.commit()
    ana = Principal(user_id=1, username="ana", profile="analyst", group_ids={grp.id}, group_names=["time_sp"],
                    attributes={"unidade": "SP"})
    res = run_sql(db, ana, "SELECT hostname, owner_email, unidade FROM infra.bronze_inv.hosts ORDER BY hostname")
    assert len(res.rows) == 5
    assert {r[1] for r in res.rows} == {"***"}
    assert {r[2] for r in res.rows} == {"SP"}

    with pytest.raises(PermissionDenied):
        run_sql(db, ana, "SELECT * FROM delta.`/etc`")

    # segunda execução: incremental não duplica (fonte devolve tudo, mas watermark fica registrado)
    from lakecore.models import ConnectorState
    st = db.get(ConnectorState, (conn.id, "hosts"))
    assert st.watermark == "2026-12-05"
