from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


def _now() -> datetime:
    return datetime.now(timezone.utc)


class KeyScope(str, Enum):
    ADMIN = "admin"
    PUBLIC = "public"


class ReviewStatus(str, Enum):
    APPROVED = "approved"
    PENDING_REVIEW = "pending_review"
    REJECTED = "rejected"


class ModerationStrictness(str, Enum):
    """What happens to a review that contains profanity but attacks nobody."""

    STRICT = "strict"  # held for human review
    LENIENT = "lenient"  # published

    @property
    def publishable_categories(self) -> frozenset[str]:
        return frozenset({"ok"}) if self is ModerationStrictness.STRICT else frozenset({"ok", "profanity"})


class InteractionKind(str, Enum):
    CHAT = "chat"
    REVIEW = "review"


@dataclass
class Tenant:
    name: str
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)


@dataclass
class ApiKey:
    tenant_id: UUID
    name: str
    scope: KeyScope
    prefix: str
    key_hash: str
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)
    revoked_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None


@dataclass
class Document:
    tenant_id: UUID
    filename: str
    content_type: str
    chunk_count: int = 0
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)


@dataclass(frozen=True)
class TextBlock:
    """An independent piece of a catalog file (a table row, a PDF page, a whole text).

    `title` and `url` come from the row's name and link columns, when the file has them.
    """

    text: str
    title: str | None = None
    url: str | None = None


@dataclass
class Chunk:
    tenant_id: UUID
    document_id: UUID
    position: int
    content: str
    title: str | None = None
    url: str | None = None
    id: UUID = field(default_factory=uuid4)


@dataclass
class SearchHit:
    chunk: Chunk
    filename: str
    score: float


@dataclass(frozen=True)
class OutcomeStats:
    kind: InteractionKind
    outcome: str
    count: int
    avg_latency_ms: int


@dataclass(frozen=True)
class SourceRef:
    """A catalog excerpt an answer was grounded on."""

    filename: str
    content: str
    score: float
    title: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class ProductLink:
    title: str
    url: str


@dataclass
class CachedAnswer:
    tenant_id: UUID
    question: str
    answer: str
    handoff: bool
    sources: list[SourceRef]
    prompt_version: str = ""
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)


@dataclass
class LlmConfig:
    """Any OpenAI-compatible endpoint: Gemini, Groq, OpenRouter, Ollama, ..."""

    tenant_id: UUID
    base_url: str
    api_key: str
    model: str
    updated_at: datetime = field(default_factory=_now)


@dataclass
class Review:
    tenant_id: UUID
    text: str
    status: ReviewStatus
    category: str
    confidence: float
    reason: str
    product_id: str | None = None
    author_name: str | None = None
    rating: int | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)


@dataclass
class Interaction:
    """Audit log entry. `input_text` is stored already redacted of personal data."""

    tenant_id: UUID
    key_id: UUID
    kind: InteractionKind
    input_text: str
    output_text: str
    outcome: str
    latency_ms: int
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=_now)
