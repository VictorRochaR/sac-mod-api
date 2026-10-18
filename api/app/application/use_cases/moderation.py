from uuid import UUID

from app.application.ports import ModerationSettingsRepository
from app.domain.entities import ModerationStrictness


class GetModerationStrictness:
    def __init__(self, settings: ModerationSettingsRepository, default: ModerationStrictness):
        self._settings = settings
        self._default = default

    def execute(self, tenant_id: UUID) -> ModerationStrictness:
        return self._settings.get(tenant_id) or self._default


class SetModerationStrictness:
    def __init__(self, settings: ModerationSettingsRepository):
        self._settings = settings

    def execute(self, tenant_id: UUID, strictness: ModerationStrictness) -> ModerationStrictness:
        self._settings.save(tenant_id, strictness)
        return strictness
