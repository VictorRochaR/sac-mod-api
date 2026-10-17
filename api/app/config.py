from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sac:sac@db:5432/sac"
    platform_admin_key: str

    embedding_backend: str = "local"  # "local" (fastembed) or "fake" (tests)
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_dim: int = 384

    chunk_size: int = 800
    chunk_overlap: int = 100
    max_upload_bytes: int = 10 * 1024 * 1024
