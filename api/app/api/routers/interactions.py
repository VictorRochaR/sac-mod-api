from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import AdminKeyDep
from app.api.providers import erase_interactions_uc, list_interactions_uc, summarize_interactions_uc
from app.api.schemas import DeletedOut, InteractionOut, OutcomeStatsOut
from app.application.use_cases.interactions import ListInteractions, SummarizeInteractions
from app.application.use_cases.privacy import EraseInteractions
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


@router.delete("", response_model=DeletedOut)
def erase_interactions(
    key: AdminKeyDep,
    uc: Annotated[EraseInteractions, Depends(erase_interactions_uc)],
    older_than_days: Annotated[int | None, Query(ge=0)] = None,
):
    """Deletes the tenant's audit log (all of it, or only entries older than `older_than_days`)."""
    return DeletedOut(deleted=uc.execute(key.tenant_id, older_than_days))


@router.get("/summary", response_model=list[OutcomeStatsOut])
def summarize_interactions(key: AdminKeyDep, uc: Annotated[SummarizeInteractions, Depends(summarize_interactions_uc)]):
    """Counts and mean latency per outcome (answered, cached, handoff, llm_error, approved...).

    `cached` vs `answered` shows how many LLM calls the semantic cache saved.
    """
    return [OutcomeStatsOut(**vars(s)) for s in uc.execute(key.tenant_id)]
