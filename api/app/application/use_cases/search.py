from uuid import UUID

from app.application.ports import ChunkRepository, Embedder
from app.domain.entities import SearchHit


class SearchCatalog:
    """Semantic retrieval over one tenant's catalog; the retrieval half of the RAG pipeline."""

    def __init__(self, chunks: ChunkRepository, embedder: Embedder):
        self._chunks = chunks
        self._embedder = embedder

    def execute(self, tenant_id: UUID, query: str, limit: int) -> list[SearchHit]:
        [vector] = self._embedder.embed([query])
        return self._chunks.search(tenant_id, vector, limit, query)
