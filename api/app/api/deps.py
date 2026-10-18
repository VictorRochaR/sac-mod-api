import secrets
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.application.use_cases.chat import AnswerQuestion, ChatPolicy
from app.application.use_cases.documents import DeleteDocument, GetDocument, IngestDocument, ListDocuments
from app.application.use_cases.interactions import ListInteractions, SummarizeInteractions
from app.application.use_cases.llm import GetLlmConfig, SetLlmConfig
from app.application.use_cases.privacy import DeleteTenant, EraseInteractions, EraseReview, PurgeExpiredData
from app.application.use_cases.reviews import DecideReview, ListReviews, SubmitReview
from app.application.use_cases.search import SearchCatalog
from app.application.use_cases.tenants import (
    AuthenticateKey,
    CreateTenant,
    IssueApiKey,
    ListApiKeys,
    RevokeApiKey,
)
from app.domain.entities import ApiKey, KeyScope
from app.domain.errors import Forbidden, Unauthorized
from app.infra.db.repositories import (
    SqlAnswerCacheRepository,
    SqlApiKeyRepository,
    SqlChunkRepository,
    SqlDocumentRepository,
    SqlInteractionRepository,
    SqlLlmConfigRepository,
    SqlReviewRepository,
    SqlTenantRepository,
)
from app.infra.parsers import FileDocumentParser


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        try:
            yield session
            session.commit()
        except Exception as exc:
            if getattr(exc, "persist_on_error", False):
                session.commit()
            else:
                session.rollback()
            raise


SessionDep = Annotated[Session, Depends(get_session)]


def _bearer(authorization: str | None, x_api_key: str | None) -> str:
    if x_api_key:
        return x_api_key
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    raise Unauthorized("missing API key (use 'Authorization: Bearer <key>' or 'X-API-Key')")


def require_platform(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    supplied = _bearer(authorization, x_api_key)
    if not secrets.compare_digest(supplied, request.app.state.settings.platform_admin_key):
        raise Unauthorized("invalid platform key")


def current_key(
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> ApiKey:
    raw = _bearer(authorization, x_api_key)
    return AuthenticateKey(SqlApiKeyRepository(session)).execute(raw)


def admin_key(key: Annotated[ApiKey, Depends(current_key)]) -> ApiKey:
    if key.scope is not KeyScope.ADMIN:
        raise Forbidden("this endpoint requires an admin API key")
    return key


PlatformDep = Depends(require_platform)
AnyKeyDep = Annotated[ApiKey, Depends(current_key)]
AdminKeyDep = Annotated[ApiKey, Depends(admin_key)]


def create_tenant_uc(session: SessionDep) -> CreateTenant:
    keys = SqlApiKeyRepository(session)
    return CreateTenant(SqlTenantRepository(session), IssueApiKey(keys))


def issue_key_uc(session: SessionDep) -> IssueApiKey:
    return IssueApiKey(SqlApiKeyRepository(session))


def list_keys_uc(session: SessionDep) -> ListApiKeys:
    return ListApiKeys(SqlApiKeyRepository(session))


def revoke_key_uc(session: SessionDep) -> RevokeApiKey:
    return RevokeApiKey(SqlApiKeyRepository(session))


def ingest_uc(request: Request, session: SessionDep) -> IngestDocument:
    settings = request.app.state.settings
    return IngestDocument(
        SqlDocumentRepository(session),
        SqlChunkRepository(session),
        FileDocumentParser(),
        request.app.state.embedder,
        SqlAnswerCacheRepository(session),
        settings.chunk_size,
        settings.chunk_overlap,
        settings.max_upload_bytes,
    )


def list_documents_uc(session: SessionDep) -> ListDocuments:
    return ListDocuments(SqlDocumentRepository(session))


def get_document_uc(session: SessionDep) -> GetDocument:
    return GetDocument(SqlDocumentRepository(session))


def delete_document_uc(session: SessionDep) -> DeleteDocument:
    return DeleteDocument(SqlDocumentRepository(session), SqlAnswerCacheRepository(session))


def search_uc(request: Request, session: SessionDep) -> SearchCatalog:
    return SearchCatalog(SqlChunkRepository(session), request.app.state.embedder)


def _llm_configs(request: Request, session: Session) -> SqlLlmConfigRepository:
    return SqlLlmConfigRepository(session, request.app.state.cipher)


def set_llm_config_uc(request: Request, session: SessionDep) -> SetLlmConfig:
    return SetLlmConfig(
        _llm_configs(request, session), SqlAnswerCacheRepository(session), request.app.state.url_guard
    )


def get_llm_config_uc(request: Request, session: SessionDep) -> GetLlmConfig:
    return GetLlmConfig(_llm_configs(request, session))


def throttled(request: Request, key: AnyKeyDep) -> ApiKey:
    """Authenticate and apply the per-key rate limit; used by endpoints that cost LLM tokens."""
    request.app.state.limiter.check(str(key.id))
    return key


ThrottledKeyDep = Annotated[ApiKey, Depends(throttled)]


def answer_question_uc(request: Request, session: SessionDep) -> AnswerQuestion:
    settings = request.app.state.settings
    return AnswerQuestion(
        SqlChunkRepository(session),
        request.app.state.embedder,
        SqlAnswerCacheRepository(session),
        _llm_configs(request, session),
        request.app.state.llm_client,
        SqlInteractionRepository(session),
        ChatPolicy(
            top_k=settings.chat_top_k,
            min_relevance=settings.chat_min_relevance,
            history_limit=settings.chat_history_limit,
            cache_enabled=settings.semantic_cache_enabled,
            cache_min_similarity=settings.semantic_cache_min_similarity,
            cache_ttl_seconds=settings.semantic_cache_ttl_seconds,
        ),
    )


def submit_review_uc(request: Request, session: SessionDep) -> SubmitReview:
    return SubmitReview(
        SqlReviewRepository(session),
        _llm_configs(request, session),
        request.app.state.llm_client,
        SqlInteractionRepository(session),
        request.app.state.settings.moderation_approve_threshold,
    )


def list_reviews_uc(session: SessionDep) -> ListReviews:
    return ListReviews(SqlReviewRepository(session))


def decide_review_uc(session: SessionDep) -> DecideReview:
    return DecideReview(SqlReviewRepository(session))


def list_interactions_uc(session: SessionDep) -> ListInteractions:
    return ListInteractions(SqlInteractionRepository(session))


def summarize_interactions_uc(session: SessionDep) -> SummarizeInteractions:
    return SummarizeInteractions(SqlInteractionRepository(session))


def erase_review_uc(session: SessionDep) -> EraseReview:
    return EraseReview(SqlReviewRepository(session))


def erase_interactions_uc(session: SessionDep) -> EraseInteractions:
    return EraseInteractions(SqlInteractionRepository(session))


def delete_tenant_uc(session: SessionDep) -> DeleteTenant:
    return DeleteTenant(SqlTenantRepository(session))


def purge_expired_uc(request: Request, session: SessionDep) -> PurgeExpiredData:
    settings = request.app.state.settings
    return PurgeExpiredData(
        SqlInteractionRepository(session),
        SqlAnswerCacheRepository(session),
        settings.interaction_retention_days,
        settings.semantic_cache_ttl_seconds,
    )
