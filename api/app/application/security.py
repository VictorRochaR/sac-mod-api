import hashlib
import secrets

from app.domain.entities import KeyScope

PREFIX_LENGTH = 14


def generate_key(scope: KeyScope) -> str:
    return f"sk_{scope.value}_{secrets.token_urlsafe(32)}"


def hash_key(raw_key: str) -> str:
    # Keys carry 256 bits of entropy, so a fast unsalted hash is enough.
    return hashlib.sha256(raw_key.encode()).hexdigest()


def display_prefix(raw_key: str) -> str:
    return raw_key[:PREFIX_LENGTH]
