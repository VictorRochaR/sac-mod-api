import math
import re
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import case, delete, func, literal_column, or_, select
from sqlalchemy.orm import Session

from app.domain.ranking import reciprocal_rank_fusion

from app.domain.entities import (
    ApiKey,
    CachedAnswer,
    Chunk,
    Document,
    Interaction,
    InteractionKind,
    KeyScope,
    LlmConfig,
    ModerationStrictness,
    OutcomeStats,
    Review,
    ReviewStatus,
    SearchHit,
    SourceRef,
    Tenant,
)
from app.infra.crypto import Cipher
from app.infra.db.models import (
    AnswerCacheModel,
    ApiKeyModel,
    ChunkModel,
    DocumentModel,
    InteractionModel,
    LlmConfigModel,
    ModerationSettingsModel,
    ReviewModel,
    TenantModel,
)


class SqlTransaction:
    def __init__(self, session: Session):
        self._session = session

    def release(self) -> None:
        self._session.commit()


class SqlTenantRepository:
    def __init__(self, session: Session):
        self._session = session

    def add(self, tenant: Tenant) -> None:
        self._session.add(TenantModel(id=tenant.id, name=tenant.name, created_at=tenant.created_at))
        self._session.flush()

    def get(self, tenant_id: UUID) -> Tenant | None:
        row = self._session.get(TenantModel, tenant_id)
        return Tenant(id=row.id, name=row.name, created_at=row.created_at) if row else None

    def delete(self, tenant_id: UUID) -> None:
        # Foreign keys are ON DELETE CASCADE, so the database removes every dependent row.
        self._session.execute(delete(TenantModel).where(TenantModel.id == tenant_id))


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
                title=c.title,
                url=c.url,
                embedding=vector,
            )
            for c, vector in zip(chunks, vectors, strict=True)
        )
        self._session.flush()

    def search(
        self, tenant_id: UUID, vector: list[float], limit: int, query_text: str | None = None
    ) -> list[SearchHit]:
        distance = ChunkModel.embedding.cosine_distance(vector)
        base = (
            select(ChunkModel, DocumentModel.filename, distance)
            .join(DocumentModel, DocumentModel.id == ChunkModel.document_id)
            .where(ChunkModel.tenant_id == tenant_id)
        )
        pool = max(limit * 3, 10)
        semantic = self._hits(base.order_by(distance).limit(pool))
        terms = _keyword_terms(query_text) if query_text else []
        if not terms:
            return semantic[:limit]

        keyword = self._keyword_hits(base, tenant_id, terms, pool)
        by_id = {h.chunk.id: h for h in [*semantic, *keyword]}
        fused = reciprocal_rank_fusion([[h.chunk.id for h in semantic], [h.chunk.id for h in keyword]])
        return [by_id[chunk_id] for chunk_id in fused[:limit]]

    def _keyword_hits(self, base, tenant_id: UUID, terms: list[str], pool: int) -> list[SearchHit]:
        """Keyword ranking with Portuguese stemming ("corre" matches "corrida", which a small
        embedding model can miss), weighting each word by how rare it is in this tenant's catalog."""
        document = func.to_tsvector(_PORTUGUESE, ChunkModel.content)
        matches = [document.op("@@")(func.to_tsquery(_PORTUGUESE, term)) for term in terms]
        counts = self._session.execute(
            select(func.count(), *[func.count().filter(m) for m in matches]).where(ChunkModel.tenant_id == tenant_id)
        ).one()
        total, frequencies = counts[0], counts[1:]
        # Inverse document frequency: a word in every chunk ("produto") says little, a rare one says a lot.
        weighted = [(m, math.log(1 + (total - df + 0.5) / (df + 0.5))) for m, df in zip(matches, frequencies) if df]
        if not weighted:
            return []
        score = sum(case((m, w), else_=0.0) for m, w in weighted)
        return self._hits(base.where(or_(*[m for m, _ in weighted])).order_by(score.desc()).limit(pool))

    def _hits(self, statement) -> list[SearchHit]:
        return [
            SearchHit(
                chunk=Chunk(
                    id=c.id,
                    tenant_id=c.tenant_id,
                    document_id=c.document_id,
                    position=c.position,
                    content=c.content,
                    title=c.title,
                    url=c.url,
                ),
                filename=filename,
                score=1.0 - float(dist),
            )
            for c, filename, dist in self._session.execute(statement)
        ]


_PORTUGUESE = literal_column("'portuguese'::regconfig")


def _keyword_terms(text: str) -> list[str]:
    """Distinct words of the question (letters and digits only, so safe for `to_tsquery`), capped."""
    return list(dict.fromkeys(w for w in re.findall(r"\w+", text.lower()) if len(w) > 1))[:12]


class SqlLlmConfigRepository:
    def __init__(self, session: Session, cipher: Cipher):
        self._session = session
        self._cipher = cipher

    def get(self, tenant_id: UUID) -> LlmConfig | None:
        row = self._session.get(LlmConfigModel, tenant_id)
        if row is None:
            return None
        return LlmConfig(
            tenant_id=row.tenant_id,
            base_url=row.base_url,
            api_key=self._cipher.decrypt(row.api_key_encrypted),
            model=row.model,
            updated_at=row.updated_at,
        )

    def save(self, config: LlmConfig) -> None:
        row = self._session.get(LlmConfigModel, config.tenant_id)
        if row is None:
            row = LlmConfigModel(tenant_id=config.tenant_id)
            self._session.add(row)
        row.base_url = config.base_url
        row.api_key_encrypted = self._cipher.encrypt(config.api_key)
        row.model = config.model
        row.updated_at = config.updated_at
        self._session.flush()


class SqlModerationSettingsRepository:
    def __init__(self, session: Session):
        self._session = session

    def get(self, tenant_id: UUID) -> ModerationStrictness | None:
        row = self._session.get(ModerationSettingsModel, tenant_id)
        return ModerationStrictness(row.strictness) if row else None

    def save(self, tenant_id: UUID, strictness: ModerationStrictness) -> None:
        row = self._session.get(ModerationSettingsModel, tenant_id)
        if row is None:
            row = ModerationSettingsModel(tenant_id=tenant_id)
            self._session.add(row)
        row.strictness = strictness.value
        self._session.flush()


class SqlReviewRepository:
    def __init__(self, session: Session):
        self._session = session

    def add(self, review: Review) -> None:
        self._session.add(ReviewModel(**_review_columns(review)))
        self._session.flush()

    def get(self, tenant_id: UUID, review_id: UUID) -> Review | None:
        row = self._session.scalar(
            select(ReviewModel).where(ReviewModel.id == review_id, ReviewModel.tenant_id == tenant_id)
        )
        return _to_review(row) if row else None

    def save(self, review: Review) -> None:
        row = self._session.get(ReviewModel, review.id)
        row.status = review.status.value
        self._session.flush()

    def delete(self, tenant_id: UUID, review_id: UUID) -> bool:
        result = self._session.execute(
            delete(ReviewModel).where(ReviewModel.id == review_id, ReviewModel.tenant_id == tenant_id)
        )
        return result.rowcount > 0

    def list_for_tenant(
        self, tenant_id: UUID, status: ReviewStatus | None, product_id: str | None, limit: int, offset: int
    ) -> list[Review]:
        query = select(ReviewModel).where(ReviewModel.tenant_id == tenant_id)
        if status is not None:
            query = query.where(ReviewModel.status == status.value)
        if product_id is not None:
            query = query.where(ReviewModel.product_id == product_id)
        rows = self._session.scalars(query.order_by(ReviewModel.created_at.desc()).limit(limit).offset(offset))
        return [_to_review(r) for r in rows]


class SqlInteractionRepository:
    def __init__(self, session: Session):
        self._session = session

    def add(self, interaction: Interaction) -> None:
        self._session.add(
            InteractionModel(
                id=interaction.id,
                tenant_id=interaction.tenant_id,
                key_id=interaction.key_id,
                kind=interaction.kind.value,
                input_text=interaction.input_text,
                output_text=interaction.output_text,
                outcome=interaction.outcome,
                latency_ms=interaction.latency_ms,
                created_at=interaction.created_at,
            )
        )
        self._session.flush()

    def delete_for_tenant(self, tenant_id: UUID, older_than: datetime | None) -> int:
        statement = delete(InteractionModel).where(InteractionModel.tenant_id == tenant_id)
        if older_than is not None:
            statement = statement.where(InteractionModel.created_at < older_than)
        return self._session.execute(statement).rowcount

    def delete_older_than(self, cutoff: datetime) -> int:
        return self._session.execute(delete(InteractionModel).where(InteractionModel.created_at < cutoff)).rowcount

    def summarize(self, tenant_id: UUID) -> list[OutcomeStats]:
        rows = self._session.execute(
            select(
                InteractionModel.kind,
                InteractionModel.outcome,
                func.count(),
                func.coalesce(func.avg(InteractionModel.latency_ms), 0),
            )
            .where(InteractionModel.tenant_id == tenant_id)
            .group_by(InteractionModel.kind, InteractionModel.outcome)
            .order_by(InteractionModel.kind, InteractionModel.outcome)
        )
        return [OutcomeStats(InteractionKind(kind), outcome, count, round(avg)) for kind, outcome, count, avg in rows]

    def list_for_tenant(
        self, tenant_id: UUID, kind: InteractionKind | None, limit: int, offset: int
    ) -> list[Interaction]:
        query = select(InteractionModel).where(InteractionModel.tenant_id == tenant_id)
        if kind is not None:
            query = query.where(InteractionModel.kind == kind.value)
        rows = self._session.scalars(
            query.order_by(InteractionModel.created_at.desc()).limit(limit).offset(offset)
        )
        return [
            Interaction(
                id=r.id,
                tenant_id=r.tenant_id,
                key_id=r.key_id,
                kind=InteractionKind(r.kind),
                input_text=r.input_text,
                output_text=r.output_text,
                outcome=r.outcome,
                latency_ms=r.latency_ms,
                created_at=r.created_at,
            )
            for r in rows
        ]


class SqlAnswerCacheRepository:
    def __init__(self, session: Session):
        self._session = session

    def find_similar(
        self, tenant_id: UUID, vector: list[float], min_similarity: float, max_age_seconds: int, prompt_version: str
    ) -> CachedAnswer | None:
        distance = AnswerCacheModel.embedding.cosine_distance(vector)
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_age_seconds)
        row = self._session.execute(
            select(AnswerCacheModel, distance)
            .where(
                AnswerCacheModel.tenant_id == tenant_id,
                AnswerCacheModel.created_at >= cutoff,
                AnswerCacheModel.prompt_version == prompt_version,
            )
            .order_by(distance)
            .limit(1)
        ).first()
        if row is None or 1.0 - float(row[1]) < min_similarity:
            return None
        entry = row[0]
        return CachedAnswer(
            id=entry.id,
            tenant_id=entry.tenant_id,
            question=entry.question,
            answer=entry.answer,
            handoff=entry.handoff,
            sources=[SourceRef(**s) for s in entry.sources],
            prompt_version=entry.prompt_version,
            created_at=entry.created_at,
        )

    def add(self, entry: CachedAnswer, vector: list[float]) -> None:
        self._session.add(
            AnswerCacheModel(
                id=entry.id,
                tenant_id=entry.tenant_id,
                question=entry.question,
                answer=entry.answer,
                handoff=entry.handoff,
                sources=[asdict(s) for s in entry.sources],
                prompt_version=entry.prompt_version,
                embedding=vector,
                created_at=entry.created_at,
            )
        )
        self._session.flush()

    def clear(self, tenant_id: UUID) -> None:
        self._session.execute(delete(AnswerCacheModel).where(AnswerCacheModel.tenant_id == tenant_id))

    def delete_older_than(self, cutoff: datetime) -> int:
        return self._session.execute(delete(AnswerCacheModel).where(AnswerCacheModel.created_at < cutoff)).rowcount


def _review_columns(review: Review) -> dict:
    return {
        "id": review.id,
        "tenant_id": review.tenant_id,
        "product_id": review.product_id,
        "author_name": review.author_name,
        "rating": review.rating,
        "text": review.text,
        "status": review.status.value,
        "category": review.category,
        "confidence": review.confidence,
        "reason": review.reason,
        "created_at": review.created_at,
    }


def _to_review(row: ReviewModel) -> Review:
    return Review(
        id=row.id,
        tenant_id=row.tenant_id,
        product_id=row.product_id,
        author_name=row.author_name,
        rating=row.rating,
        text=row.text,
        status=ReviewStatus(row.status),
        category=row.category,
        confidence=row.confidence,
        reason=row.reason,
        created_at=row.created_at,
    )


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
