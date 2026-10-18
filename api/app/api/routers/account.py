from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import AdminKeyDep, AnyKeyDep
from app.api.providers import issue_key_uc, list_keys_uc, revoke_key_uc
from app.api.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut, MeOut
from app.application.use_cases.tenants import IssueApiKey, ListApiKeys, RevokeApiKey

router = APIRouter(prefix="/v1", tags=["account"])


@router.get("/me", response_model=MeOut)
def me(key: AnyKeyDep):
    return MeOut(tenant_id=key.tenant_id, key_id=key.id, scope=key.scope)


@router.get("/keys", response_model=list[ApiKeyOut])
def list_keys(key: AdminKeyDep, uc: Annotated[ListApiKeys, Depends(list_keys_uc)]):
    return uc.execute(key.tenant_id)


@router.post("/keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
def create_key(body: ApiKeyCreate, key: AdminKeyDep, uc: Annotated[IssueApiKey, Depends(issue_key_uc)]):
    """Admin keys manage the catalog; public keys are safe to embed in a storefront."""
    created, raw = uc.execute(key.tenant_id, body.name, body.scope)
    return ApiKeyCreated(**ApiKeyOut.model_validate(created).model_dump(), key=raw)


@router.delete("/keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_key(key_id: UUID, key: AdminKeyDep, uc: Annotated[RevokeApiKey, Depends(revoke_key_uc)]):
    uc.execute(key.tenant_id, key_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
