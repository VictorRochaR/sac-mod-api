import io

CATALOG = (
    "nome,descricao,preco\n"
    "Tenis Corrida Veloz,Tenis leve para corrida de rua com amortecedor,299.90\n"
    "Mochila Urbana,Mochila impermeavel com compartimento para notebook,189.00\n"
    "Garrafa Termica,Garrafa de aco inox que mantem bebidas geladas por 24 horas,79.90\n"
)


def upload(client, headers, name="catalogo.csv", content=CATALOG):
    return client.post(
        "/v1/documents", headers=headers, files={"file": (name, io.BytesIO(content.encode()), "text/csv")}
    )


def test_platform_key_required_to_create_tenant(client):
    assert client.post("/platform/tenants", json={"name": "X"}).status_code == 401
    r = client.post("/platform/tenants", json={"name": "X"}, headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_new_tenant_gets_admin_key_that_works(client, make_tenant):
    t = make_tenant()
    r = client.get("/v1/me", headers=t["headers"])
    assert r.status_code == 200
    assert r.json()["tenant_id"] == t["id"]
    assert r.json()["scope"] == "admin"


def test_invalid_and_revoked_keys_are_rejected(client, make_tenant):
    t = make_tenant()
    assert client.get("/v1/me", headers={"Authorization": "Bearer sk_admin_nope"}).status_code == 401

    created = client.post("/v1/keys", headers=t["headers"], json={"name": "tmp", "scope": "admin"}).json()
    tmp_headers = {"X-API-Key": created["key"]}
    assert client.get("/v1/me", headers=tmp_headers).status_code == 200
    assert client.delete(f"/v1/keys/{created['id']}", headers=t["headers"]).status_code == 204
    assert client.get("/v1/me", headers=tmp_headers).status_code == 401


def test_public_key_cannot_manage_catalog(client, make_tenant):
    t = make_tenant()
    pub = client.post("/v1/keys", headers=t["headers"], json={"name": "site", "scope": "public"}).json()
    headers = {"Authorization": f"Bearer {pub['key']}"}
    assert client.get("/v1/me", headers=headers).json()["scope"] == "public"
    assert upload(client, headers).status_code == 403
    assert client.get("/v1/documents", headers=headers).status_code == 403
    assert client.post("/v1/keys", headers=headers, json={"name": "x", "scope": "admin"}).status_code == 403


def test_upload_list_get_delete_document(client, make_tenant):
    t = make_tenant()
    r = upload(client, t["headers"])
    assert r.status_code == 201
    doc = r.json()
    assert doc["filename"] == "catalogo.csv" and doc["chunk_count"] >= 1

    assert [d["id"] for d in client.get("/v1/documents", headers=t["headers"]).json()] == [doc["id"]]
    assert client.get(f"/v1/documents/{doc['id']}", headers=t["headers"]).status_code == 200
    assert client.delete(f"/v1/documents/{doc['id']}", headers=t["headers"]).status_code == 204
    assert client.get(f"/v1/documents/{doc['id']}", headers=t["headers"]).status_code == 404
    assert client.post("/v1/search", headers=t["headers"], json={"query": "tenis"}).json() == []


def test_reupload_same_filename_replaces_document(client, make_tenant):
    t = make_tenant()
    first = upload(client, t["headers"]).json()
    second = upload(client, t["headers"], content="nome,descricao\nCaneca,Caneca de ceramica 300ml\n").json()
    assert first["id"] != second["id"]
    assert len(client.get("/v1/documents", headers=t["headers"]).json()) == 1
    hits = client.post("/v1/search", headers=t["headers"], json={"query": "tenis corrida"}).json()
    assert all("Tenis" not in h["content"] for h in hits)


def test_semantic_search_ranks_relevant_chunk_first(client, make_tenant):
    t = make_tenant()
    upload(client, t["headers"])
    body = {"query": "garrafa para bebidas geladas", "limit": 3}
    hits = client.post("/v1/search", headers=t["headers"], json=body).json()
    assert "Garrafa Termica" in hits[0]["content"]
    assert hits[0]["filename"] == "catalogo.csv"
    assert hits[0]["score"] >= hits[-1]["score"]


def test_tenants_are_isolated(client, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    doc = upload(client, a["headers"]).json()

    assert client.get("/v1/documents", headers=b["headers"]).json() == []
    assert client.get(f"/v1/documents/{doc['id']}", headers=b["headers"]).status_code == 404
    assert client.delete(f"/v1/documents/{doc['id']}", headers=b["headers"]).status_code == 404
    assert client.post("/v1/search", headers=b["headers"], json={"query": "tenis"}).json() == []
    assert len(client.get("/v1/documents", headers=a["headers"]).json()) == 1


def test_rejects_unsupported_empty_and_oversized_files(client, make_tenant):
    t = make_tenant()
    assert upload(client, t["headers"], name="x.exe").status_code == 415
    assert upload(client, t["headers"], name="vazio.txt", content="   \n").status_code == 422
    assert upload(client, t["headers"], name="grande.txt", content="a " * 30_000).status_code == 413


def test_each_csv_row_becomes_its_own_chunk(client, make_tenant):
    t = make_tenant()
    doc = upload(client, t["headers"]).json()
    assert doc["chunk_count"] == 3
    hits = client.post("/v1/search", headers=t["headers"], json={"query": "mochila notebook", "limit": 3}).json()
    assert "Mochila Urbana" in hits[0]["content"] and "Tenis" not in hits[0]["content"]


def test_list_and_revoke_unknown_key(client, make_tenant):
    t = make_tenant()
    client.post("/v1/keys", headers=t["headers"], json={"name": "site", "scope": "public"})
    keys = client.get("/v1/keys", headers=t["headers"]).json()
    assert {k["scope"] for k in keys} == {"admin", "public"}
    assert all("key" not in k and k["prefix"].startswith("sk_") for k in keys)
    missing = client.delete("/v1/keys/00000000-0000-0000-0000-000000000000", headers=t["headers"])
    assert missing.status_code == 404


def test_cors_allows_only_configured_origins(settings, llm):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings.model_copy(update={"cors_origins": "https://loja.exemplo.com, http://localhost:5173"}))
    app.state.llm_client = llm
    with TestClient(app) as c:
        ask = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}
        allowed = c.options("/v1/chat", headers={"Origin": "https://loja.exemplo.com", **ask})
        denied = c.options("/v1/chat", headers={"Origin": "https://evil.example", **ask})
    assert allowed.headers["access-control-allow-origin"] == "https://loja.exemplo.com"
    assert "access-control-allow-origin" not in denied.headers


def test_txt_document_is_chunked(client, make_tenant):
    t = make_tenant()
    text = "\n\n".join(f"Paragrafo {i} sobre politica de troca e devolucao em ate sete dias." for i in range(20))
    doc = upload(client, t["headers"], name="politicas.txt", content=text).json()
    assert doc["chunk_count"] > 1
