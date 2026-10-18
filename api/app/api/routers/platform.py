from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import PlatformDep
from app.api.providers import create_tenant_uc, delete_tenant_uc, purge_expired_uc
from app.api.schemas import ApiKeyCreated, ApiKeyOut, PurgeOut, TenantCreate, TenantCreated
from app.application.use_cases.privacy import DeleteTenant, PurgeExpiredData
from app.application.use_cases.tenants import CreateTenant

router = APIRouter(prefix="/platform", tags=["platform"], dependencies=[PlatformDep])


@router.post("/tenants", response_model=TenantCreated, status_code=status.HTTP_201_CREATED)
def create_tenant(body: TenantCreate, uc: Annotated[CreateTenant, Depends(create_tenant_uc)]):
    """Operator-only: provisions a tenant and returns its first admin API key (shown once)."""
    tenant, key, raw = uc.execute(body.name)
    return TenantCreated(
        tenant_id=tenant.id,
        name=tenant.name,
        admin_key=ApiKeyCreated(**ApiKeyOut.model_validate(key).model_dump(), key=raw),
    )


@router.delete("/tenants/{tenant_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tenant(tenant_id: UUID, uc: Annotated[DeleteTenant, Depends(delete_tenant_uc)]):
    """Offboarding: permanently deletes the tenant and all of its data."""
    uc.execute(tenant_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/maintenance/purge", response_model=PurgeOut)
def purge_expired_data(uc: Annotated[PurgeExpiredData, Depends(purge_expired_uc)]):
    """Retention job: deletes audit-log entries older than INTERACTION_RETENTION_DAYS and expired cache.

    Schedule it, e.g. daily with cron.
    """
    return PurgeOut(**vars(uc.execute()))
