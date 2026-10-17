from datetime import datetime, timezone
from uuid import UUID

from app.application import security
from app.application.ports import ApiKeyRepository, TenantRepository
from app.domain.entities import ApiKey, KeyScope, Tenant
from app.domain.errors import NotFound, Unauthorized


class IssueApiKey:
    def __init__(self, keys: ApiKeyRepository):
        self._keys = keys

    def execute(self, tenant_id: UUID, name: str, scope: KeyScope) -> tuple[ApiKey, str]:
        raw = security.generate_key(scope)
        key = ApiKey(
            tenant_id=tenant_id,
            name=name,
            scope=scope,
            prefix=security.display_prefix(raw),
            key_hash=security.hash_key(raw),
        )
        self._keys.add(key)
        return key, raw


class CreateTenant:
    def __init__(self, tenants: TenantRepository, issue_key: IssueApiKey):
        self._tenants = tenants
        self._issue_key = issue_key

    def execute(self, name: str) -> tuple[Tenant, ApiKey, str]:
        tenant = Tenant(name=name)
        self._tenants.add(tenant)
        key, raw = self._issue_key.execute(tenant.id, "default admin key", KeyScope.ADMIN)
        return tenant, key, raw


class AuthenticateKey:
    def __init__(self, keys: ApiKeyRepository):
        self._keys = keys

    def execute(self, raw_key: str) -> ApiKey:
        key = self._keys.get_by_hash(security.hash_key(raw_key))
        if key is None or not key.is_active:
            raise Unauthorized("invalid or revoked API key")
        return key


class ListApiKeys:
    def __init__(self, keys: ApiKeyRepository):
        self._keys = keys

    def execute(self, tenant_id: UUID) -> list[ApiKey]:
        return self._keys.list_for_tenant(tenant_id)


class RevokeApiKey:
    def __init__(self, keys: ApiKeyRepository):
        self._keys = keys

    def execute(self, tenant_id: UUID, key_id: UUID) -> None:
        key = self._keys.get(tenant_id, key_id)
        if key is None:
            raise NotFound("API key not found")
        key.revoked_at = datetime.now(timezone.utc)
        self._keys.save(key)
