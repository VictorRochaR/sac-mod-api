"""Composition root: builds each use case with its concrete repositories and settings.

Routers depend on these factories, never on infrastructure classes directly. Every use
case is returned wrapped in `Committing`, which commits in the thread that ran it; the
wrapper exposes the same `execute` method, so routers use it as the plain use case.
"""

from fastapi import Request
from sqlalchemy.orm import Session

from app.api.deps import SessionDep
from app.api.uow import Committing
from app.application.use_cases.chat import AnswerQuestion, ChatPolicy
from app.application.use_cases.documents import DeleteDocument, GetDocument, IngestDocument, ListDocuments
from app.application.use_cases.interactions import ListInteractions, SummarizeInteractions
from app.application.use_cases.llm import GetLlmConfig, SetLlmConfig
from app.application.use_cases.moderation import GetModerationStrictness, SetModerationStrictness
from app.application.use_cases.privacy import DeleteTenant, EraseInteractions, EraseReview, PurgeExpiredData
from app.application.use_cases.reviews import DecideReview, ListReviews, SubmitReview
from app.application.use_cases.search import SearchCatalog
from app.application.use_cases.tenants import CreateTenant, IssueApiKey, ListApiKeys, RevokeApiKey
from app.domain.entities import ModerationStrictness
from app.infra.db.repositories import (
    SqlAnswerCacheRepository,
    SqlApiKeyRepository,
    SqlChunkRepository,
    SqlDocumentRepository,
    SqlInteractionRepository,
    SqlLlmConfigRepository,
    SqlModerationSettingsRepository,
    SqlReviewRepository,
    SqlTenantRepository,
    SqlTransaction,
)
from app.infra.parsers import FileDocumentParser


def _llm_configs(request: Request, session: Session) -> SqlLlmConfigRepository:
    return SqlLlmConfigRepository(session, request.app.state.cipher)


# ---- tenants and keys ---------------------------------------------------------------------------


def create_tenant_uc(session: SessionDep) -> CreateTenant:
    return Committing(CreateTenant(SqlTenantRepository(session), IssueApiKey(SqlApiKeyRepository(session))), session)


def issue_key_uc(session: SessionDep) -> IssueApiKey:
    return Committing(IssueApiKey(SqlApiKeyRepository(session)), session)


def list_keys_uc(session: SessionDep) -> ListApiKeys:
    return Committing(ListApiKeys(SqlApiKeyRepository(session)), session)


def revoke_key_uc(session: SessionDep) -> RevokeApiKey:
    return Committing(RevokeApiKey(SqlApiKeyRepository(session)), session)


# ---- catalog ------------------------------------------------------------------------------------


def ingest_uc(request: Request, session: SessionDep) -> IngestDocument:
    settings = request.app.state.settings
    return Committing(
        IngestDocument(
            SqlDocumentRepository(session),
            SqlChunkRepository(session),
            FileDocumentParser(),
            request.app.state.embedder,
            SqlAnswerCacheRepository(session),
            settings.chunk_size,
            settings.chunk_overlap,
            settings.max_upload_bytes,
        ),
        session,
    )


def list_documents_uc(session: SessionDep) -> ListDocuments:
    return Committing(ListDocuments(SqlDocumentRepository(session)), session)


def get_document_uc(session: SessionDep) -> GetDocument:
    return Committing(GetDocument(SqlDocumentRepository(session)), session)


def delete_document_uc(session: SessionDep) -> DeleteDocument:
    return Committing(DeleteDocument(SqlDocumentRepository(session), SqlAnswerCacheRepository(session)), session)


def search_uc(request: Request, session: SessionDep) -> SearchCatalog:
    return Committing(SearchCatalog(SqlChunkRepository(session), request.app.state.embedder), session)


# ---- LLM, chat and moderation -------------------------------------------------------------------


def set_llm_config_uc(request: Request, session: SessionDep) -> SetLlmConfig:
    return Committing(
        SetLlmConfig(_llm_configs(request, session), SqlAnswerCacheRepository(session), request.app.state.url_guard),
        session,
    )


def get_llm_config_uc(request: Request, session: SessionDep) -> GetLlmConfig:
    return Committing(GetLlmConfig(_llm_configs(request, session)), session)


def answer_question_uc(request: Request, session: SessionDep) -> AnswerQuestion:
    settings = request.app.state.settings
    return Committing(
        AnswerQuestion(
            SqlChunkRepository(session),
            request.app.state.embedder,
            SqlAnswerCacheRepository(session),
            _llm_configs(request, session),
            request.app.state.llm_client,
            SqlInteractionRepository(session),
            SqlTransaction(session),
            ChatPolicy(
                top_k=settings.chat_top_k,
                min_relevance=settings.chat_min_relevance,
                history_limit=settings.chat_history_limit,
                cache_enabled=settings.semantic_cache_enabled,
                cache_min_similarity=settings.semantic_cache_min_similarity,
                cache_ttl_seconds=settings.semantic_cache_ttl_seconds,
            ),
        ),
        session,
    )


def _strictness(request: Request, session: Session) -> GetModerationStrictness:
    default = ModerationStrictness(request.app.state.settings.moderation_default_strictness)
    return GetModerationStrictness(SqlModerationSettingsRepository(session), default)


def get_moderation_uc(request: Request, session: SessionDep) -> GetModerationStrictness:
    return Committing(_strictness(request, session), session)


def set_moderation_uc(session: SessionDep) -> SetModerationStrictness:
    return Committing(SetModerationStrictness(SqlModerationSettingsRepository(session)), session)


def submit_review_uc(request: Request, session: SessionDep) -> SubmitReview:
    return Committing(
        SubmitReview(
            SqlReviewRepository(session),
            _llm_configs(request, session),
            request.app.state.llm_client,
            SqlInteractionRepository(session),
            SqlTransaction(session),
            _strictness(request, session),
            request.app.state.settings.moderation_approve_threshold,
        ),
        session,
    )


def list_reviews_uc(session: SessionDep) -> ListReviews:
    return Committing(ListReviews(SqlReviewRepository(session)), session)


def decide_review_uc(session: SessionDep) -> DecideReview:
    return Committing(DecideReview(SqlReviewRepository(session)), session)


# ---- logs and privacy ---------------------------------------------------------------------------


def list_interactions_uc(session: SessionDep) -> ListInteractions:
    return Committing(ListInteractions(SqlInteractionRepository(session)), session)


def summarize_interactions_uc(session: SessionDep) -> SummarizeInteractions:
    return Committing(SummarizeInteractions(SqlInteractionRepository(session)), session)


def erase_review_uc(session: SessionDep) -> EraseReview:
    return Committing(EraseReview(SqlReviewRepository(session)), session)


def erase_interactions_uc(session: SessionDep) -> EraseInteractions:
    return Committing(EraseInteractions(SqlInteractionRepository(session)), session)


def delete_tenant_uc(session: SessionDep) -> DeleteTenant:
    return Committing(DeleteTenant(SqlTenantRepository(session)), session)


def purge_expired_uc(request: Request, session: SessionDep) -> PurgeExpiredData:
    settings = request.app.state.settings
    return Committing(
        PurgeExpiredData(
            SqlInteractionRepository(session),
            SqlAnswerCacheRepository(session),
            settings.interaction_retention_days,
            settings.semantic_cache_ttl_seconds,
        ),
        session,
    )
