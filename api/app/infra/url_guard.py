import ipaddress
import socket
from urllib.parse import urlparse

from app.domain.errors import ValidationFailed


def make_url_guard(block_private_hosts: bool):
    """Validate a tenant-supplied LLM base URL.

    The server will call this URL, so in a hosted deployment private/loopback targets
    (SSRF) should be blocked. Leave `block_private_hosts` off to allow a local Ollama.
    """

    def guard(url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValidationFailed("base_url must be an http(s) URL")
        if not block_private_hosts:
            return
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
        except socket.gaierror as exc:
            raise ValidationFailed("base_url host could not be resolved") from exc
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise ValidationFailed("base_url must not point to a private network address")

    return guard
