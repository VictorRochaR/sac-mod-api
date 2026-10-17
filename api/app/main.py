from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routers import account, catalog, platform
from app.config import Settings
from app.domain import errors
from app.infra.db.session import build_engine, build_session_factory, create_schema
from app.infra.embeddings import FastEmbedEmbedder, HashingEmbedder

STATUS_BY_ERROR: dict[type[errors.DomainError], int] = {
    errors.Unauthorized: 401,
    errors.Forbidden: 403,
    errors.NotFound: 404,
    errors.PayloadTooLarge: 413,
    errors.UnsupportedFormat: 415,
    errors.EmptyDocument: 422,
}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = build_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        create_schema(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="SAC Headless",
        description="API-first, multi-tenant module for RAG customer service and review moderation (PT-BR).",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.embedder = (
        HashingEmbedder(settings.embedding_dim)
        if settings.embedding_backend == "fake"
        else FastEmbedEmbedder(settings.embedding_model)
    )

    @app.exception_handler(errors.DomainError)
    async def domain_error_handler(_: Request, exc: errors.DomainError):
        return JSONResponse({"detail": str(exc)}, status_code=STATUS_BY_ERROR.get(type(exc), 400))

    app.include_router(platform.router)
    app.include_router(account.router)
    app.include_router(catalog.router)

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "ok"}

    return app
