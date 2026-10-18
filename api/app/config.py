from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sac:sac@db:5432/sac"
    # Requests one API process handles at the same time. It sizes both the request thread pool and the
    # database pool, so a thread never blocks waiting for a connection (which deadlocks under load).
    # PostgreSQL's max_connections must exceed WEB_WORKERS x worker_concurrency.
    worker_concurrency: int = 40
    db_pool_timeout_seconds: float = 10.0  # safety net: wait this long for a connection, then answer 503
    platform_admin_key: str
    secrets_key: str  # Fernet key; encrypts tenants' LLM API keys at rest

    embedding_backend: str = "local"  # "local" (fastembed) or "fake" (tests)
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_dim: int = 384
    embedding_threads: int = 1  # ONNX threads per inference; see FastEmbedEmbedder

    chunk_size: int = 800
    chunk_overlap: int = 100
    max_upload_bytes: int = 10 * 1024 * 1024

    chat_top_k: int = 4
    chat_min_relevance: float = 0.2  # retrieved chunks scoring below this count as "not in the catalog"
    chat_history_limit: int = 6
    moderation_approve_threshold: float = 0.7
    moderation_default_strictness: str = "strict"  # "strict" holds profanity for review, "lenient" publishes it

    semantic_cache_enabled: bool = True
    semantic_cache_min_similarity: float = 0.95  # cosine similarity needed to reuse a previous answer
    semantic_cache_ttl_seconds: int = 24 * 3600

    interaction_retention_days: int = 90  # audit-log entries older than this are removed by the purge job
    enable_docs: bool = True  # serve /docs and /openapi.json; turn off for production

    cors_origins: str = ""  # comma-separated storefront origins allowed to call the API from a browser

    llm_timeout_seconds: float = 30.0
    block_private_llm_hosts: bool = False  # turn on for hosted deployments (SSRF)
    rate_limit_per_minute: int = 60  # per API key on LLM-backed endpoints; 0 disables
