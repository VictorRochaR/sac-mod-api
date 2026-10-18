import time
from dataclasses import dataclass
from uuid import UUID

from app.application import prompts
from app.application.ports import InteractionRepository, LlmClient, LlmConfigRepository
from app.application.use_cases.llm import require_llm_config
from app.application.use_cases.search import SearchCatalog
from app.domain.entities import Interaction, InteractionKind, SearchHit
from app.domain.errors import LlmUnavailable
from app.domain.pii import redact


@dataclass
class ChatAnswer:
    answer: str
    handoff: bool
    sources: list[SearchHit]


class AnswerQuestion:
    """RAG answer over the tenant's catalog. When the catalog does not cover the question,
    it hands off to a human instead of letting the model improvise."""

    def __init__(
        self,
        search: SearchCatalog,
        configs: LlmConfigRepository,
        llm: LlmClient,
        interactions: InteractionRepository,
        top_k: int,
        min_relevance: float,
        history_limit: int,
    ):
        self._search = search
        self._configs = configs
        self._llm = llm
        self._interactions = interactions
        self._top_k = top_k
        self._min_relevance = min_relevance
        self._history_limit = history_limit

    def execute(self, tenant_id: UUID, key_id: UUID, question: str, history: list[dict]) -> ChatAnswer:
        config = require_llm_config(self._configs, tenant_id)
        started = time.monotonic()
        safe_question = redact(question)

        hits = [h for h in self._search.execute(tenant_id, safe_question, self._top_k) if h.score >= self._min_relevance]
        if hits:
            safe_history = [{"role": m["role"], "content": redact(m["content"])} for m in history[-self._history_limit :]]
            try:
                raw = self._llm.complete(config, prompts.chat_messages(safe_question, hits, safe_history), temperature=0.2)
            except LlmUnavailable as exc:
                self._log(tenant_id, key_id, safe_question, str(exc), "llm_error", started)
                raise
            answer = raw.strip()
        else:
            answer = prompts.NO_ANSWER_MARKER

        handoff = prompts.NO_ANSWER_MARKER in answer
        result = ChatAnswer(
            answer=prompts.HANDOFF_MESSAGE if handoff else answer,
            handoff=handoff,
            sources=[] if handoff else hits,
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
