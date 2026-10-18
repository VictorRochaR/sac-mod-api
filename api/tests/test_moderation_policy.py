import pytest

from app.domain.profanity import find_profanity
from tests.test_llm_flows import configure_llm, public_headers, submit, verdict


@pytest.mark.parametrize(
    "text",
    [
        "essa merda quebrou",
        "Que PORRA de produto!",
        "isso é uma bosta",
        "m3rda de entrega",
        "meeerda, não funciona",
        "porrrra, chegou quebrado",
        "vsf, não compro mais",
        "foda-se esse vendedor",
        "Caralho, que demora",
        "filho da puta",
        "são duas merdas",
    ],
)
def test_known_profanity_is_found_even_when_disguised(text):
    assert find_profanity(text)


@pytest.mark.parametrize(
    "text",
    [
        "O computador chegou rápido",
        "Material putrefato? Não, é ótimo",
        "Gostei da cultura da loja e da porta de embalagem",
        "A forma de pagamento foi tranquila, produto de ótima qualidade",
        "chegou em 3 dias, recomendo",
        "preço R$ 189,00 e o frete era grátis",
    ],
)
def test_clean_text_is_not_flagged(text):
    assert find_profanity(text) is None


def set_strictness(client, headers, value):
    return client.put("/v1/moderation", headers=headers, json={"strictness": value})


def test_strict_is_the_default_and_profanity_is_held_without_calling_the_llm(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    assert client.get("/v1/moderation", headers=t["headers"]).json() == {"strictness": "strict"}
    llm.reply = verdict("ok")  # a lenient model would have approved it

    r = submit(client, public_headers(client, t["headers"]), text="essa merda quebrou")

    assert r.status_code == 201 and r.json()["status"] == "pending_review"
    assert llm.calls == []  # the local safety net decided
    held = client.get("/v1/reviews?status=pending_review", headers=t["headers"]).json()[0]
    assert held["category"] == "profanity" and "imprópria" in held["reason"]
    assert client.get("/v1/reviews", headers=public_headers(client, t["headers"])).json() == []


def test_strict_also_holds_profanity_the_word_list_does_not_know(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = verdict("profanity", 0.9)

    r = submit(client, t["headers"], text="produto de bosteira, nunca mais")

    assert r.json()["status"] == "pending_review" and len(llm.calls) == 1


def test_clean_negative_reviews_are_still_published_in_strict_mode(client, llm, make_tenant):
    """Complaining is not a violation: only language is policed."""
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = verdict("ok")

    r = submit(client, t["headers"], text="A mochila rasgou na primeira semana. Muito decepcionado com a qualidade.")

    assert r.json()["status"] == "approved"


def test_lenient_publishes_profanity_but_still_holds_attacks_and_spam(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    assert set_strictness(client, t["headers"], "lenient").json() == {"strictness": "lenient"}

    llm.reply = verdict("profanity", 0.95)
    assert submit(client, t["headers"], text="essa merda quebrou").json()["status"] == "approved"
    assert len(llm.calls) == 1  # no local shortcut in lenient mode

    for label in ("toxic", "harassment", "prejudice", "spam"):
        llm.reply = verdict(label, 0.95)
        assert submit(client, t["headers"], text="texto").json()["status"] == "pending_review", label


def test_changing_strictness_takes_effect_immediately(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = verdict("profanity", 0.95)

    set_strictness(client, t["headers"], "lenient")
    assert submit(client, t["headers"], text="essa merda quebrou").json()["status"] == "approved"
    set_strictness(client, t["headers"], "strict")
    assert submit(client, t["headers"], text="essa merda quebrou").json()["status"] == "pending_review"


def test_moderation_settings_are_admin_only_validated_and_per_tenant(client, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    pub = public_headers(client, a["headers"])

    assert client.get("/v1/moderation", headers=pub).status_code == 403
    assert set_strictness(client, pub, "lenient").status_code == 403
    assert set_strictness(client, a["headers"], "anything-goes").status_code == 422

    set_strictness(client, a["headers"], "lenient")
    assert client.get("/v1/moderation", headers=a["headers"]).json()["strictness"] == "lenient"
    assert client.get("/v1/moderation", headers=b["headers"]).json()["strictness"] == "strict"
