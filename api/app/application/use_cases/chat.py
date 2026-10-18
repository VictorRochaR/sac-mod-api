import time
from dataclasses import dataclass, field
from uuid import UUID

from app.application import prompts
from app.application.ports import (
    AnswerCacheRepository,
    ChunkRepository,
    Embedder,
    InteractionRepository,
    LlmClient,
    LlmConfigRepository,
    Transaction,
)
from app.application.use_cases.llm import require_llm_config
from app.domain.entities import CachedAnswer, Interaction, InteractionKind, ProductLink, SourceRef
from app.domain.errors import LlmUnavailable
from app.domain.links import recommended_links
from app.domain.pii import redact


@dataclass
class ChatAnswer:
    answer: str
    handoff: bool
    sources: list[SourceRef]
    cached: bool = False
    links: list[ProductLink] = field(default_factory=list)


@dataclass(frozen=True)
class ChatPolicy:
    top_k: int
    min_relevance: float
    history_limit: int
    cache_enabled: bool
    cache_min_similarity: float
    cache_ttl_seconds: int


class AnswerQuestion:
    """RAG answer over the tenant's catalog.

    Cost and safety guards, in order: a semantically equivalent earlier answer is reused
    without calling the LLM; a question the catalog cannot support is handed to a human
    without calling the LLM; otherwise the LLM answers from the retrieved context only.
    """

    def __init__(
        self,
        chunks: ChunkRepository,
        embedder: Embedder,
        cache: AnswerCacheRepository,
        configs: LlmConfigRepository,
        llm: LlmClient,
        interactions: InteractionRepository,
        transaction: Transaction,
        policy: ChatPolicy,
    ):
        self._chunks = chunks
        self._embedder = embedder
        self._cache = cache
        self._configs = configs
        self._llm = llm
        self._interactions = interactions
        self._transaction = transaction
        self._policy = policy

    def execute(self, tenant_id: UUID, key_id: UUID, question: str, history: list[dict]) -> ChatAnswer:
        config = require_llm_config(self._configs, tenant_id)
        started = time.monotonic()
        policy = self._policy
        safe_question = redact(question)
        safe_history = [{"role": m["role"], "content": redact(m["content"])} for m in history[-policy.history_limit :]]
        # "E pra viajar?" or "Mas deve servir?" mean nothing alone: search with the person's previous
        # questions too (with no history this is just the question, which is also what the cache keys on).
        previous = [m["content"] for m in safe_history if m["role"] == "user"][-2:]
        retrieval_text = " ".join([*previous, safe_question])
        [vector] = self._embedder.embed([retrieval_text])

        # Follow-up turns depend on the conversation, so only stand-alone questions are cacheable.
        cacheable = policy.cache_enabled and not history
        if cacheable:
            hit = self._cache.find_similar(
                tenant_id, vector, policy.cache_min_similarity, policy.cache_ttl_seconds, prompts.CHAT_PROMPT_VERSION
            )
            if hit is not None:
                result = ChatAnswer(
                    hit.answer, hit.handoff, hit.sources, cached=True, links=recommended_links(hit.answer, hit.sources)
                )
                self._log(tenant_id, key_id, safe_question, result.answer, "cached", started)
                return result

        retrieved = self._chunks.search(tenant_id, vector, policy.top_k, retrieval_text)
        hits = [h for h in retrieved if h.score >= policy.min_relevance]
        called_llm = bool(hits)
        if hits:
            self._transaction.release()  # do not hold a DB connection while waiting for the LLM
            try:
                raw = self._llm.complete(config, prompts.chat_messages(safe_question, hits, safe_history), temperature=0.2)
            except LlmUnavailable as exc:
                self._log(tenant_id, key_id, safe_question, str(exc), "llm_error", started)
                raise
            answer = raw.strip()
        else:
            answer = prompts.NO_ANSWER_MARKER

        handoff = prompts.NO_ANSWER_MARKER in answer
        sources = [] if handoff else [SourceRef(h.filename, h.chunk.content, h.score, h.chunk.title, h.chunk.url) for h in hits]
        result = ChatAnswer(
            answer=prompts.HANDOFF_MESSAGE if handoff else answer,
            handoff=handoff,
            sources=sources,
            links=recommended_links(answer, sources),
        )
        # Only answers that cost an LLM call are worth caching; an empty-catalog handoff is free.
        if cacheable and called_llm:
            self._cache.add(
                CachedAnswer(
                    tenant_id, safe_question, result.answer, result.handoff, result.sources, prompts.CHAT_PROMPT_VERSION
                ),
                vector,
            )
        self._log(tenant_id, key_id, safe_question, result.answer, "handoff" if handoff else "answered", started)
        return result

    def _log(self, tenant_id: UUID, key_id: UUID, question: str, output: str, outcome: str, started: float) -> None:
        self._interactions.add(
            Interaction(
                tenant_id=tenant_id,
                key_id=key_id,
                kind=InteractionKind.CHAT,
                input_text=question,
                output_text=output,
                outcome=outcome,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        )
