"""Dados de exemplo: gerar pelos conectores reais com transporte simulado e remover sem deixar resíduo."""
from sqlalchemy import select

from lakecore import demo
from lakecore.executor import run_sql
from lakecore.models import Catalog, Connector, Dashboard, Group, Storage, User
from lakecore.permissions import Principal


def test_generate_and_remove(db, lake_dir):
    for s in db.execute(select(Storage)).scalars():
        s.is_default = False
    db.add(Storage(name="demo-test", kind="local", config={"path": lake_dir + "/demo"}, is_default=True))
    db.commit()
    admin = Principal.from_user(db.execute(select(User).where(User.username == "admin")).scalar())
    st = demo.generate(db, admin, 200)
    assert st["status"] == "done", st.get("error")
    assert st["summary"]["assets"] > 180
    rows = dict(run_sql(db, admin, "SELECT prioridade, count(*) FROM exemplo.gold.vulnerabilidades_abertas GROUP BY prioridade").rows)
    assert set(rows) <= {"P1", "P2", "P3", "P4"} and sum(rows.values()) == st["summary"]["open_vulns"]
    problems = {r[0] for r in run_sql(db, admin, "SELECT DISTINCT problema FROM exemplo.gold.qualidade_inventario").rows}
    assert "Fora do CMDB (shadow IT)" in problems
    ana = Principal.from_user(db.execute(select(User).where(User.username == "exemplo.ana")).scalar())
    r = run_sql(db, ana, "SELECT DISTINCT unidade, responsavel_email FROM exemplo.gold.ativo_360").rows
    assert {x[0] for x in r} == {"SP"} and {x[1] for x in r} == {"***"}
    assert len(db.execute(select(Dashboard)).scalars().all()) >= 2

    demo.remove(db, admin)
    assert db.execute(select(Catalog).where(Catalog.name == "exemplo")).scalar() is None
    assert not db.execute(select(Connector).where(Connector.name.like("exemplo-%"))).scalars().all()
    assert not db.execute(select(Group).where(Group.name.like("exemplo_%"))).scalars().all()
    assert demo.get_state(db)["status"] == "idle"
