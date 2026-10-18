import io

from app.domain.ranking import reciprocal_rank_fusion
from app.infra.db.repositories import _keyword_terms

# Products whose names share a word root with the query but no token: "corre" vs "corrida".
CATALOG = (
    "nome,descricao\n"
    "Camiseta Dry Fit,Camiseta esportiva de secagem rapida com protecao UV\n"
    "Caneca Termica,Caneca de aco inox que mantem o cafe quente por seis horas\n"
    "Mochila Urbana,Mochila impermeavel com compartimento para notebook\n"
    "Tenis Corrida Veloz,Tenis leve para corrida de rua com amortecedor\n"
    "Garrafa Termica,Garrafa de aco inox que mantem bebidas geladas\n"
    "Carteira Slim,Carteira fina de couro com protecao RFID\n"
)


def upload(client, headers):
    r = client.post("/v1/documents", headers=headers, files={"file": ("c.csv", io.BytesIO(CATALOG.encode()), "text/csv")})
    assert r.status_code == 201


def search(client, headers, query, limit=3):
    return client.post("/v1/search", headers=headers, json={"query": query, "limit": limit}).json()


def test_stemming_finds_a_product_the_embedding_cannot_match(client, make_tenant):
    t = make_tenant()
    upload(client, t["headers"])

    hits = search(client, t["headers"], "Qual o melhor produto para quem corre de manhã?")

    assert "Tenis Corrida Veloz" in hits[0]["content"]  # "corre" and "corrida" share the stem "corr"


def test_stemming_handles_plurals_and_verb_forms(client, make_tenant):
    t = make_tenant()
    upload(client, t["headers"])

    assert "Garrafa Termica" in search(client, t["headers"], "preciso de garrafas para bebidas gelada", 2)[0]["content"]
    assert "Caneca" in search(client, t["headers"], "algo que mantenha o café aquecido por horas", 3)[0]["content"]


def test_hits_keep_the_cosine_score_so_relevance_thresholds_still_apply(client, make_tenant):
    t = make_tenant()
    upload(client, t["headers"])

    hits = search(client, t["headers"], "quem corre de manhã", 4)

    assert all(-1.0 <= h["score"] <= 1.0 for h in hits)
    assert len({h["position"] for h in hits}) == len(hits)  # fused list has no duplicates


def test_question_with_only_stopwords_falls_back_to_semantic_search(client, make_tenant):
    t = make_tenant()
    upload(client, t["headers"])

    assert len(search(client, t["headers"], "o de a que para", 3)) == 3


def test_tenants_keep_isolated_keyword_results(client, make_tenant):
    a, b = make_tenant("A"), make_tenant("B")
    upload(client, a["headers"])

    assert search(client, b["headers"], "quem corre de manhã") == []


def test_chat_reaches_the_llm_with_the_product_found_by_keywords(client, llm, make_tenant):
    from tests.test_llm_flows import configure_llm

    t = make_tenant()
    upload(client, t["headers"])
    configure_llm(client, t["headers"])
    llm.reply = "Recomendo o Tenis Corrida Veloz."

    r = client.post("/v1/chat", headers=t["headers"], json={"question": "qual o melhor produto para quem corre de manhã?"})

    assert r.json()["handoff"] is False
    assert "Tenis Corrida Veloz" in llm.calls[0]["messages"][-1]["content"]


def test_reciprocal_rank_fusion_prefers_items_both_rankings_like():
    assert reciprocal_rank_fusion([["a", "b", "c"], ["c", "a", "d"]]) == ["a", "c", "b", "d"]
    assert reciprocal_rank_fusion([["x", "y"], []]) == ["x", "y"]
    assert reciprocal_rank_fusion([]) == []


def test_keyword_terms_are_safe_for_postgres_syntax():
    assert _keyword_terms("Quanto custa a mochila? (azul) | & !") == ["quanto", "custa", "mochila", "azul"]
    assert _keyword_terms("a ? !") == []
    assert _keyword_terms("preço R$ 189,00") == ["preço", "189", "00"]  # one-letter fragments are dropped
    assert len(_keyword_terms(" ".join(f"palavra{i}" for i in range(50)))) == 12  # bounded query size


GENERIC_CATALOG = (
    "nome,descricao\n"
    "Tenis Corrida Veloz,Produto leve para corrida de rua\n"
    "Camiseta Azul,Produto de algodao macio\n"
    "Camiseta Preta,Produto de algodao macio\n"
    "Boné Verde,Produto de algodao ajustavel\n"
    "Meia Esportiva,Produto de algodao reforcado\n"
)


def test_common_words_weigh_less_than_rare_ones(client, make_tenant):
    """Every row says "produto"; only one is about running. The rare word must lift it into the results.

    Rank fusion bounds the worst case: even if the test embedder ranks it last, the keyword side
    ranks it first, so at most two of the other four rows can outscore it and the top 3 must contain it."""
    t = make_tenant()
    r = client.post(
        "/v1/documents", headers=t["headers"], files={"file": ("g.csv", io.BytesIO(GENERIC_CATALOG.encode()), "text/csv")}
    )
    assert r.status_code == 201

    hits = search(client, t["headers"], "qual produto serve para quem corre", limit=3)

    assert any("Tenis Corrida Veloz" in h["content"] for h in hits)
