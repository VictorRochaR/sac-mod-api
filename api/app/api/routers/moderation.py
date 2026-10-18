from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import AdminKeyDep
from app.api.providers import get_moderation_uc, set_moderation_uc
from app.api.schemas import ModerationSettings
from app.application.use_cases.moderation import GetModerationStrictness, SetModerationStrictness

router = APIRouter(prefix="/v1/moderation", tags=["reviews"])


@router.get("", response_model=ModerationSettings)
def get_moderation(key: AdminKeyDep, uc: Annotated[GetModerationStrictness, Depends(get_moderation_uc)]):
    return ModerationSettings(strictness=uc.execute(key.tenant_id))


@router.put("", response_model=ModerationSettings)
def set_moderation(
    body: ModerationSettings, key: AdminKeyDep, uc: Annotated[SetModerationStrictness, Depends(set_moderation_uc)]
):
    """How strict review moderation is for this tenant. Spam, threats and insults are always held;
    the setting only decides whether profanity alone (e.g. "essa merda quebrou") is held too."""
    return ModerationSettings(strictness=uc.execute(key.tenant_id, body.strictness))
