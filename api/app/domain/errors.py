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
