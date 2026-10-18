from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import sessionmaker

from app.infra.db.models import Base


def build_engine(
    database_url: str, pool_size: int = 5, max_overflow: int = 10, pool_timeout: float = 30.0
) -> Engine:
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
    )


def build_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(engine, expire_on_commit=False)


_SCHEMA_LOCK_ID = 7_420_001


def create_schema(engine: Engine) -> None:
    # The advisory lock serializes concurrent API workers that all try to create the schema at boot.
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _SCHEMA_LOCK_ID})
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(conn)
