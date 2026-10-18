from uuid import UUID

from app.application.ports import (
    AnswerCacheRepository,
    ChunkRepository,
    DocumentParser,
    DocumentRepository,
    Embedder,
)
from app.domain.chunking import chunk_text
from app.domain.entities import Chunk, Document
from app.domain.errors import EmptyDocument, NotFound, PayloadTooLarge


class IngestDocument:
    """Parse, chunk, embed and store a catalog file. Re-uploading a filename replaces it."""

    def __init__(
        self,
        documents: DocumentRepository,
        chunks: ChunkRepository,
        parser: DocumentParser,
        embedder: Embedder,
        cache: AnswerCacheRepository,
        chunk_size: int,
        chunk_overlap: int,
        max_bytes: int,
    ):
        self._documents = documents
        self._chunks = chunks
        self._parser = parser
        self._embedder = embedder
        self._cache = cache
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._max_bytes = max_bytes

    def execute(self, tenant_id: UUID, filename: str, content_type: str, data: bytes) -> Document:
        if len(data) > self._max_bytes:
            raise PayloadTooLarge(f"file exceeds {self._max_bytes} bytes")

        pieces = [
            (piece, block)
            for block in self._parser.parse(filename, data)
            for piece in chunk_text(block.text, self._chunk_size, self._chunk_overlap)
        ]
        if not pieces:
            raise EmptyDocument("no text could be extracted from the file")
        vectors = self._embedder.embed([piece for piece, _ in pieces])

        previous = self._documents.get_by_filename(tenant_id, filename)
        if previous is not None:
            self._documents.delete(previous)

        document = Document(
            tenant_id=tenant_id, filename=filename, content_type=content_type, chunk_count=len(pieces)
        )
        self._documents.add(document)
        self._chunks.add_many(
            [
                Chunk(
                    tenant_id=tenant_id,
                    document_id=document.id,
                    position=i,
                    content=text,
                    title=block.title,
                    url=block.url,
                )
                for i, (text, block) in enumerate(pieces)
            ],
            vectors,
        )
        self._cache.clear(tenant_id)  # cached answers may no longer match the catalog
        return document


class ListDocuments:
    def __init__(self, documents: DocumentRepository):
        self._documents = documents

    def execute(self, tenant_id: UUID) -> list[Document]:
        return self._documents.list_for_tenant(tenant_id)


class GetDocument:
    def __init__(self, documents: DocumentRepository):
        self._documents = documents

    def execute(self, tenant_id: UUID, document_id: UUID) -> Document:
        document = self._documents.get(tenant_id, document_id)
        if document is None:
            raise NotFound("document not found")
        return document


class DeleteDocument:
    def __init__(self, documents: DocumentRepository, cache: AnswerCacheRepository):
        self._documents = documents
        self._cache = cache

    def execute(self, tenant_id: UUID, document_id: UUID) -> None:
        document = self._documents.get(tenant_id, document_id)
        if document is None:
            raise NotFound("document not found")
        self._documents.delete(document)
        self._cache.clear(tenant_id)
