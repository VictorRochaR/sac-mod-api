from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


def _now() -> datetime:
    return datetime.now(timezone.utc)


class KeyScope(str, Enum):
    ADMIN = "admin"
    PUBLIC = "public"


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


@dataclass
class Chunk:
    tenant_id: UUID
    document_id: UUID
    position: int
    content: str
    id: UUID = field(default_factory=uuid4)


@dataclass
class SearchHit:
    chunk: Chunk
    filename: str
    score: float
