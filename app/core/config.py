"""Application settings with profile-based database and embedding dimension selection."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

AIProviderName = Literal["ollama", "openai", "disabled"]


class Settings(BaseSettings):
    """Centralized configuration loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Active AI profile switch
    ai_provider: AIProviderName = Field(default="ollama")

    # AI & RAG parameters
    ai_timeout_seconds: float = Field(default=15.0, gt=0)
    rag_similarity_threshold: float = Field(default=0.55, ge=0.0, le=1.0)
    rag_top_k: int = Field(default=3, ge=1, le=20)

    # Session signing key (HttpOnly cookie via SessionMiddleware)
    secret_key: str = Field(default="change-me-to-a-random-secret-key")

    # Isolated databases per AI provider profile inside one PostgreSQL container
    ollama_database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/helpdesk_ollama"
    )
    openai_database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/helpdesk_openai"
    )

    # Ollama profile settings (DEV - 768 dims)
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_chat_model: str = Field(default="llama3.2:3b")
    ollama_embed_model: str = Field(default="nomic-embed-text")
    ollama_embed_dim: int = Field(default=768, gt=0)

    # OpenAI profile settings (DEMO - 1536 dims)
    openai_api_key: str = Field(default="")
    openai_chat_model: str = Field(default="gpt-4o-mini")
    openai_embed_model: str = Field(default="text-embedding-3-small")
    openai_embed_dim: int = Field(default=1536, gt=0)

    @property
    def database_url(self) -> str:
        """Return the active database URL matching the selected AI profile."""
        if self.ai_provider == "openai":
            return self.openai_database_url
        return self.ollama_database_url

    @property
    def embedding_dim(self) -> int:
        """Return the active vector dimension matching the selected AI profile."""
        if self.ai_provider == "openai":
            return self.openai_embed_dim
        return self.ollama_embed_dim


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton instance of application settings."""
    return Settings()


settings: Settings = get_settings()
