from uuid import UUID

from app.application.ports import InteractionRepository
from app.domain.entities import Interaction, InteractionKind, OutcomeStats


class ListInteractions:
    def __init__(self, interactions: InteractionRepository):
        self._interactions = interactions

    def execute(self, tenant_id: UUID, kind: InteractionKind | None, limit: int, offset: int) -> list[Interaction]:
        return self._interactions.list_for_tenant(tenant_id, kind, limit, offset)


class SummarizeInteractions:
    def __init__(self, interactions: InteractionRepository):
        self._interactions = interactions

    def execute(self, tenant_id: UUID) -> list[OutcomeStats]:
        return self._interactions.summarize(tenant_id)
