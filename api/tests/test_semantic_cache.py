from sqlalchemy import text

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


def test_changing_the_prompt_version_invalidates_cached_answers(client, llm, make_tenant, monkeypatch):
    """A wrong answer produced by an old prompt must not outlive the fix for the cache TTL."""
    from app.application import prompts

    t = setup(client, llm, make_tenant)
    llm.reply = "SEM_RESPOSTA"  # what a too-strict prompt used to produce
    assert ask(client, t["headers"])["handoff"] is True
    assert ask(client, t["headers"])["cached"] is True

    monkeypatch.setattr(prompts, "CHAT_PROMPT_VERSION", "next")
    llm.reply = "A Mochila Urbana custa R$ 189,00."
    fixed = ask(client, t["headers"])

    assert fixed["cached"] is False and fixed["handoff"] is False
    assert ask(client, t["headers"])["cached"] is True  # the new answer is cached under the new version


def test_schema_upgrade_adds_missing_cache_column_to_an_existing_database(settings):
    from app.infra.db.session import build_engine, create_schema

    engine = build_engine(settings.database_url)
    create_schema(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE answer_cache DROP COLUMN prompt_version"))  # a database from before the column

    create_schema(engine)
    create_schema(engine)  # idempotent

    with engine.connect() as conn:
        columns = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'answer_cache'"))}
    engine.dispose()
    assert "prompt_version" in columns


def test_chat_prompt_allows_recommendations_but_keeps_the_no_invention_rule(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)
    ask(client, t["headers"], "qual a melhor mochila para ir ao trabalho?")

    system = llm.calls[0]["messages"][0]["content"]
    assert "recomendação" in system and "SOMENTE" in system
    # a related-but-imperfect product is presented with what the catalog does not say, not a handoff
    assert "o que o catálogo não informa" in system and "NÃO responda SEM_RESPOSTA" in system
    assert "não confirma essa adequação" in system  # "será que serve?" gets specs plus a human offer
    assert "Cumprimente só na primeira mensagem" in system  # no "Olá!" on every turn
    assert "<contexto>" in llm.calls[0]["messages"][-1]["content"]
    assert "Mochila Urbana" in llm.calls[0]["messages"][-1]["content"]  # the relevant product reaches the model


def test_follow_up_questions_are_searched_with_the_conversation_context(client, llm, make_tenant):
    """"Mas deve servir?" has no product word; the earlier questions tell the search what it is about."""
    t = setup(client, llm, make_tenant)
    history = [
        {"role": "user", "content": "qual a melhor mochila urbana para o trabalho?"},
        {"role": "assistant", "content": "A Mochila Urbana atende bem."},
        {"role": "user", "content": "e para viajar?"},
        {"role": "assistant", "content": "O catálogo não informa."},
    ]

    alone = client.post("/v1/chat", headers=t["headers"], json={"question": "mas deve servir?"}).json()
    with_context = client.post(
        "/v1/chat", headers=t["headers"], json={"question": "mas deve servir?", "history": history}
    ).json()

    assert alone["handoff"] is True  # nothing to search for on its own
    assert with_context["handoff"] is False
    assert "Mochila Urbana" in llm.calls[-1]["messages"][-1]["content"]  # the right product reached the model


def test_retrieval_context_is_redacted_and_limited_to_recent_user_questions(client, llm, make_tenant):
    t = setup(client, llm, make_tenant)
    history = [
        {"role": "user", "content": "meu cpf 123.456.789-09, preco da mochila urbana?"},
        {"role": "assistant", "content": "R$ 189,00"},
    ]
    client.post("/v1/chat", headers=t["headers"], json={"question": "e o prazo?", "history": history})

    sent = str(llm.calls[-1]["messages"])
    assert "123.456.789-09" not in sent and "[CPF]" in sent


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
