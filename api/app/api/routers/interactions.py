from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import AdminKeyDep, list_interactions_uc
from app.api.schemas import InteractionOut
from app.application.use_cases.interactions import ListInteractions
from app.domain.entities import InteractionKind

router = APIRouter(prefix="/v1/interactions", tags=["logs"])


@router.get("", response_model=list[InteractionOut])
def list_interactions(
    key: AdminKeyDep,
    uc: Annotated[ListInteractions, Depends(list_interactions_uc)],
    kind: InteractionKind | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Audit log of chat and moderation calls, newest first. Inputs are stored with personal data redacted."""
    return uc.execute(key.tenant_id, kind, limit, offset)
