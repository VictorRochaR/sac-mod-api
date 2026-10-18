import time
from uuid import UUID

from app.application import prompts
from app.application.ports import (
    InteractionRepository,
    LlmClient,
    LlmConfigRepository,
    ReviewRepository,
    Transaction,
)
from app.application.use_cases.llm import require_llm_config
from app.application.use_cases.moderation import GetModerationStrictness
from app.domain.entities import Interaction, InteractionKind, ModerationStrictness, Review, ReviewStatus
from app.domain.errors import LlmUnavailable, NotFound, ValidationFailed
from app.domain.pii import redact
from app.domain.profanity import find_profanity


class SubmitReview:
    """Classify a review with the LLM. Only clearly-ok reviews are published; everything
    else (violations, low confidence, unparseable verdicts) waits for human review.

    Personal data typed into a review is redacted before anything is stored, so it can
    never reach the public listing, the LLM or the audit log.
    """

    def __init__(
        self,
        reviews: ReviewRepository,
        configs: LlmConfigRepository,
        llm: LlmClient,
        interactions: InteractionRepository,
        transaction: Transaction,
        strictness: GetModerationStrictness,
        approve_threshold: float,
    ):
        self._reviews = reviews
        self._configs = configs
        self._llm = llm
        self._interactions = interactions
        self._transaction = transaction
        self._strictness = strictness
        self._approve_threshold = approve_threshold

    def execute(
        self,
        tenant_id: UUID,
        key_id: UUID,
        text: str,
        product_id: str | None,
        author_name: str | None,
        rating: int | None,
    ) -> Review:
        config = require_llm_config(self._configs, tenant_id)
        started = time.monotonic()
        safe_text = redact(text)
        strictness = self._strictness.execute(tenant_id)

        if strictness is ModerationStrictness.STRICT and find_profanity(safe_text):
            # Deterministic safety net: the LLM is not consistent about profanity, so a known
            # word is held for a human without asking it (also saves the call).
            verdict = prompts.Classification("profanity", 1.0, "linguagem imprópria detectada")
        else:
            self._transaction.release()  # do not hold a DB connection while waiting for the LLM
            try:
                raw = self._llm.complete(config, prompts.moderation_messages(safe_text), temperature=0.0)
            except LlmUnavailable as exc:
                self._log(tenant_id, key_id, safe_text, str(exc), "llm_error", started)
                raise
            verdict = prompts.parse_classification(raw)
        # The model only labels; what each label means for publishing is this tenant's policy.
        approved = (
            verdict.category in strictness.publishable_categories and verdict.confidence >= self._approve_threshold
        )

        review = Review(
            tenant_id=tenant_id,
            text=safe_text,
            status=ReviewStatus.APPROVED if approved else ReviewStatus.PENDING_REVIEW,
            category=verdict.category,
            confidence=verdict.confidence,
            reason=verdict.reason,
            product_id=product_id,
            author_name=author_name,
            rating=rating,
        )
        self._reviews.add(review)
        self._log(
            tenant_id,
            key_id,
            safe_text,
            f"{verdict.category} ({verdict.confidence:.2f}): {verdict.reason}",
            review.status.value,
            started,
        )
        return review

    def _log(self, tenant_id: UUID, key_id: UUID, text: str, output: str, outcome: str, started: float) -> None:
        self._interactions.add(
            Interaction(
                tenant_id=tenant_id,
                key_id=key_id,
                kind=InteractionKind.REVIEW,
                input_text=text,
                output_text=output,
                outcome=outcome,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        )


class ListReviews:
    def __init__(self, reviews: ReviewRepository):
        self._reviews = reviews

    def execute(
        self, tenant_id: UUID, status: ReviewStatus | None, product_id: str | None, limit: int, offset: int
    ) -> list[Review]:
        return self._reviews.list_for_tenant(tenant_id, status, product_id, limit, offset)


class DecideReview:
    def __init__(self, reviews: ReviewRepository):
        self._reviews = reviews

    def execute(self, tenant_id: UUID, review_id: UUID, approve: bool) -> Review:
        review = self._reviews.get(tenant_id, review_id)
        if review is None:
            raise NotFound("review not found")
        if review.status is not ReviewStatus.PENDING_REVIEW:
            raise ValidationFailed("only reviews pending human review can be decided")
        review.status = ReviewStatus.APPROVED if approve else ReviewStatus.REJECTED
        self._reviews.save(review)
        return review
