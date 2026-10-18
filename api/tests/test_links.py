import io

import pytest
from sqlalchemy import text

from app.domain.entities import SourceRef
from app.domain.links import recommended_links
from app.infra.parsers import FileDocumentParser
from tests.test_llm_flows import configure_llm

CATALOG = (
    "nome,descricao,preco,link\n"
    "Mochila Urbana,Mochila impermeavel com compartimento para notebook,189.00,https://loja.exemplo.com/p/mochila-urbana\n"
    "Garrafa Termica 500ml,Garrafa de aco inox que mantem bebidas geladas,79.90,https://loja.exemplo.com/p/garrafa\n"
    "Tenis Corrida Veloz,Tenis leve para corrida de rua,299.90,https://loja.exemplo.com/p/tenis\n"
    "Carteira Slim,Carteira fina de couro,89.90,\n"
)


def upload(client, headers, content=CATALOG, name="c.csv"):
    r = client.post("/v1/documents", headers=headers, files={"file": (name, io.BytesIO(content.encode()), "text/csv")})
    assert r.status_code == 201, r.text


def chat(client, headers, question, history=None):
    r = client.post("/v1/chat", headers=headers, json={"question": question, "history": history or []})
    assert r.status_code == 200, r.text
    return r.json()


def prepared(client, llm, make_tenant, reply):
    t = make_tenant()
    configure_llm(client, t["headers"])
    upload(client, t["headers"])
    llm.reply = reply
    return t


# ---- parsing --------------------------------------------------------------------------------------


def test_link_and_name_columns_become_block_metadata_and_stay_out_of_the_text():
    block = FileDocumentParser().parse("c.csv", CATALOG.encode())[0]

    assert block.title == "Mochila Urbana" and block.url == "https://loja.exemplo.com/p/mochila-urbana"
    assert "https://" not in block.text and "link" not in block.text  # never reaches embeddings or prompt
    assert "nome: Mochila Urbana" in block.text


@pytest.mark.parametrize("header", ["link", "url", "URL", "Link do Produto", "link_produto", "Página", "href"])
def test_common_link_column_names_are_recognised(header):
    data = f"produto,{header}\nMochila,https://x.com/m\n".encode()
    assert FileDocumentParser().parse("c.csv", data)[0].url == "https://x.com/m"


@pytest.mark.parametrize(
    "bad", ["javascript:alert(1)", "ftp://x.com/a", "/p/mochila", "//evil.com/x", "data:text/html,hi", "x.com/p", ""]
)
def test_only_absolute_http_links_are_kept(bad):
    data = f"nome,link\nMochila,{bad}\n".encode()
    assert FileDocumentParser().parse("c.csv", data)[0].url is None


def test_files_without_link_or_name_columns_still_work():
    block = FileDocumentParser().parse("c.csv", b"item,cor\nBone,azul\n")[0]
    assert (block.title, block.url, block.text) == (None, None, "item: Bone; cor: azul")


def test_search_exposes_title_and_url_to_admins(client, make_tenant):
    t = make_tenant()
    upload(client, t["headers"])
    hit = client.post("/v1/search", headers=t["headers"], json={"query": "mochila notebook", "limit": 1}).json()[0]
    assert hit["title"] == "Mochila Urbana" and hit["url"].endswith("/p/mochila-urbana")


def test_schema_upgrade_adds_link_columns_to_an_existing_database(settings):
    from app.infra.db.session import build_engine, create_schema

    engine = build_engine(settings.database_url)
    create_schema(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE chunks DROP COLUMN title, DROP COLUMN url"))
    create_schema(engine)
    with engine.connect() as conn:
        columns = {
            r[0]
            for r in conn.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'chunks'")
            )
        }
    engine.dispose()
    assert {"title", "url"} <= columns


# ---- chat -----------------------------------------------------------------------------------------


def test_chat_returns_the_link_of_the_product_the_answer_names(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "A **Mochila Urbana** custa R$ 189,00.")

    r = chat(client, t["headers"], "preco da mochila urbana para notebook?")

    assert r["links"] == [{"title": "Mochila Urbana", "url": "https://loja.exemplo.com/p/mochila-urbana"}]
    assert any(s["url"] for s in r["sources"])  # other retrieved products are sources, not recommendations


def test_products_the_answer_does_not_name_get_no_link(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "Temos opções para você, é só dizer o que procura.")
    assert chat(client, t["headers"], "preco da mochila urbana para notebook?")["links"] == []


def test_link_never_reaches_the_prompt_and_the_model_cannot_invent_one(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "A Mochila Urbana custa R$ 189,00. Veja em https://golpe.example/x")
    r = chat(client, t["headers"], "preco da mochila urbana para notebook?")

    assert "loja.exemplo.com" not in str(llm.calls[0]["messages"])  # catalog URLs are not sent to the model
    assert all(link["url"].startswith("https://loja.exemplo.com/") for link in r["links"])  # only catalog links
    assert "Nunca escreva links" in llm.calls[0]["messages"][0]["content"]


def test_a_product_named_without_its_size_suffix_still_matches(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "A garrafa térmica mantém suas bebidas geladas por 24 horas.")
    r = chat(client, t["headers"], "garrafa termica para bebidas geladas?")
    assert [link["url"] for link in r["links"]] == ["https://loja.exemplo.com/p/garrafa"]


def test_cached_answers_keep_their_links(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "A Mochila Urbana custa R$ 189,00.")
    first = chat(client, t["headers"], "preco da mochila urbana para notebook?")
    second = chat(client, t["headers"], "preco da mochila urbana para notebook?")

    assert second["cached"] is True and second["links"] == first["links"] != []


def test_a_handoff_never_carries_links(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "SEM_RESPOSTA")
    r = chat(client, t["headers"], "preco da mochila urbana para notebook?")
    assert r["handoff"] is True and r["links"] == []


def test_products_without_a_link_are_mentioned_but_not_linked(client, llm, make_tenant):
    t = prepared(client, llm, make_tenant, "A Carteira Slim custa R$ 89,90.")
    assert chat(client, t["headers"], "preco da carteira slim de couro?")["links"] == []


# ---- selection rule -------------------------------------------------------------------------------


def src(title, url):
    return SourceRef("c.csv", "x", 0.5, title, url)


def test_recommended_links_follow_the_names_in_the_answer():
    sources = [src("Mochila Urbana", "https://a/1"), src("Tênis Corrida", "https://a/2"), src("Boné", "https://a/3"), src(None, "https://a/4")]

    named = recommended_links("Recomendo a mochila URBANA e o tenis corrida!", sources)

    assert [link.url for link in named] == ["https://a/1", "https://a/2"]  # accents and case are ignored
    assert recommended_links("Nada relacionado.", sources) == []


def test_duplicates_are_collapsed_whole_words_are_required_and_the_list_is_capped():
    assert len(recommended_links("Mochila Urbana", [src("Mochila Urbana", "https://a/1")] * 5)) == 1
    assert recommended_links("Aceitamos cartões", [src("Cart", "https://a/1")]) == []  # "Cart" is not "cartões"
    many = [src(f"Produto{i} Azul", f"https://a/{i}") for i in range(6)]
    assert len(recommended_links(" ".join(f"Produto{i} Azul" for i in range(6)), many)) == 3
