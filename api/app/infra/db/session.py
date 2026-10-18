from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import sessionmaker

from app.infra.db.models import Base


def build_engine(database_url: str) -> Engine:
    return create_engine(database_url, pool_pre_ping=True)


def build_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(engine, expire_on_commit=False)


_SCHEMA_LOCK_ID = 7_420_001


def create_schema(engine: Engine) -> None:
    # The advisory lock serializes concurrent API workers that all try to create the schema at boot.
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _SCHEMA_LOCK_ID})
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(conn)
