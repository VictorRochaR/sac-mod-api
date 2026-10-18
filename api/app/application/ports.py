from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.domain.entities import (
    ApiKey,
    CachedAnswer,
    Chunk,
    Document,
    Interaction,
    InteractionKind,
    LlmConfig,
    ModerationStrictness,
    OutcomeStats,
    Review,
    ReviewStatus,
    SearchHit,
    Tenant,
    TextBlock,
)


class TenantRepository(Protocol):
    def add(self, tenant: Tenant) -> None: ...
    def get(self, tenant_id: UUID) -> Tenant | None: ...
    def delete(self, tenant_id: UUID) -> None:
        """Remove the tenant and, by cascade, every row that belongs to it."""
        ...


class ApiKeyRepository(Protocol):
    def add(self, key: ApiKey) -> None: ...
    def get_by_hash(self, key_hash: str) -> ApiKey | None: ...
    def get(self, tenant_id: UUID, key_id: UUID) -> ApiKey | None: ...
    def list_for_tenant(self, tenant_id: UUID) -> list[ApiKey]: ...
    def save(self, key: ApiKey) -> None: ...


class DocumentRepository(Protocol):
    def add(self, document: Document) -> None: ...
    def get(self, tenant_id: UUID, document_id: UUID) -> Document | None: ...
    def get_by_filename(self, tenant_id: UUID, filename: str) -> Document | None: ...
    def list_for_tenant(self, tenant_id: UUID) -> list[Document]: ...
    def delete(self, document: Document) -> None: ...


class ChunkRepository(Protocol):
    def add_many(self, chunks: list[Chunk], vectors: list[list[float]]) -> None: ...
    def search(
        self, tenant_id: UUID, vector: list[float], limit: int, query_text: str | None = None
    ) -> list[SearchHit]:
        """Best chunks for a query. With `query_text`, semantic and keyword rankings are fused;
        `score` is always the cosine similarity, so relevance thresholds mean the same either way."""
        ...


class LlmConfigRepository(Protocol):
    def get(self, tenant_id: UUID) -> LlmConfig | None: ...
    def save(self, config: LlmConfig) -> None: ...


class ReviewRepository(Protocol):
    def add(self, review: Review) -> None: ...
    def get(self, tenant_id: UUID, review_id: UUID) -> Review | None: ...
    def save(self, review: Review) -> None: ...
    def delete(self, tenant_id: UUID, review_id: UUID) -> bool: ...
    def list_for_tenant(
        self, tenant_id: UUID, status: ReviewStatus | None, product_id: str | None, limit: int, offset: int
    ) -> list[Review]: ...


class ModerationSettingsRepository(Protocol):
    def get(self, tenant_id: UUID) -> ModerationStrictness | None: ...
    def save(self, tenant_id: UUID, strictness: ModerationStrictness) -> None: ...


class InteractionRepository(Protocol):
    def add(self, interaction: Interaction) -> None: ...
    def list_for_tenant(
        self, tenant_id: UUID, kind: InteractionKind | None, limit: int, offset: int
    ) -> list[Interaction]: ...
    def summarize(self, tenant_id: UUID) -> list[OutcomeStats]: ...
    def delete_for_tenant(self, tenant_id: UUID, older_than: datetime | None) -> int:
        """Delete a tenant's entries (all, or only those created before `older_than`); returns the count."""
        ...
    def delete_older_than(self, cutoff: datetime) -> int:
        """Delete entries of every tenant created before `cutoff`; returns the count."""
        ...


class AnswerCacheRepository(Protocol):
    def find_similar(
        self, tenant_id: UUID, vector: list[float], min_similarity: float, max_age_seconds: int, prompt_version: str
    ) -> CachedAnswer | None:
        """Nearest cached answer written by this prompt version; older versions are never served."""
        ...
    def add(self, entry: CachedAnswer, vector: list[float]) -> None: ...
    def clear(self, tenant_id: UUID) -> None: ...
    def delete_older_than(self, cutoff: datetime) -> int: ...


class LlmClient(Protocol):
    def complete(self, config: LlmConfig, messages: list[dict], temperature: float) -> str:
        """Return the assistant text; raise LlmUnavailable on any failure."""
        ...


class Transaction(Protocol):
    def release(self) -> None:
        """Commit pending work and give the database connection back.

        Call it before a slow external call (the LLM) so the request does not hold a
        connection while it waits. Later repository calls simply acquire a new one.
        """
        ...


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class DocumentParser(Protocol):
    def parse(self, filename: str, data: bytes) -> list[TextBlock]:
        """Return the file's text as independent blocks (a table row, a PDF page, a whole text file).

        Blocks are chunked separately, so a chunk never mixes content from two blocks.
        """
        ...
