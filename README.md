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
| Per-tenant LLM config (`base_url + api_key + model`, any OpenAI-compatible provider, key encrypted at rest) | done |
| `POST /v1/chat`: RAG answer, grounded prompt, human handoff, PII redaction, retry on provider hiccups | done |
| `POST /v1/reviews`: LLM moderation, human review queue, public listing of approved only | done |
| Interaction log + summary, per-key rate limit | done |
| Product links in chat answers; per-tenant moderation strictness (profanity policy) | done |
| Hybrid retrieval: embeddings + Portuguese keyword search (stemming, IDF-weighted), fused with RRF | done |
| Semantic answer cache (per tenant, cleared on catalog/LLM change, versioned by prompt) | done |
| LGPD: erasure routes, retention purge, tenant offboarding, security review ([docs/lgpd-e-seguranca.md](docs/lgpd-e-seguranca.md)) | done |
| Diagrams ([docs/diagramas.md](docs/diagramas.md)) | done |
| Load tests and horizontal-scaling validation ([docs/teste-de-carga.md](docs/teste-de-carga.md)) | done |

Diagrams (architecture, clean-architecture layers, data model, RAG and moderation flows): [docs/diagramas.md](docs/diagramas.md).

## CI/CD

- **PR Check** (pull requests to `master`): builds the API image, runs `ruff check` and the test suite against PostgreSQL with pgvector. Drafts and docs-only changes are skipped.
- **Deploy** (push to `master` or `staging`, or manual run): publishes the image to `ghcr.io/victorrochar/sac-mod-api`,
  tagged `latest` + commit SHA on `master` and `staging` on `staging`. It uses the built-in `GITHUB_TOKEN`; no secrets to configure.

To run the published image anywhere with Docker, with [Watchtower](https://github.com/nicholas-fedor/watchtower)
pulling new versions every 60s, copy only `deploy/docker-compose.yml` to the host and create a `.env` next to it:

```bash
POSTGRES_PASSWORD=...      # letters and digits only (it goes inside the database URL)
PLATFORM_ADMIN_KEY=...
SECRETS_KEY=...            # openssl rand -base64 32 | tr '+/' '-_'
```

```bash
docker compose up -d
docker compose logs -f watchtower
```

Watchtower only updates the `api` container. It needs the Docker socket, which gives it full control of the host's
Docker, so use this setup on a test machine.

## Run

```bash
docker compose up -d            # db + api on :8000 (first upload downloads the embedding model, ~220MB)
WORKERS=4 docker compose up -d  # more API processes (stateless; measured 3.2x throughput with 4)
API_PORT=8010 docker compose up -d   # if host port 8000 is taken
docker compose run --rm -e EMBEDDING_BACKEND=fake api pytest -q     # LLM is faked in tests
GEMINI_API_KEY=... scripts/smoke_gemini.sh                          # end-to-end against a real LLM
```

Secrets stay out of git: keep local values in `.env` (ignored). Set `SECRETS_KEY` (Fernet) and
`PLATFORM_ADMIN_KEY` to your own values outside development.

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

# 5. point the tenant at an LLM (Gemini free tier shown; Groq, OpenRouter, Ollama work the same way)
curl -X PUT localhost:8000/v1/llm -H "Authorization: Bearer $ADMIN_KEY" -H 'content-type: application/json' \
  -d '{"base_url":"https://generativelanguage.googleapis.com/v1beta/openai","api_key":"...","model":"gemini-flash-latest"}'

# 6. storefront (public key): ask a question, post a review, list approved reviews
curl -X POST localhost:8000/v1/chat -H "Authorization: Bearer $PUBLIC_KEY" -H 'content-type: application/json' \
  -d '{"question":"A mochila cabe notebook de 15 polegadas?","history":[]}'
curl -X POST localhost:8000/v1/reviews -H "Authorization: Bearer $PUBLIC_KEY" -H 'content-type: application/json' \
  -d '{"text":"Chegou rápido, recomendo!","product_id":"mochila-urbana","rating":5}'
curl "localhost:8000/v1/reviews?product_id=mochila-urbana" -H "Authorization: Bearer $PUBLIC_KEY"

# 7. back-office (admin key): moderation queue, decide, audit log
curl "localhost:8000/v1/reviews?status=pending_review" -H "Authorization: Bearer $ADMIN_KEY"
curl -X POST localhost:8000/v1/reviews/$ID/decision -H "Authorization: Bearer $ADMIN_KEY" \
  -H 'content-type: application/json' -d '{"decision":"approve"}'
curl "localhost:8000/v1/interactions?kind=chat" -H "Authorization: Bearer $ADMIN_KEY"
```

Repeated or equivalent stand-alone questions (cosine similarity >= 0.95, measured with the shipped
multilingual model: paraphrases score 0.96-0.99, a different question about the same product 0.89)
are answered from the cache with `cached: true` and no LLM call; `GET /v1/interactions/summary`
shows how many calls it saved.

**Product links.** If the catalog file has a name column (`nome`, `name`, `produto`...) and a link column (`link`, `url`,
`link_produto`, `pagina`...), `/v1/chat` returns `links: [{title, url}]` for the products the answer actually names, so the
storefront can render a "Ver produto" button. Links come from the catalog, never from the model; the model is told not to
write URLs and the URL is kept out of the prompt and the embeddings; only absolute `http(s)` links are accepted. A product
the answer does not mention gets no link, and a handoff has none.

**Moderation strictness.** `GET/PUT /v1/moderation` (admin) sets how profanity is treated: `strict` (default) holds a
review that contains it for human review, `lenient` publishes it when it attacks nobody. Spam, threats, insults and
prejudice are held either way. The model only labels the review; the policy is applied in code, and in strict mode a local
word list (accent, leetspeak and repeated-letter tolerant, whole words only) holds known profanity without calling the LLM.

`/v1/chat` answers `handoff: true` (without spending LLM tokens when nothing relevant was
retrieved) whenever the catalog does not cover the question, so the storefront can offer a human.
Reviews are published only when the model says `ok` with confidence >= `MODERATION_APPROVE_THRESHOLD`;
anything else waits in `pending_review`. CPF, CNPJ, e-mail, phone and card numbers are redacted
before text reaches the LLM or the interaction log.

## Demo

`demo/index.html` is a single static page that consumes the API like a real client would: a **storefront**
tab (product page with the assistant chat and reviews, using a public key) and a **back-office** tab
(catalog upload, LLM settings, moderation queue, activity log, using an admin key). It has no build step and no
dependencies.

```bash
GEMINI_API_KEY=... scripts/setup_demo.sh              # starts the API, creates the tenant, loads the sample catalog
python3 -m http.server 5180 --directory demo          # then open http://localhost:5180
```

`setup_demo.sh` writes `demo/config.local.js` (git-ignored, it holds the keys) so the page connects by itself;
without it the page asks for the API URL and keys in the connection dialog. The API needs `CORS_ORIGINS` to include
the page origin, which the script sets.

| Storefront | Chat: cache hit, sources and product link | Moderation queue and strictness |
|---|---|---|
| ![loja](docs/demo/loja.png) | ![chat](docs/demo/chat-link.png) | ![moderacao](docs/demo/moderacao.png) |

![painel](docs/demo/painel.png)

## License

Copyright (c) 2026 Victor José Brigeiro da Rocha. Released under the
[Server Side Public License v1](LICENSE) (official text, unmodified).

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

## Status

Uptime verification, security validation, API production link and WIKI.

Uptime robot status: [![Uptime Robot status](https://img.shields.io/uptimerobot/status/m804851393-618b044b6f6affb8ef9c4d60)](https://stats.uptimerobot.com/EAQ6E3kaSq) </br>
SonarQube status: [![Quality gate status](https://sonarcloud.io/api/project_badges/measure?project=VictorRochaR_sac-mod-api&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=VictorRochaR_sac-mod-api)</br>
API link: [https://2-28-56-104.sslip.io/docs](https://2-28-56-104.sslip.io/docs)</br>
WIKI: [https://github.com/VictorRochaR/sac-mod-api/wiki](https://github.com/VictorRochaR/sac-mod-api/wiki)

## Known tuning items

- Changing the chat prompt or the retrieval strategy? Bump `CHAT_PROMPT_VERSION` in `application/prompts.py`:
  cached answers from older versions are then ignored instead of surviving for the cache TTL.
- Keyword matches follow Portuguese word roots, so "corre" also matches "corridos" in a returns policy. The LLM ignores
  irrelevant context, but a larger embedding model or a re-ranker would tighten retrieval further.
- Free LLM tiers have small per-model daily quotas (Gemini's free tier allowed 20 requests/day on some models at the
  time of testing). When one runs out, `/v1/chat` and `/v1/reviews` answer `503` with `Retry-After` and a message saying
  when it resets, without retrying. Quotas are per model, so switching the model with `PUT /v1/llm` (for example to a
  `*-flash-lite` model) or moving to another provider restores service right away.
- The rate limiter is in-process; use a shared store (Redis) when running more than one replica.
- Set `BLOCK_PRIVATE_LLM_HOSTS=true` on hosted deployments so tenants cannot point the LLM URL at internal addresses.
- The container still runs as root and ships test dependencies; see the production checklist in
  [docs/lgpd-e-seguranca.md](docs/lgpd-e-seguranca.md).
- Schema is created with `create_all` at startup; switch to Alembic before the first real deploy.
