import io
import json

from sqlalchemy import text

from app.infra.db.session import build_engine

CATALOG = (
    "nome,descricao,preco\n"
    "Tenis Corrida Veloz,Tenis leve para corrida de rua com amortecedor,299.90\n"
    "Mochila Urbana,Mochila impermeavel com compartimento para notebook,189.00\n"
    "Garrafa Termica,Garrafa de aco inox que mantem bebidas geladas por 24 horas,79.90\n"
)
LLM_BODY = {"base_url": "https://llm.example.com/v1/", "api_key": "secret-key-1234", "model": "modelo-x"}


def configure_llm(client, headers):
    r = client.put("/v1/llm", headers=headers, json=LLM_BODY)
    assert r.status_code == 200, r.text
    return r


def upload_catalog(client, headers):
    r = client.post("/v1/documents", headers=headers, files={"file": ("c.csv", io.BytesIO(CATALOG.encode()), "text/csv")})
    assert r.status_code == 201, r.text


def public_headers(client, admin_headers):
    key = client.post("/v1/keys", headers=admin_headers, json={"name": "site", "scope": "public"}).json()["key"]
    return {"Authorization": f"Bearer {key}"}


# ---- LLM configuration -------------------------------------------------------------------------


def test_llm_config_is_masked_and_encrypted_at_rest(client, settings, make_tenant):
    t = make_tenant()
    out = configure_llm(client, t["headers"]).json()
    assert out["base_url"] == "https://llm.example.com/v1"
    assert out["api_key_hint"] == "…1234" and "api_key" not in out
    assert client.get("/v1/llm", headers=t["headers"]).json()["model"] == "modelo-x"

    engine = build_engine(settings.database_url)
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT api_key_encrypted FROM llm_configs")).scalar_one()
    engine.dispose()
    assert "secret-key-1234" not in stored


def test_llm_config_validation_and_permissions(client, make_tenant):
    t = make_tenant()
    assert client.get("/v1/llm", headers=t["headers"]).status_code == 404
    bad = client.put("/v1/llm", headers=t["headers"], json={**LLM_BODY, "base_url": "ftp://x"})
    assert bad.status_code == 422
    pub = public_headers(client, t["headers"])
    assert client.put("/v1/llm", headers=pub, json=LLM_BODY).status_code == 403
    assert client.get("/v1/llm", headers=pub).status_code == 403


# ---- chat --------------------------------------------------------------------------------------


def test_chat_requires_llm_config(client, make_tenant):
    t = make_tenant()
    r = client.post("/v1/chat", headers=t["headers"], json={"question": "oi"})
    assert r.status_code == 409


def test_chat_answers_with_catalog_context_and_sources(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.reply = "A garrafa térmica custa R$ 79,90."

    pub = public_headers(client, t["headers"])
    r = client.post("/v1/chat", headers=pub, json={"question": "quanto custa a garrafa termica?"})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["handoff"] is False
    assert body["answer"] == "A garrafa térmica custa R$ 79,90."
    assert "Garrafa Termica" in body["sources"][0]["content"]

    call = llm.calls[0]
    assert call["config"].api_key == "secret-key-1234" and call["config"].model == "modelo-x"
    assert "<contexto>" in call["messages"][-1]["content"]
    assert "Garrafa Termica" in call["messages"][-1]["content"]
    assert "SOMENTE" in call["messages"][0]["content"]


def test_chat_hands_off_without_calling_llm_when_catalog_is_empty(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])

    r = client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila?"})

    assert r.json()["handoff"] is True and r.json()["sources"] == []
    assert llm.calls == []


def test_chat_hands_off_when_nothing_in_catalog_is_relevant_enough(client, llm, settings, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    client.app.state.settings = settings.model_copy(update={"chat_min_relevance": 0.99})

    r = client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila urbana?"})

    assert r.json()["handoff"] is True
    assert llm.calls == []  # no tokens spent on a question the catalog cannot answer


def test_chat_hands_off_when_model_says_it_does_not_know(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.reply = "SEM_RESPOSTA"

    r = client.post("/v1/chat", headers=t["headers"], json={"question": "a garrafa termica serve para cafe?"})

    assert r.json()["handoff"] is True
    assert "atendente humano" in r.json()["answer"]
    assert r.json()["sources"] == []


def test_chat_redacts_personal_data_before_reaching_llm_and_logs(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])

    question = "Meu CPF é 123.456.789-09 e email ana@exemplo.com, qual o preco da mochila urbana?"
    history = [{"role": "user", "content": "me ligue em (47) 99999-8888 sobre a mochila"}]
    client.post("/v1/chat", headers=t["headers"], json={"question": question, "history": history})

    sent = json.dumps(llm.calls[0]["messages"], ensure_ascii=False)
    for leaked in ("123.456.789-09", "ana@exemplo.com", "99999-8888"):
        assert leaked not in sent
    assert "[CPF]" in sent and "[EMAIL]" in sent and "[TELEFONE]" in sent

    logged = client.get("/v1/interactions", headers=t["headers"]).json()[0]
    assert "123.456.789-09" not in logged["input_text"] and "[CPF]" in logged["input_text"]


def test_chat_keeps_conversation_history_within_limit(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"msg {i}"} for i in range(10)]

    client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila?", "history": history})

    sent = llm.calls[0]["messages"]
    assert [m["content"] for m in sent[1:-1]] == [f"msg {i}" for i in range(4, 10)]  # last 6 turns


def test_chat_maps_llm_outage_to_502(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.fail = True
    r = client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila?"})
    assert r.status_code == 502


def test_exhausted_llm_quota_is_a_clear_503_with_retry_after(client, llm, make_tenant):
    from app.domain.errors import LlmQuotaExceeded

    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])

    def out_of_quota():
        raise LlmQuotaExceeded(16987)

    llm.on_call = out_of_quota
    r = client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila urbana?"})

    assert r.status_code == 503 and r.headers["retry-after"] == "16987"
    assert "quota exhausted" in r.json()["detail"] and "4h43min" in r.json()["detail"]
    assert [e["outcome"] for e in client.get("/v1/interactions", headers=t["headers"]).json()] == ["llm_error"]


def test_llm_failures_are_still_written_to_the_audit_log(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.fail = True

    assert client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila?"}).status_code == 502
    assert client.post("/v1/reviews", headers=t["headers"], json={"text": "bom"}).status_code == 502

    logs = client.get("/v1/interactions", headers=t["headers"]).json()
    assert sorted((e["kind"], e["outcome"]) for e in logs) == [("chat", "llm_error"), ("review", "llm_error")]
    assert client.get("/v1/reviews", headers=t["headers"]).json() == []  # nothing half-saved


def test_chat_uses_each_tenants_own_catalog_and_llm(client, llm, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    configure_llm(client, a["headers"])
    client.put("/v1/llm", headers=b["headers"], json={**LLM_BODY, "model": "modelo-b"})
    upload_catalog(client, a["headers"])

    r = client.post("/v1/chat", headers=b["headers"], json={"question": "preco da mochila urbana?"})

    assert r.json()["handoff"] is True  # B has no catalog
    assert llm.calls == []
    llm.reply = "ok"
    client.post("/v1/chat", headers=a["headers"], json={"question": "preco da mochila urbana?"})
    assert llm.calls[0]["config"].model == "modelo-x"


# ---- reviews -----------------------------------------------------------------------------------


def verdict(category, confidence=0.95, reason="motivo"):
    return json.dumps({"category": category, "confidence": confidence, "reason": reason})


def submit(client, headers, text="Produto chegou rápido e é ótimo", **extra):
    return client.post("/v1/reviews", headers=headers, json={"text": text, "product_id": "p1", **extra})


def test_ok_review_is_published(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = verdict("ok")
    r = submit(client, public_headers(client, t["headers"]), rating=5)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "approved"
    assert llm.calls[0]["temperature"] == 0.0


def test_violating_or_uncertain_reviews_wait_for_a_human(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    for reply in (verdict("toxic"), verdict("spam", 0.99), verdict("ok", 0.4), "isso não é json", verdict("???")):
        llm.reply = reply
        assert submit(client, t["headers"]).json()["status"] == "pending_review", reply


def test_personal_data_in_reviews_is_redacted_before_storage(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    pub = public_headers(client, t["headers"])
    llm.reply = verdict("ok")

    r = submit(client, pub, text="Ótimo! Falem comigo: ana@exemplo.com ou (47) 99999-8888, CPF 123.456.789-09")

    assert r.json()["text"] == "Ótimo! Falem comigo: [EMAIL] ou [TELEFONE], CPF [CPF]"
    public_view = client.get("/v1/reviews", headers=pub).json()
    assert "ana@exemplo.com" not in public_view[0]["text"]
    assert "ana@exemplo.com" not in str(llm.calls[0]["messages"])


def test_json_wrapped_in_markdown_fence_is_understood(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = f"```json\n{verdict('ok')}\n```"
    assert submit(client, t["headers"]).json()["status"] == "approved"


def test_review_requires_llm_config_and_validates_input(client, make_tenant):
    t = make_tenant()
    assert submit(client, t["headers"]).status_code == 409
    configure_llm(client, t["headers"])
    assert client.post("/v1/reviews", headers=t["headers"], json={"text": ""}).status_code == 422
    assert client.post("/v1/reviews", headers=t["headers"], json={"text": "x", "rating": 9}).status_code == 422


def test_public_key_only_sees_approved_reviews_admin_sees_all(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    pub = public_headers(client, t["headers"])
    llm.reply = verdict("ok")
    submit(client, pub, text="ótimo")
    llm.reply = verdict("toxic")
    submit(client, pub, text="ofensa")

    public_view = client.get("/v1/reviews", headers=pub).json()
    assert [r["text"] for r in public_view] == ["ótimo"]
    assert "category" not in public_view[0]

    admin_view = client.get("/v1/reviews", headers=t["headers"]).json()
    assert {r["text"] for r in admin_view} == {"ótimo", "ofensa"}
    pending = client.get("/v1/reviews?status=pending_review", headers=t["headers"]).json()
    assert [r["text"] for r in pending] == ["ofensa"] and pending[0]["category"] == "toxic"
    assert client.get("/v1/reviews?product_id=outro", headers=t["headers"]).json() == []


def test_human_decision_publishes_or_rejects_pending_review(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    pub = public_headers(client, t["headers"])
    llm.reply = verdict("toxic", 0.6)
    review = submit(client, pub, text="crítica dura mas justa").json()

    assert client.post(f"/v1/reviews/{review['id']}/decision", headers=pub, json={"decision": "approve"}).status_code == 403
    done = client.post(f"/v1/reviews/{review['id']}/decision", headers=t["headers"], json={"decision": "approve"})
    assert done.json()["status"] == "approved"
    assert [r["text"] for r in client.get("/v1/reviews", headers=pub).json()] == ["crítica dura mas justa"]
    again = client.post(f"/v1/reviews/{review['id']}/decision", headers=t["headers"], json={"decision": "reject"})
    assert again.status_code == 422


def test_reviews_are_isolated_between_tenants(client, llm, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    configure_llm(client, a["headers"])
    llm.reply = verdict("toxic")
    review = submit(client, a["headers"]).json()

    assert client.get("/v1/reviews", headers=b["headers"]).json() == []
    r = client.post(f"/v1/reviews/{review['id']}/decision", headers=b["headers"], json={"decision": "approve"})
    assert r.status_code == 404


# ---- logs and rate limit ------------------------------------------------------------------------


def test_interactions_log_is_admin_only_and_filterable(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.reply = verdict("ok")
    submit(client, t["headers"])
    client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila urbana?"})

    logs = client.get("/v1/interactions", headers=t["headers"]).json()
    assert {entry["kind"] for entry in logs} == {"chat", "review"}
    assert all(entry["latency_ms"] >= 0 for entry in logs)
    only_reviews = client.get("/v1/interactions?kind=review", headers=t["headers"]).json()
    assert [entry["outcome"] for entry in only_reviews] == ["approved"]

    pub = public_headers(client, t["headers"])
    assert client.get("/v1/interactions", headers=pub).status_code == 403
    other = make_tenant("B")
    assert client.get("/v1/interactions", headers=other["headers"]).json() == []


def test_rate_limit_applies_per_key_on_llm_endpoints(settings, llm, make_tenant, client):
    from app.infra.rate_limit import SlidingWindowLimiter

    client.app.state.limiter = SlidingWindowLimiter(2)
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = verdict("ok")

    assert submit(client, t["headers"]).status_code == 201
    assert submit(client, t["headers"]).status_code == 201
    blocked = submit(client, t["headers"])
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) >= 1

    other_key = public_headers(client, t["headers"])
    assert submit(client, other_key).status_code == 201  # budget is per key
