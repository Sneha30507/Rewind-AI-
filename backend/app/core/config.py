"""Application settings, read from environment variables (and a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ directory (two levels above this file: backend/app/core/config.py)
BASE_DIR = Path(__file__).resolve().parents[2]

_PLACEHOLDER_PREFIXES = ("replace-with", "change-me", "changeme", "your-secret")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Rewind AI API"
    app_version: str = "0.5.0"
    environment: str = "development"

    # Default: a SQLite file inside backend/. Works with no extra setup.
    database_url: str = f"sqlite:///{(BASE_DIR / 'rewind.db').as_posix()}"

    # Comma-separated string (simple to put in a .env file).
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # No default on purpose: the app refuses to start without a real secret.
    secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=1, le=60 * 24 * 7)

    # Brute-force protection for /api/auth/login: after this many FAILED attempts for the same
    # (client address, email) inside the window, further attempts get 429 until the window passes.
    login_max_failures: int = Field(default=5, ge=1, le=100)
    login_window_seconds: int = Field(default=900, ge=10, le=86400)

    # Phase 4 agent. Both are optional; the defaults work out of the box.
    agent_retry_delay_seconds: float = Field(default=0.5, ge=0, le=10)
    agent_max_running_tasks: int = Field(default=2, ge=1, le=10)

    # Phase 5: AI provider + Knowledge Vault (RAG). Keys live ONLY here (backend env), never in the frontend.
    # llm_provider: "none" (default, no AI answers) | "anthropic" | "openai" (any OpenAI-compatible chat API)
    llm_provider: str = "none"
    llm_model: str = ""  # empty = a sensible default for the chosen provider
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = Field(default=60, ge=5, le=300)

    # embedding_provider: "local" (offline keyword-hash vectors, NOT truly semantic) | "openai" (real semantic embeddings)
    embedding_provider: str = "local"
    embedding_model: str = "text-embedding-3-small"  # used by the "openai" provider
    knowledge_min_score: float | None = Field(default=None, ge=0, le=1)  # None = provider default

    knowledge_max_upload_mb: int = Field(default=10, ge=1, le=50)
    knowledge_max_documents_per_user: int = Field(default=100, ge=1, le=1000)
    knowledge_max_chunks_per_document: int = Field(default=2000, ge=10, le=20000)
    knowledge_chunk_chars: int = Field(default=1000, ge=200, le=4000)
    knowledge_chunk_overlap: int = Field(default=150, ge=0, le=1000)
    knowledge_top_k: int = Field(default=5, ge=1, le=20)

    @field_validator("llm_provider")
    @classmethod
    def llm_provider_known(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"none", "anthropic", "openai"}:
            raise ValueError("LLM_PROVIDER must be one of: none, anthropic, openai")
        return value

    @field_validator("embedding_provider")
    @classmethod
    def embedding_provider_known(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"local", "openai"}:
            raise ValueError("EMBEDDING_PROVIDER must be one of: local, openai")
        return value

    @field_validator("secret_key")
    @classmethod
    def secret_must_be_strong(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 characters. Generate one with: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        if value.lower().startswith(_PLACEHOLDER_PREFIXES):
            raise ValueError(
                "SECRET_KEY is still the placeholder from .env.example. "
                "Generate your own random value."
            )
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
