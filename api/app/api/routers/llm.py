from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import AdminKeyDep
from app.api.providers import get_llm_config_uc, set_llm_config_uc
from app.api.schemas import LlmConfigIn, LlmConfigOut
from app.application.use_cases.llm import GetLlmConfig, SetLlmConfig
from app.domain.entities import LlmConfig

router = APIRouter(prefix="/v1/llm", tags=["llm"])


def _out(config: LlmConfig) -> LlmConfigOut:
    return LlmConfigOut(
        base_url=config.base_url,
        model=config.model,
        api_key_hint=f"…{config.api_key[-4:]}",
        updated_at=config.updated_at,
    )


@router.put("", response_model=LlmConfigOut)
def set_llm(body: LlmConfigIn, key: AdminKeyDep, uc: Annotated[SetLlmConfig, Depends(set_llm_config_uc)]):
    """Any OpenAI-compatible endpoint (Gemini, Groq, OpenRouter, Ollama...). The key is stored encrypted."""
    return _out(uc.execute(key.tenant_id, body.base_url, body.api_key, body.model))


@router.get("", response_model=LlmConfigOut)
def get_llm(key: AdminKeyDep, uc: Annotated[GetLlmConfig, Depends(get_llm_config_uc)]):
    return _out(uc.execute(key.tenant_id))
