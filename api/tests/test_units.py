import pytest

from app.application.prompts import parse_classification
from app.domain.errors import RateLimited, ValidationFailed
from app.domain.pii import redact
from app.infra.rate_limit import SlidingWindowLimiter
from app.infra.url_guard import make_url_guard


@pytest.mark.parametrize(
    "text, expected",
    [
        ("CPF 123.456.789-09 ok", "CPF [CPF] ok"),
        ("cnpj 12.345.678/0001-95", "cnpj [CNPJ]"),
        ("fale com joao.silva+loja@mail.com.br", "fale com [EMAIL]"),
        ("ligue (47) 99999-8888 ou +55 47 3333-4444", "ligue [TELEFONE] ou [TELEFONE]"),
        ("cartao 4111 1111 1111 1111", "cartao [CARTAO]"),
        ("pedido 12345 chegou em 3 dias", "pedido 12345 chegou em 3 dias"),
    ],
)
def test_redact(text, expected):
    assert redact(text) == expected


def test_parse_classification_clamps_and_validates():
    ok = parse_classification('{"category": "OK", "confidence": 1.7, "reason": "legal"}')
    assert (ok.category, ok.confidence) == ("ok", 1.0)
    assert parse_classification('{"category": "weird", "confidence": 0.9}').category == "unknown"
    assert parse_classification('{"category": "ok", "confidence": "alto"}').category == "unknown"
    assert parse_classification("sem json").category == "unknown"


def test_rate_limiter_window_slides():
    now = [0.0]
    limiter = SlidingWindowLimiter(2, clock=lambda: now[0])
    limiter.check("k")
    limiter.check("k")
    with pytest.raises(RateLimited) as exc:
        limiter.check("k")
    assert exc.value.retry_after == 60
    now[0] = 61.0
    limiter.check("k")


def test_rate_limiter_disabled_with_zero():
    limiter = SlidingWindowLimiter(0)
    for _ in range(1000):
        limiter.check("k")


def test_chunker_validates_size():
    from app.domain.chunking import chunk_text

    with pytest.raises(ValueError):
        chunk_text("x", size=0, overlap=0)


def test_url_guard_rejects_unresolvable_hosts_when_blocking_private():
    with pytest.raises(ValidationFailed):
        make_url_guard(True)("https://host-que-nao-existe.invalid/v1")


def test_url_guard_scheme_and_private_hosts():
    make_url_guard(False)("http://localhost:11434/v1")  # local Ollama is fine in dev
    with pytest.raises(ValidationFailed):
        make_url_guard(False)("file:///etc/passwd")
    with pytest.raises(ValidationFailed):
        make_url_guard(True)("http://127.0.0.1:11434/v1")
