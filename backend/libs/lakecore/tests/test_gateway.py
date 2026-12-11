import pytest
from sqlalchemy import select

from lakecore import catalog as cat
from lakecore.models import Grant, Group, MaskPolicy, RowFilter, Storage, User
from lakecore.permissions import PermissionDenied, Principal
from lakecore.sqlgateway import Gateway, GatewayError


@pytest.fixture()
def setup(db, lake_dir):
    st = db.execute(select(Storage).where(Storage.name == "gw-local")).scalar()
    if st is None:
        st = Storage(name="gw-local", kind="local", config={"path": lake_dir}, is_default=True)
        db.add(st)
        db.flush()
    soc = db.execute(select(Group).where(Group.name == "soc")).scalar() or Group(name="soc")
    db.add(soc)
    db.flush()
    c = cat.create_catalog(db, "seguranca", if_not_exists=True, storage_id=st.id)
    cat.create_schema(db, "seguranca", "gold", if_not_exists=True)
    t = cat.ensure_table(db, "seguranca", "gold", "ativos")
    t.columns = [{"name": "id", "type": "bigint"}, {"name": "hostname", "type": "string"},
                 {"name": "dono_email", "type": "string"}, {"name": "unidade", "type": "string"}]
    t.column_tags = {"dono_email": ["pii"]}
    db.flush()
    analyst = Principal(user_id=1, username="ana", profile="analyst", group_ids={soc.id}, group_names=["soc"],
                        attributes={"unidade": "SP"})
    return {"db": db, "soc": soc, "catalog": c, "table": t, "analyst": analyst, "lake": lake_dir}


def grant(db, group, typ, obj_id, priv):
    db.add(Grant(group_id=group.id, securable_type=typ, securable_id=obj_id, privilege=priv))
    db.flush()


def test_denied_without_grants(setup):
    gw = Gateway(setup["db"], setup["analyst"])
    with pytest.raises(PermissionDenied):
        gw.plan("select * from seguranca.gold.ativos")


def test_select_rewrites_with_mask_and_row_filter(setup):
    db, soc, t = setup["db"], setup["soc"], setup["table"]
    grant(db, soc, "catalog", setup["catalog"].id, "USE_CATALOG")
    grant(db, soc, "catalog", setup["catalog"].id, "USE_SCHEMA")
    grant(db, soc, "schema", t.schema_id, "SELECT")
    db.add(RowFilter(table_id=t.id, name="por unidade", expression="unidade = {attr:unidade}"))
    db.flush()
    plan = Gateway(db, setup["analyst"]).plan("SELECT a.hostname, a.dono_email FROM seguranca.gold.ativos a WHERE id > 1")
    assert plan.action == "read"
    assert plan.tables == ["seguranca.gold.ativos"]
    s = plan.statement
    assert "'***' AS `dono_email`" in s
    assert "unidade = 'SP'" in s
    assert setup["lake"] in s and "seguranca.gold" not in s.replace(setup["lake"], "")


def test_admin_skips_policies_and_cte(setup):
    admin = Principal(user_id=2, username="admin", profile="admin")
    plan = Gateway(setup["db"], admin).plan(
        "WITH x AS (SELECT * FROM seguranca.gold.ativos) SELECT count(*) FROM x")
    assert "'***'" not in plan.statement
    assert "WITH x AS" in plan.statement


def test_default_catalog_and_use(setup):
    admin = Principal(user_id=2, username="admin", profile="admin")
    gw = Gateway(setup["db"], admin, default_catalog="seguranca", default_schema="gold")
    assert gw.plan("select * from ativos").tables == ["seguranca.gold.ativos"]
    p = gw.plan("USE seguranca.gold")
    assert p.session == {"catalog": "seguranca", "schema": "gold"}


def test_direct_path_denied_for_analyst(setup):
    with pytest.raises(PermissionDenied):
        Gateway(setup["db"], setup["analyst"]).plan("select * from delta.`/tmp/qualquer`")


def test_analyst_cannot_write(setup):
    with pytest.raises(PermissionDenied):
        Gateway(setup["db"], setup["analyst"]).plan("insert into seguranca.gold.ativos select 1,'a','b','c'")


def test_ctas_registers_table(setup):
    eng = Principal(user_id=3, username="eng", profile="admin")
    plan = Gateway(setup["db"], eng).plan("CREATE TABLE seguranca.gold.resumo AS SELECT unidade, count(*) n FROM seguranca.gold.ativos GROUP BY unidade")
    assert plan.target.full_name == "seguranca.gold.resumo"
    assert plan.ctas_location and plan.statement.upper().startswith("SELECT")
    assert cat.get_table(setup["db"], "seguranca", "gold", "resumo") is not None


def test_grant_command_and_show(setup):
    admin = Principal(user_id=2, username="admin", profile="admin")
    gw = Gateway(setup["db"], admin)
    p = gw.plan("GRANT SELECT, MODIFY ON TABLE seguranca.gold.ativos TO `soc`")
    assert "GRANT" in p.message
    rows = gw.plan("SHOW GRANTS ON TABLE seguranca.gold.ativos").rows
    assert {r[1] for r in rows if r[0] == "soc"} >= {"SELECT", "MODIFY"}
    gw.plan("REVOKE MODIFY ON TABLE seguranca.gold.ativos FROM soc")
    rows = gw.plan("SHOW GRANTS ON TABLE seguranca.gold.ativos").rows
    assert "MODIFY" not in {r[1] for r in rows if r[0] == "soc"}


def test_view_expands_with_reader_permissions(setup):
    db = setup["db"]
    admin = Principal(user_id=2, username="admin", profile="admin")
    Gateway(db, admin).plan("CREATE VIEW seguranca.gold.vw_sp AS SELECT hostname, unidade FROM seguranca.gold.ativos WHERE unidade = 'SP'")
    plan = Gateway(db, admin).plan("select * from seguranca.gold.vw_sp")
    assert "seguranca.gold.ativos" in plan.tables and "seguranca.gold.vw_sp" in plan.tables


def test_multiple_statements_rejected(setup):
    admin = Principal(user_id=2, username="admin", profile="admin")
    with pytest.raises(GatewayError):
        Gateway(setup["db"], admin).plan("select 1; drop table x")
    # ';' dentro de string é permitido
    Gateway(setup["db"], admin).plan("select ';' as x")


def test_report_viewer_cannot_query(setup):
    p = Principal(user_id=9, username="viewer", profile="report_viewer")
    with pytest.raises(PermissionDenied):
        Gateway(setup["db"], p).plan("select 1")
