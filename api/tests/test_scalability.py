from sqlalchemy import text
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_llm_flows import configure_llm, submit, upload_catalog, verdict


def checked_out_connections(client) -> int:
    return client.app.state.session_factory.kw["bind"].pool.checkedout()


def test_chat_does_not_hold_a_database_connection_while_waiting_for_the_llm(client, llm, make_tenant):
    """Regression found by the load test: each request pinned a pool connection for the whole LLM call."""
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    seen = []
    llm.on_call = lambda: seen.append(checked_out_connections(client))

    assert client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila urbana?"}).status_code == 200

    assert seen == [0]


def test_review_moderation_does_not_hold_a_database_connection_while_waiting_for_the_llm(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    llm.reply = verdict("ok")
    seen = []
    llm.on_call = lambda: seen.append(checked_out_connections(client))

    assert submit(client, t["headers"]).status_code == 201

    assert seen == [0]


def test_work_before_and_after_the_llm_call_is_still_persisted(client, llm, make_tenant):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload_catalog(client, t["headers"])
    llm.reply = "R$ 189,00"

    client.post("/v1/chat", headers=t["headers"], json={"question": "preco da mochila urbana?"})
    llm.reply = verdict("ok")
    submit(client, t["headers"])

    outcomes = sorted(e["outcome"] for e in client.get("/v1/interactions", headers=t["headers"]).json())
    assert outcomes == ["answered", "approved"]
    assert len(client.get("/v1/reviews", headers=t["headers"]).json()) == 1


def test_request_threads_never_outnumber_database_connections(settings, llm):
    """Regression found by the load test: 40 request threads over a 20-connection pool deadlocked."""
    import anyio.to_thread

    app = create_app(settings.model_copy(update={"worker_concurrency": 7}))
    app.state.llm_client = llm
    seen = {}

    @app.get("/_probe")
    async def probe():
        seen["threads"] = anyio.to_thread.current_default_thread_limiter().total_tokens
        seen["pool"] = app.state.session_factory.kw["bind"].pool.size()
        return {}

    with TestClient(app) as c:
        c.get("/_probe")

    assert seen == {"threads": 7, "pool": 7}


def test_exhausted_connection_pool_returns_503_not_500(settings, llm):
    tiny = settings.model_copy(update={"worker_concurrency": 1, "db_pool_timeout_seconds": 0.2})
    app = create_app(tiny)
    app.state.llm_client = llm
    with TestClient(app, raise_server_exceptions=False) as c:
        hog = app.state.session_factory()
        hog.execute(text("SELECT 1"))  # holds the only connection

        response = c.get("/v1/me", headers={"Authorization": "Bearer sk_admin_whatever"})
        hog.close()

        assert response.status_code == 503
        assert response.headers["retry-after"] == "1"
        assert c.get("/health").status_code == 200  # still alive, and recovers once the pool frees up
        assert c.get("/v1/me", headers={"Authorization": "Bearer sk_admin_whatever"}).status_code == 401
