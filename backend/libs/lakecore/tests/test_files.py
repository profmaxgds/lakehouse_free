"""Volumes e ingestão de arquivos (Auto Loader): só arquivos novos, defeitos em _rescued_data, colunas novas,
recuperação de lote interrompido e permissões de volume."""
import io
import json
import os
import time

import pytest
from sqlalchemy import select

from lakecore import files
from lakecore.connectors import runner
from lakecore.executor import run_sql
from lakecore.models import Connector, Group, IngestedFile, Storage
from lakecore.permissions import PermissionDenied, Principal

ADMIN = Principal(user_id=1, username="admin", profile="admin")


@pytest.fixture()
def lake(db, lake_dir):
    st = db.execute(select(Storage).where(Storage.name == "arq")).scalar()
    if st is None:
        for s in db.execute(select(Storage)).scalars():
            s.is_default = False
        st = Storage(name="arq", kind="local", config={"path": lake_dir + "/arq"}, is_default=True)
        db.add(st)
        db.commit()
    return st


def _write(folder, name, lines):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w") as f:
        f.write("\n".join(lines) + "\n")
    time.sleep(0.05)


def test_volume_and_autoloader(db, lake):
    for q in ["CREATE CATALOG arqc", "CREATE SCHEMA arqc.landing", "CREATE SCHEMA arqc.bronze",
              "CREATE VOLUME arqc.landing.exportacoes COMMENT 'arquivos que chegam das ferramentas'"]:
        run_sql(db, ADMIN, q)
    assert run_sql(db, ADMIN, "SHOW VOLUMES IN arqc.landing").rows[0][:2] == ["exportacoes", "/Volumes/arqc/landing/exportacoes"]

    # envio pela API de arquivos (mesma função usada pela tela)
    r = files.resolve(db, ADMIN, "/Volumes/arqc/landing/exportacoes/qualys", write=True)
    files.upload(db, r, "lote1.json", io.BytesIO(b'{"id": 1, "host": "A", "cvss": 9.8}\n{"id": 2, "host": "B", "cvss": 5}\n'))
    with pytest.raises(files.FileError):
        files.upload(db, r, "lote1.json", io.BytesIO(b"{}"))
    folder = r.uri
    assert [e.name for e in files.list_dir(db, r)] == ["lote1.json"]

    conn = Connector(name="arquivos-qualys", kind="files", target_catalog="arqc", target_schema="bronze",
                     write_mode="append",
                     config={"source": "/Volumes/arqc/landing/exportacoes/qualys", "format": "json", "pattern": "*.json",
                             "target_table": "deteccoes", "max_files_per_batch": 1})
    db.add(conn)
    db.commit()

    run1 = runner.run_connector(db, runner.queue_run(db, conn).id)
    assert run1.status == "success", run1.log
    assert run1.rows == 2
    rows = run_sql(db, ADMIN, "SELECT id, host, cvss, _arquivo_origem FROM arqc.bronze.deteccoes ORDER BY id").rows
    assert rows[0][:3] == ["1", "A", "9.8"] and rows[0][3].endswith("lote1.json")  # texto por padrão, como o Auto Loader

    # sem arquivo novo: nada entra
    run2 = runner.run_connector(db, runner.queue_run(db, conn).id)
    assert run2.rows == 0

    # dois arquivos novos (lotes de 1): coluna nova e uma linha com defeito
    _write(folder, "lote2.json", ['{"id": 3, "host": "C", "cvss": 7.5, "fonte": "agente"}'])
    _write(folder, "lote3.json", ['{"id": 4, "host": "D"}', '{isto nao e json'])
    _write(folder, "ignorar.txt", ["nao entra pelo padrão *.json"])
    run3 = runner.run_connector(db, runner.queue_run(db, conn).id)
    assert run3.status == "success", run3.log
    st = run3.stats["deteccoes"]
    assert st["files"] == 2 and st["rows"] == 3 and "fonte" in st["new_columns"]
    rescued = run_sql(db, ADMIN, "SELECT _rescued_data FROM arqc.bronze.deteccoes WHERE _rescued_data IS NOT NULL").rows
    assert rescued == [["{isto nao e json"]]
    assert run_sql(db, ADMIN, "SELECT count(*) FROM arqc.bronze.deteccoes").rows == [[5]]

    # lote interrompido: fica "processing" e é refeito na próxima execução
    _write(folder, "lote4.json", ['{"id": 5, "host": "E"}'])
    db.add(IngestedFile(connector_id=conn.id, path=os.path.join(folder, "lote4.json"), status="processing", batch_id="x-0"))
    db.commit()
    run4 = runner.run_connector(db, runner.queue_run(db, conn).id)
    assert run4.status == "success" and run4.rows == 1
    done = {f.path.rsplit("/", 1)[1]: f.status for f in
            db.execute(select(IngestedFile).where(IngestedFile.connector_id == conn.id)).scalars()}
    assert done == {"lote1.json": "done", "lote2.json": "done", "lote3.json": "done", "lote4.json": "done"}

    # carga completa: relê tudo
    run5 = runner.run_connector(db, runner.queue_run(db, conn, full_refresh=True).id)
    assert run5.stats["deteccoes"]["files"] == 4


def test_volume_permissions(db, lake):
    try:
        run_sql(db, ADMIN, "CREATE VOLUME arqc.landing.restrito")
    except Exception:
        pass
    grp = db.execute(select(Group).where(Group.name == "leitores_vol")).scalar() or Group(name="leitores_vol")
    db.add(grp)
    db.commit()
    bia = Principal(user_id=99, username="bia", profile="analyst", group_ids={grp.id}, group_names=["leitores_vol"])
    with pytest.raises(PermissionDenied):
        files.resolve(db, bia, "/Volumes/arqc/landing/restrito/x")
    for q in ["GRANT USE_CATALOG ON CATALOG arqc TO leitores_vol", "GRANT USE_SCHEMA ON SCHEMA arqc.landing TO leitores_vol",
              "GRANT READ_VOLUME ON VOLUME arqc.landing.restrito TO leitores_vol"]:
        run_sql(db, ADMIN, q)
    assert files.resolve(db, bia, "/Volumes/arqc/landing/restrito/x").volume.name == "restrito"
    with pytest.raises(PermissionDenied):
        files.resolve(db, bia, "/Volumes/arqc/landing/restrito/x", write=True)
    with pytest.raises(files.FileError):
        files.resolve(db, ADMIN, "/Volumes/arqc/landing/restrito/../../outro")
    with pytest.raises(PermissionDenied):
        files.resolve(db, ADMIN, "/etc/passwd")
    grants = run_sql(db, ADMIN, "SHOW GRANTS ON VOLUME arqc.landing.restrito").rows
    assert any("READ_VOLUME" in str(r) and "leitores_vol" in str(r) for r in grants), grants
