# SAC Headless

API-first, multi-tenant module for RAG customer service and review moderation in Brazilian Portuguese.
The API is the product; admin panels and storefronts are just clients of it.

## Status

| Step | State |
|---|---|
| Project skeleton, Clean Architecture layers, Docker Compose | done |
| Tenants + API keys (admin / public scopes) | done |
| Catalog ingestion (txt, md, csv, xlsx, pdf), chunking, local PT-BR embeddings, pgvector | done |
| Semantic search endpoint | done |
| `POST /v1/chat` (RAG answer via per-tenant LLM `base_url + key + model`) | next |
| `POST /v1/reviews` (moderation) | next |

## Run

```bash
docker compose up -d            # db + api on :8000 (first upload downloads the embedding model, ~220MB)
docker compose run --rm -e EMBEDDING_BACKEND=fake api pytest -q
```

Interactive docs: http://localhost:8000/docs. The platform key comes from `PLATFORM_ADMIN_KEY`
(default `dev-platform-key`, change it outside development).

## Quick tour

```bash
# 1. operator creates a tenant -> returns its admin key (shown once)
curl -X POST localhost:8000/platform/tenants -H 'Authorization: Bearer dev-platform-key' \
  -H 'content-type: application/json' -d '{"name":"Minha Loja"}'

# 2. tenant uploads a catalog (re-uploading the same filename replaces it)
curl -X POST localhost:8000/v1/documents -H "Authorization: Bearer $ADMIN_KEY" -F file=@catalogo.csv

# 3. inspect what the retrieval layer sees
curl -X POST localhost:8000/v1/search -H "Authorization: Bearer $ADMIN_KEY" \
  -H 'content-type: application/json' -d '{"query":"mochila para notebook","limit":3}'

# 4. mint a public key to embed in the storefront
curl -X POST localhost:8000/v1/keys -H "Authorization: Bearer $ADMIN_KEY" \
  -H 'content-type: application/json' -d '{"name":"loja-site","scope":"public"}'
```

## Layout

```
api/app/
  domain/        entities, chunking, errors (no framework imports)
  application/   ports (Protocols) and one use case per class
  infra/         SQLAlchemy/pgvector repositories, file parsers, embedders
  api/           FastAPI routers, schemas, dependency wiring
```

Every row carries `tenant_id` and every repository query filters by it; `tests/test_api.py`
covers cross-tenant isolation.

## Known tuning items

- Tabular files are packed up to `CHUNK_SIZE` chars, so several products can share a chunk.
  One-row-per-chunk would sharpen retrieval for catalogs.
- Schema is created with `create_all` at startup; switch to Alembic before the first real deploy.
