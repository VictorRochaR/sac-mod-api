import logging
import math
import re
import time
from collections.abc import Callable

import httpx

from app.domain.entities import LlmConfig
from app.domain.errors import LlmQuotaExceeded, LlmUnavailable

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_MAX_RETRY_WAIT_SECONDS = 10  # a 429 asking for a longer wait is a quota, not a burst limit
_RETRY_DELAY = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')


class OpenAICompatibleClient:
    """Calls `{base_url}/chat/completions`, which Gemini, Groq, OpenRouter and Ollama all expose.

    Free tiers return 429/503 under load, so transient failures are retried with backoff.
    """

    def __init__(
        self,
        timeout: float,
        max_attempts: int = 3,
        backoff_seconds: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # Idle connections are dropped before servers (uvicorn: 5s) close them, so a pooled
        # connection is never reused just as the other side hangs up (RemoteProtocolError).
        self._http = httpx.Client(
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            limits=httpx.Limits(keepalive_expiry=3.0),
        )
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds
        self._sleep = sleep

    def complete(self, config: LlmConfig, messages: list[dict], temperature: float) -> str:
        last_error = "no attempt made"
        for attempt in range(1, self._max_attempts + 1):
            try:
                return self._call(config, messages, temperature)
            except _Transient as exc:
                last_error = str(exc)
                logger.warning("LLM call failed (attempt %d/%d): %s", attempt, self._max_attempts, last_error)
                if attempt < self._max_attempts:
                    self._sleep(self._backoff * 2 ** (attempt - 1))
        raise LlmUnavailable(f"LLM provider unavailable after {self._max_attempts} attempts: {last_error}")

    def _call(self, config: LlmConfig, messages: list[dict], temperature: float) -> str:
        try:
            response = self._http.post(
                f"{config.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {config.api_key}"},
                json={"model": config.model, "messages": messages, "temperature": temperature},
            )
        except httpx.HTTPError as exc:
            raise _Transient(f"{type(exc).__name__}") from exc

        if response.status_code == 429:
            wait = _retry_delay_seconds(response)
            if wait is not None and wait > _MAX_RETRY_WAIT_SECONDS:
                # A daily/monthly quota, not a burst limit: every retry would be refused (and may be billed).
                logger.error("LLM provider quota exhausted, resets in %ds", wait)
                raise LlmQuotaExceeded(wait)
        if response.status_code in _RETRYABLE_STATUS:
            raise _Transient(f"HTTP {response.status_code}")
        if response.status_code >= 400:
            # Bad key, wrong model, malformed request: retrying will not help.
            logger.error("LLM provider rejected the request: HTTP %d", response.status_code)
            raise LlmUnavailable(f"LLM provider returned HTTP {response.status_code}; check the tenant's LLM settings")

        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise _Transient("unexpected response payload") from exc
        if not isinstance(content, str) or not content.strip():
            raise _Transient("empty answer")  # e.g. a provider-side safety filter or a hiccup
        return content


class _Transient(Exception):
    pass


def _retry_delay_seconds(response: httpx.Response) -> int | None:
    """How long the provider says to wait: the Retry-After header, or Gemini's `"retryDelay": "16987s"`."""
    header = response.headers.get("retry-after", "")
    if header.isdigit():
        return int(header)
    match = _RETRY_DELAY.search(response.text)
    return math.ceil(float(match.group(1))) if match else None
