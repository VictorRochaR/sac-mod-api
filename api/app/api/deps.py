"""Request-scoped plumbing: database session, authentication, authorization and throttling."""

import secrets
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.application.use_cases.tenants import AuthenticateKey
from app.domain.entities import ApiKey, KeyScope
from app.domain.errors import Forbidden, Unauthorized
from app.infra.db.repositories import SqlApiKeyRepository


def get_session(request: Request) -> Iterator[Session]:
    """One session per request. Writes are committed by `Committing` around each use case."""
    with request.app.state.session_factory() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def _bearer(authorization: str | None, x_api_key: str | None) -> str:
    if x_api_key:
        return x_api_key
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    raise Unauthorized("missing API key (use 'Authorization: Bearer <key>' or 'X-API-Key')")


def require_platform(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    supplied = _bearer(authorization, x_api_key)
    if not secrets.compare_digest(supplied, request.app.state.settings.platform_admin_key):
        raise Unauthorized("invalid platform key")


def current_key(
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> ApiKey:
    raw = _bearer(authorization, x_api_key)
    try:
        return AuthenticateKey(SqlApiKeyRepository(session)).execute(raw)
    finally:
        session.rollback()  # read-only: free the connection now, the endpoint runs in another thread job


def admin_key(key: Annotated[ApiKey, Depends(current_key)]) -> ApiKey:
    if key.scope is not KeyScope.ADMIN:
        raise Forbidden("this endpoint requires an admin API key")
    return key


def throttled(request: Request, key: Annotated[ApiKey, Depends(current_key)]) -> ApiKey:
    """Authenticate and apply the per-key rate limit; used by endpoints that cost LLM tokens."""
    request.app.state.limiter.check(str(key.id))
    return key


PlatformDep = Depends(require_platform)
AnyKeyDep = Annotated[ApiKey, Depends(current_key)]
AdminKeyDep = Annotated[ApiKey, Depends(admin_key)]
ThrottledKeyDep = Annotated[ApiKey, Depends(throttled)]
