import os
import tempfile

import pytest

os.environ.setdefault("LAKE_DATABASE_URL", "postgresql+psycopg://lake:lake@localhost:5432/lake_test")
os.environ["LAKE_SPARK_MODE"] = "local"
os.environ["LAKE_TABLE_FORMAT"] = os.getenv("LAKE_TABLE_FORMAT", "parquet")
os.environ["LAKE_ENV"] = "test"
os.environ["LAKE_JWT_SECRET"] = "test-secret"

from sqlalchemy import create_engine, text  # noqa: E402

from lakecore.config import reset_settings  # noqa: E402
from lakecore.db import Base, SessionLocal, get_engine, reset_engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    admin = create_engine("postgresql+psycopg://lake:lake@localhost:5432/lake", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lake_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE lake_test"))
    admin.dispose()
    reset_settings()
    reset_engine()
    from lakecore.bootstrap import init_db
    init_db()
    yield
    reset_engine()


@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


@pytest.fixture(scope="session")
def lake_dir():
    d = tempfile.mkdtemp(prefix="lake-")
    return d


@pytest.fixture()
def local_storage(db, lake_dir):
    """Garante um storage local padrão (para testes que rodam isolados)."""
    from sqlalchemy import select
    from lakecore.models import Storage
    st = db.execute(select(Storage).where(Storage.is_default.is_(True))).scalar()
    if st is None:
        st = Storage(name="local_teste", kind="local", config={"path": lake_dir + "/padrao"}, is_default=True)
        db.add(st)
        db.commit()
    return st
