from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.entities import InteractionKind, KeyScope, ModerationStrictness, ReviewStatus


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    scope: KeyScope


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    scope: KeyScope
    prefix: str
    created_at: datetime
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="Shown only once. Store it securely.")


class TenantCreated(BaseModel):
    tenant_id: UUID
    name: str
    admin_key: ApiKeyCreated


class MeOut(BaseModel):
    tenant_id: UUID
    key_id: UUID
    scope: KeyScope


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    content_type: str
    chunk_count: int
    created_at: datetime


class LlmConfigIn(BaseModel):
    base_url: str = Field(min_length=1, max_length=500, examples=["https://generativelanguage.googleapis.com/v1beta/openai"])
    api_key: str = Field(min_length=1, max_length=500)
    model: str = Field(min_length=1, max_length=200, examples=["gemini-flash-latest"])


class LlmConfigOut(BaseModel):
    base_url: str
    model: str
    api_key_hint: str = Field(description="Last characters of the stored key; the full key is never returned.")
    updated_at: datetime


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)


class SourceOut(BaseModel):
    filename: str
    content: str
    score: float
    title: str | None = None
    url: str | None = None


class LinkOut(BaseModel):
    title: str
    url: str


class ChatResponse(BaseModel):
    answer: str
    handoff: bool = Field(description="True when the catalog does not cover the question: route to a human.")
    sources: list[SourceOut]
    links: list[LinkOut] = Field(
        description="Pages of the products the answer names, taken from the catalog's link column. Empty when none."
    )
    cached: bool = Field(description="True when a previous, semantically equivalent answer was reused (no LLM call).")


class PurgeOut(BaseModel):
    interactions_deleted: int
    cache_entries_deleted: int


class DeletedOut(BaseModel):
    deleted: int


class OutcomeStatsOut(BaseModel):
    kind: InteractionKind
    outcome: str
    count: int
    avg_latency_ms: int


class ReviewIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    product_id: str | None = Field(default=None, max_length=200)
    author_name: str | None = Field(default=None, max_length=200)
    rating: int | None = Field(default=None, ge=1, le=5)


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: str | None
    author_name: str | None
    rating: int | None
    text: str
    status: ReviewStatus
    created_at: datetime


class ReviewDetailOut(ReviewOut):
    category: str
    confidence: float
    reason: str


class ModerationSettings(BaseModel):
    strictness: ModerationStrictness = Field(
        description="strict: reviews with profanity wait for a human. lenient: profanity alone does not block publishing."
    )


class ReviewDecision(BaseModel):
    decision: Literal["approve", "reject"]


class InteractionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: InteractionKind
    input_text: str
    output_text: str
    outcome: str
    latency_ms: int
    created_at: datetime


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=4, ge=1, le=20)


class SearchHitOut(BaseModel):
    document_id: UUID
    filename: str
    position: int
    content: str
    score: float
    title: str | None = None
    url: str | None = None
