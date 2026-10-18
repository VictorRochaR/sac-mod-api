from tests.test_llm_flows import LLM_BODY, configure_llm, public_headers, upload_catalog

QUESTION = "qual o preco da mochila urbana?"


def ask(client, headers, question=QUESTION, history=None):
    r = client.post("/v1/chat", headers=headers, json={"question": question, "history": history or []})
    assert r.status_code == 200, r.text
    return r.json()


def setup(client, llm, make_tenant, name="Loja"):
    t = make_tenant(name)
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.reply = "A Mochila Urbana custa R$ 189,00."
    return t


def test_repeated_question_is_served_from_cache_without_calling_the_llm(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)

    first = ask(client, t["headers"])
    second = ask(client, t["headers"])

    assert first["cached"] is False and second["cached"] is True
    assert second["answer"] == first["answer"]
    assert second["sources"] == first["sources"] and second["sources"]
    assert len(llm.calls) == 1


def test_similar_phrasing_hits_the_cache_unrelated_question_does_not(client, llm, settings, make_tenant):
    t = setup(client, llm, make_tenant)
    client.app.state.settings = settings.model_copy(update={"semantic_cache_min_similarity": 0.75})

    ask(client, t["headers"], "preco da mochila urbana?")
    similar = ask(client, t["headers"], "qual o preco da mochila urbana?")
    other = ask(client, t["headers"], "garrafa termica mantem gelado?")

    assert similar["cached"] is True
    assert other["cached"] is False
    assert len(llm.calls) == 2


def test_strict_threshold_requires_near_identical_questions(client, llm, settings, make_tenant):
    t = setup(client, llm, make_tenant)
    client.app.state.settings = settings.model_copy(update={"semantic_cache_min_similarity": 0.99})

    ask(client, t["headers"], "preco da mochila urbana?")
    assert ask(client, t["headers"], "qual o preco da mochila urbana?")["cached"] is False


def test_conversations_with_history_bypass_the_cache(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)
    history = [{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá!"}]

    ask(client, t["headers"], history=history)
    again = ask(client, t["headers"], history=history)
    standalone = ask(client, t["headers"])  # the follow-up answers were never stored

    assert again["cached"] is False and standalone["cached"] is False
    assert len(llm.calls) == 3


def test_handoff_answers_are_cached_too(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)
    llm.reply = "SEM_RESPOSTA"

    first = ask(client, t["headers"])
    second = ask(client, t["headers"])

    assert first["handoff"] and second["handoff"] and second["cached"] and second["sources"] == []
    assert len(llm.calls) == 1


def test_cache_is_cleared_when_the_catalog_or_llm_changes(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)

    ask(client, t["headers"])
    upload_catalog(client, t["headers"])  # re-upload replaces the document
    assert ask(client, t["headers"])["cached"] is False

    doc_id = client.get("/v1/documents", headers=t["headers"]).json()[0]["id"]
    assert ask(client, t["headers"])["cached"] is True
    client.delete(f"/v1/documents/{doc_id}", headers=t["headers"])
    upload_catalog(client, t["headers"])
    ask(client, t["headers"])
    assert ask(client, t["headers"])["cached"] is True

    client.put("/v1/llm", headers=t["headers"], json={**LLM_BODY, "model": "outro-modelo"})
    assert ask(client, t["headers"])["cached"] is False


def test_cache_never_crosses_tenants(client, llm, make_tenant):
    a = setup(client, llm, make_tenant, "A")
    b = setup(client, llm, make_tenant, "B")

    ask(client, a["headers"])
    assert ask(client, b["headers"])["cached"] is False
    assert len(llm.calls) == 2


def test_expired_entries_are_ignored(client, llm, settings, make_tenant):
    t = setup(client, llm, make_tenant)
    ask(client, t["headers"])
    client.app.state.settings = settings.model_copy(update={"semantic_cache_ttl_seconds": -1})

    assert ask(client, t["headers"])["cached"] is False


def test_cache_can_be_disabled(client, llm, settings, make_tenant):
    t = setup(client, llm, make_tenant)
    client.app.state.settings = settings.model_copy(update={"semantic_cache_enabled": False})

    ask(client, t["headers"])
    assert ask(client, t["headers"])["cached"] is False
    assert len(llm.calls) == 2


def test_empty_catalog_handoff_is_not_cached(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])

    assert ask(client, t["headers"])["cached"] is False
    upload_catalog(client, t["headers"])
    llm.reply = "R$ 189,00"
    assert ask(client, t["headers"])["handoff"] is False


def test_summary_shows_how_many_llm_calls_the_cache_saved(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)
    for _ in range(4):
        ask(client, t["headers"])
    pub = public_headers(client, t["headers"])
    assert client.get("/v1/interactions/summary", headers=pub).status_code == 403

    summary = {(s["kind"], s["outcome"]): s for s in client.get("/v1/interactions/summary", headers=t["headers"]).json()}
    assert summary[("chat", "answered")]["count"] == 1
    assert summary[("chat", "cached")]["count"] == 3
    assert summary[("chat", "cached")]["avg_latency_ms"] >= 0
