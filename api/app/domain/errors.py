class DomainError(Exception):
    """Base for errors the API translates into 4xx responses."""


class NotFound(DomainError):
    pass


class Unauthorized(DomainError):
    pass


class Forbidden(DomainError):
    pass


class UnsupportedFormat(DomainError):
    pass


class EmptyDocument(DomainError):
    pass


class PayloadTooLarge(DomainError):
    pass


class ValidationFailed(DomainError):
    pass


class LlmNotConfigured(DomainError):
    """The tenant has not set up an LLM yet."""


class LlmUnavailable(DomainError):
    """The tenant's LLM endpoint failed or returned something unusable."""

    # The request fails with 502, but the audit-log entry recorded before raising must be kept.
    persist_on_error = True


class RateLimited(DomainError):
    def __init__(self, retry_after: int):
        super().__init__(f"rate limit exceeded, retry in {retry_after}s")
        self.retry_after = retry_after
