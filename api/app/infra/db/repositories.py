from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domain.entities import ApiKey, Chunk, Document, KeyScope, SearchHit, Tenant
from app.infra.db.models import ApiKeyModel, ChunkModel, DocumentModel, TenantModel


class SqlTenantRepository:
    def __init__(self, session: Session):
        self._session = session

    def add(self, tenant: Tenant) -> None:
        self._session.add(TenantModel(id=tenant.id, name=tenant.name, created_at=tenant.created_at))
        self._session.flush()

    def get(self, tenant_id: UUID) -> Tenant | None:
        row = self._session.get(TenantModel, tenant_id)
        return Tenant(id=row.id, name=row.name, created_at=row.created_at) if row else None


class SqlApiKeyRepository:
    def __init__(self, session: Session):
        self._session = session

    def add(self, key: ApiKey) -> None:
        self._session.add(
            ApiKeyModel(
                id=key.id,
                tenant_id=key.tenant_id,
                name=key.name,
                scope=key.scope.value,
                prefix=key.prefix,
                key_hash=key.key_hash,
                created_at=key.created_at,
                revoked_at=key.revoked_at,
            )
        )
        self._session.flush()

    def get_by_hash(self, key_hash: str) -> ApiKey | None:
        row = self._session.scalar(select(ApiKeyModel).where(ApiKeyModel.key_hash == key_hash))
        return _to_key(row) if row else None

    def get(self, tenant_id: UUID, key_id: UUID) -> ApiKey | None:
        row = self._session.scalar(
            select(ApiKeyModel).where(ApiKeyModel.id == key_id, ApiKeyModel.tenant_id == tenant_id)
        )
        return _to_key(row) if row else None

    def list_for_tenant(self, tenant_id: UUID) -> list[ApiKey]:
        rows = self._session.scalars(
            select(ApiKeyModel).where(ApiKeyModel.tenant_id == tenant_id).order_by(ApiKeyModel.created_at)
        )
        return [_to_key(r) for r in rows]

    def save(self, key: ApiKey) -> None:
        row = self._session.get(ApiKeyModel, key.id)
        row.revoked_at = key.revoked_at
        self._session.flush()


class SqlDocumentRepository:
    def __init__(self, session: Session):
        self._session = session

    def add(self, document: Document) -> None:
        self._session.add(
            DocumentModel(
                id=document.id,
                tenant_id=document.tenant_id,
                filename=document.filename,
                content_type=document.content_type,
                chunk_count=document.chunk_count,
                created_at=document.created_at,
            )
        )
        self._session.flush()

    def get(self, tenant_id: UUID, document_id: UUID) -> Document | None:
        row = self._session.scalar(
            select(DocumentModel).where(DocumentModel.id == document_id, DocumentModel.tenant_id == tenant_id)
        )
        return _to_document(row) if row else None

    def get_by_filename(self, tenant_id: UUID, filename: str) -> Document | None:
        row = self._session.scalar(
            select(DocumentModel).where(DocumentModel.tenant_id == tenant_id, DocumentModel.filename == filename)
        )
        return _to_document(row) if row else None

    def list_for_tenant(self, tenant_id: UUID) -> list[Document]:
        rows = self._session.scalars(
            select(DocumentModel).where(DocumentModel.tenant_id == tenant_id).order_by(DocumentModel.created_at)
        )
        return [_to_document(r) for r in rows]

    def delete(self, document: Document) -> None:
        # Chunks go with the document through ON DELETE CASCADE.
        self._session.execute(delete(DocumentModel).where(DocumentModel.id == document.id))
        self._session.flush()


class SqlChunkRepository:
    def __init__(self, session: Session):
        self._session = session

    def add_many(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        self._session.add_all(
            ChunkModel(
                id=c.id,
                tenant_id=c.tenant_id,
                document_id=c.document_id,
                position=c.position,
                content=c.content,
                embedding=vector,
            )
            for c, vector in zip(chunks, vectors, strict=True)
        )
        self._session.flush()

    def search(self, tenant_id: UUID, vector: list[float], limit: int) -> list[SearchHit]:
        distance = ChunkModel.embedding.cosine_distance(vector)
        rows = self._session.execute(
            select(ChunkModel, DocumentModel.filename, distance)
            .join(DocumentModel, DocumentModel.id == ChunkModel.document_id)
            .where(ChunkModel.tenant_id == tenant_id)
            .order_by(distance)
            .limit(limit)
        )
        return [
            SearchHit(
                chunk=Chunk(
                    id=c.id,
                    tenant_id=c.tenant_id,
                    document_id=c.document_id,
                    position=c.position,
                    content=c.content,
                ),
                filename=filename,
                score=1.0 - float(dist),
            )
            for c, filename, dist in rows
        ]


def _to_key(row: ApiKeyModel) -> ApiKey:
    return ApiKey(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        scope=KeyScope(row.scope),
        prefix=row.prefix,
        key_hash=row.key_hash,
        created_at=row.created_at,
        revoked_at=row.revoked_at,
    )


def _to_document(row: DocumentModel) -> Document:
    return Document(
        id=row.id,
        tenant_id=row.tenant_id,
        filename=row.filename,
        content_type=row.content_type,
        chunk_count=row.chunk_count,
        created_at=row.created_at,
    )
