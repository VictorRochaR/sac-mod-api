import os

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.config import Settings
from app.infra.db.models import Base
from app.infra.db.session import build_engine
from app.main import create_app

PLATFORM_KEY = "test-platform-key"
TEST_DB = "sac_test"


def _database_url() -> str:
    admin_url = make_url(os.environ.get("DATABASE_URL", "postgresql+psycopg://sac:sac@db:5432/sac"))
    with psycopg.connect(
        host=admin_url.host,
        port=admin_url.port,
        user=admin_url.username,
        password=admin_url.password,
        dbname=admin_url.database,
        autocommit=True,
    ) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,)).fetchone():
            conn.execute(f"CREATE DATABASE {TEST_DB}")
    return admin_url.set(database=TEST_DB).render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        database_url=_database_url(),
        platform_admin_key=PLATFORM_KEY,
        embedding_backend="fake",
        chunk_size=300,
        chunk_overlap=30,
        max_upload_bytes=50_000,
    )


@pytest.fixture
def client(settings):
    engine = build_engine(settings.database_url)
    Base.metadata.drop_all(engine)  # fresh schema per test
    engine.dispose()
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def make_tenant(client):
    def _make(name: str = "Loja") -> dict:
        r = client.post(
            "/platform/tenants", json={"name": name}, headers={"Authorization": f"Bearer {PLATFORM_KEY}"}
        )
        assert r.status_code == 201, r.text
        body = r.json()
        return {"id": body["tenant_id"], "headers": {"Authorization": f"Bearer {body['admin_key']['key']}"}}

    return _make
