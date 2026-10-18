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


class LlmQuotaExceeded(LlmUnavailable):
    """The provider refused the call because the account's quota ran out, and said when it resets.

    Retrying right away is pointless (and, on metered plans, wasteful), so it fails fast.
    """

    def __init__(self, retry_after: int):
        super().__init__(
            f"LLM provider quota exhausted; it should be available again in about {_humanize(retry_after)}. "
            "Wait, upgrade the plan, or switch model/provider with PUT /v1/llm"
        )
        self.retry_after = retry_after


def _humanize(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours:
        return f"{hours}h{minutes:02d}min"
    return f"{minutes}min" if minutes else f"{seconds}s"


class RateLimited(DomainError):
    def __init__(self, retry_after: int):
        super().__init__(f"rate limit exceeded, retry in {retry_after}s")
        self.retry_after = retry_after
