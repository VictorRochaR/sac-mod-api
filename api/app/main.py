from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import account, catalog, chat, interactions, llm, platform, reviews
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
    errors.RateLimited: 429,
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
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url="/redoc" if settings.enable_docs else None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.embedder = (
        HashingEmbedder(settings.embedding_dim)
        if settings.embedding_backend == "fake"
        else FastEmbedEmbedder(settings.embedding_model)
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
        headers = {"Retry-After": str(exc.retry_after)} if isinstance(exc, errors.RateLimited) else None
        return JSONResponse({"detail": str(exc)}, status_code=STATUS_BY_ERROR.get(type(exc), 400), headers=headers)

    app.include_router(platform.router)
    app.include_router(account.router)
    app.include_router(catalog.router)
    app.include_router(llm.router)
    app.include_router(chat.router)
    app.include_router(reviews.router)
    app.include_router(interactions.router)

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "ok"}

    return app
