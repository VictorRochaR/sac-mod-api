from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.entities import KeyScope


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


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=4, ge=1, le=20)


class SearchHitOut(BaseModel):
    document_id: UUID
    filename: str
    position: int
    content: str
    score: float
