from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.application.ports import (
    AnswerCacheRepository,
    InteractionRepository,
    ReviewRepository,
    TenantRepository,
)
from app.domain.errors import NotFound


def _days_ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


class EraseReview:
    """Right to erasure for a single review (and the author name stored with it)."""

    def __init__(self, reviews: ReviewRepository):
        self._reviews = reviews

    def execute(self, tenant_id: UUID, review_id: UUID) -> None:
        if not self._reviews.delete(tenant_id, review_id):
            raise NotFound("review not found")


class EraseInteractions:
    """Delete a tenant's audit log, entirely or only entries older than `older_than_days`."""

    def __init__(self, interactions: InteractionRepository):
        self._interactions = interactions

    def execute(self, tenant_id: UUID, older_than_days: int | None) -> int:
        cutoff = _days_ago(older_than_days) if older_than_days is not None else None
        return self._interactions.delete_for_tenant(tenant_id, cutoff)


class DeleteTenant:
    """Offboarding: removes the tenant with its keys, catalog, reviews, logs, cache and LLM settings."""

    def __init__(self, tenants: TenantRepository):
        self._tenants = tenants

    def execute(self, tenant_id: UUID) -> None:
        if self._tenants.get(tenant_id) is None:
            raise NotFound("tenant not found")
        self._tenants.delete(tenant_id)


@dataclass(frozen=True)
class PurgeResult:
    interactions_deleted: int
    cache_entries_deleted: int


class PurgeExpiredData:
    """Retention policy: audit-log entries and cached answers older than their limits are deleted.

    Meant to run on a schedule (cron) through the platform maintenance endpoint.
    """

    def __init__(
        self,
        interactions: InteractionRepository,
        cache: AnswerCacheRepository,
        retention_days: int,
        cache_ttl_seconds: int,
    ):
        self._interactions = interactions
        self._cache = cache
        self._retention_days = retention_days
        self._cache_ttl = timedelta(seconds=cache_ttl_seconds)

    def execute(self) -> PurgeResult:
        return PurgeResult(
            interactions_deleted=self._interactions.delete_older_than(_days_ago(self._retention_days)),
            cache_entries_deleted=self._cache.delete_older_than(datetime.now(timezone.utc) - self._cache_ttl),
        )
