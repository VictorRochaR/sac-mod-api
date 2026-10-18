from collections.abc import Callable
from datetime import datetime, timezone
from uuid import UUID

from app.application.ports import AnswerCacheRepository, LlmConfigRepository
from app.domain.entities import LlmConfig
from app.domain.errors import LlmNotConfigured, NotFound


class SetLlmConfig:
    def __init__(
        self, configs: LlmConfigRepository, cache: AnswerCacheRepository, url_guard: Callable[[str], None]
    ):
        self._configs = configs
        self._cache = cache
        self._url_guard = url_guard

    def execute(self, tenant_id: UUID, base_url: str, api_key: str, model: str) -> LlmConfig:
        base_url = base_url.rstrip("/")
        self._url_guard(base_url)
        config = LlmConfig(
            tenant_id=tenant_id, base_url=base_url, api_key=api_key, model=model,
            updated_at=datetime.now(timezone.utc),
        )
        self._configs.save(config)
        self._cache.clear(tenant_id)  # answers were produced by the previous model
        return config


class GetLlmConfig:
    def __init__(self, configs: LlmConfigRepository):
        self._configs = configs

    def execute(self, tenant_id: UUID) -> LlmConfig:
        config = self._configs.get(tenant_id)
        if config is None:
            raise NotFound("no LLM configured for this tenant")
        return config


def require_llm_config(configs: LlmConfigRepository, tenant_id: UUID) -> LlmConfig:
    config = configs.get(tenant_id)
    if config is None:
        raise LlmNotConfigured("configure an LLM first with PUT /v1/llm")
    return config
