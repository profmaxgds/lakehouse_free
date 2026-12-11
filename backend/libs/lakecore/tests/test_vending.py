"""Credential vending (modo governado): escopo por pasta, permissões, bloqueio com filtro/máscara e auditoria.
A assinatura real (SAS de delegação de usuário no ADLS) é trocada por um assinador falso: aqui não há Azure."""
import pytest
from sqlalchemy import select

from lakecore import catalog as cat_mod, vending
from lakecore.models import AuditEvent, Group, Grant, MaskPolicy, RowFilter, Storage
from lakecore.permissions import Principal

ADMIN = Principal(user_id=1, username="admin", profile="admin")
calls = []


def fake_signer(db, st, container, prefix, permissions, start, expiry):
    calls.append((container, prefix, permissions))
    return f"sv=2024&sp={permissions}&sr=d&sig=FAKE-{prefix.replace('/', '_')}"


@pytest.fixture()
def gov(db):
    st = db.execute(select(Storage).where(Storage.name == "adls_gov")).scalar()
    if st is None:
        st = Storage(name="adls_gov", kind="adls", config={"account": "contalake", "container": "lake", "base_path": "dados",
                                                           "auth_mode": "managed_identity", "access_mode": "governado"})
        db.add(st)
        db.flush()
        cat_mod.create_catalog(db, "govc", storage_id=st.id, created_by="admin")
        cat_mod.create_schema(db, "govc", "gold", created_by="admin")
        for n in ("ativos", "pessoas", "rh"):
            cat_mod.ensure_table(db, "govc", "gold", n, created_by="admin")
        db.commit()
    return st


def test_vend_scope_and_permissions(db, gov):
    t = cat_mod.get_table(db, "govc", "gold", "ativos")
    assert t.location == "abfss://lake@contalake.dfs.core.windows.net/dados/govc/gold/ativos"
    v = vending.vend_table(db, ADMIN, t, signer=fake_signer)
    assert (v.account, v.container, v.prefix, v.permissions) == ("contalake", "lake", "dados/govc/gold/ativos", "rl")
    w = vending.vend_table(db, ADMIN, t, write=True, minutes=500, signer=fake_signer)
    assert w.permissions == "rlwacd"
    assert (w.expires_at - v.expires_at).total_seconds() > 40 * 60  # limitado a 60 minutos
    conf = vending.spark_session_conf([v.as_dict()])
    assert conf["fs.azure.sas.token.provider.type.contalake.dfs.core.windows.net"] == "lake.LakeSasTokenProvider"
    assert conf["fs.azure.lake.sas.tokens"].startswith("contalake/lake/dados/govc/gold/ativos::sv=2024&sp=rl")
    assert db.execute(select(AuditEvent).where(AuditEvent.action == "credential_vended")).first()

    grp = Group(name="leitores_gov")
    db.add(grp)
    db.flush()
    ana = Principal(user_id=77, username="ana", profile="analyst", group_ids={grp.id}, group_names=["leitores_gov"])
    with pytest.raises(vending.VendingError):
        vending.vend_table(db, ana, t, signer=fake_signer)
    cat = cat_mod.get_catalog(db, "govc")
    sch = cat_mod.get_schema(db, "govc", "gold")
    for typ, oid, priv in (("catalog", cat.id, "USE_CATALOG"), ("schema", sch.id, "USE_SCHEMA"), ("table", t.id, "SELECT")):
        db.add(Grant(securable_type=typ, securable_id=oid, group_id=grp.id, privilege=priv, granted_by="admin"))
    db.flush()
    assert vending.vend_table(db, ana, t, signer=fake_signer).permissions == "rl"
    with pytest.raises(vending.VendingError):
        vending.vend_table(db, ana, t, write=True, signer=fake_signer)


def test_vend_refuses_filtered_or_masked(db, gov):
    p = cat_mod.get_table(db, "govc", "gold", "pessoas")
    db.add(RowFilter(table_id=p.id, name="so_minha_unidade", expression="unidade = '{attr:unidade}'"))
    rh = cat_mod.get_table(db, "govc", "gold", "rh")
    rh.column_tags = {"cpf": ["pii"]}
    if not db.execute(select(MaskPolicy).where(MaskPolicy.tag == "pii")).scalar():
        db.add(MaskPolicy(tag="pii", mask_expression="'***'"))
    db.flush()
    for t in (p, rh):
        with pytest.raises(vending.VendingError, match="filtro de linha ou máscara"):
            vending.vend_table(db, ADMIN, t, signer=fake_signer)


def test_only_governed_adls_is_vended():
    assert vending.governed(Storage(name="l", kind="local", config={"path": "/tmp/x"})) is False
    assert vending.governed(Storage(name="a", kind="adls", config={"access_mode": "identidade_do_servidor"})) is False
    assert vending.governed(Storage(name="g", kind="adls", config={"access_mode": "governado"})) is True
