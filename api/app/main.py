from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.api.routers import account, catalog, chat, interactions, llm, moderation, platform, reviews
from app.config import Settings
from app.domain import errors
from app.infra.crypto import Cipher
from app.infra.db.session import build_engine, build_session_factory, create_schema
from app.infra.embeddings import FastEmbedEmbedder, HashingEmbedder
from app.infra.llm_client import OpenAICompatibleClient
from app.infra.rate_limit import SlidingWindowLimiter
from app.infra.url_guard import make_url_guard

STATUS_BY_ERROR: dict[type[errors.DomainError], int] = {
    errors.Unauthorized: 401,
    errors.Forbidden: 403,
    errors.NotFound: 404,
    errors.PayloadTooLarge: 413,
    errors.UnsupportedFormat: 415,
    errors.EmptyDocument: 422,
    errors.ValidationFailed: 422,
    errors.LlmNotConfigured: 409,
    errors.LlmUnavailable: 502,
    errors.LlmQuotaExceeded: 503,
    errors.RateLimited: 429,
}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = build_engine(
        settings.database_url,
        pool_size=settings.worker_concurrency,
        max_overflow=0,
        pool_timeout=settings.db_pool_timeout_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Endpoints are sync and run in this thread pool; capping it at the DB pool size means a
        # request thread can always get a connection. Extra requests wait cheaply in the event loop.
        anyio.to_thread.current_default_thread_limiter().total_tokens = settings.worker_concurrency
        create_schema(engine)
        warm_up = getattr(app.state.embedder, "warm_up", None)
        if warm_up is not None:
            warm_up()  # load the embedding model before taking traffic
        yield
        engine.dispose()

    app = FastAPI(
        title="SAC Headless",
        description="API-first, multi-tenant module for RAG customer service and review moderation (PT-BR).",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url="/redoc" if settings.enable_docs else None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.embedder = (
        HashingEmbedder(settings.embedding_dim)
        if settings.embedding_backend == "fake"
        else FastEmbedEmbedder(settings.embedding_model, settings.embedding_threads)
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "X-API-Key", "Content-Type"],
        )

    app.state.cipher = Cipher(settings.secrets_key)
    app.state.url_guard = make_url_guard(settings.block_private_llm_hosts)
    app.state.llm_client = OpenAICompatibleClient(settings.llm_timeout_seconds)
    app.state.limiter = SlidingWindowLimiter(settings.rate_limit_per_minute)

    @app.exception_handler(errors.DomainError)
    async def domain_error_handler(_: Request, exc: errors.DomainError):
        retry_after = getattr(exc, "retry_after", None)
        headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
        return JSONResponse({"detail": str(exc)}, status_code=STATUS_BY_ERROR.get(type(exc), 400), headers=headers)

    @app.exception_handler(PoolTimeout)
    async def overloaded_handler(_: Request, __: PoolTimeout):
        # Every database connection is busy: shed load explicitly instead of failing with a 500.
        return JSONResponse(
            {"detail": "server is busy, retry shortly"}, status_code=503, headers={"Retry-After": "1"}
        )

    app.include_router(platform.router)
    app.include_router(account.router)
    app.include_router(catalog.router)
    app.include_router(llm.router)
    app.include_router(chat.router)
    app.include_router(reviews.router)
    app.include_router(moderation.router)
    app.include_router(interactions.router)

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "healthy"}

    return app
