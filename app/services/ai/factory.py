"""Factory selecting the active AIProvider implementation based on application settings."""

from app.core.config import Settings, settings
from app.services.ai.base import AIProvider
from app.services.ai.ollama_provider import OllamaProvider
from app.services.ai.openai_provider import OpenAIProvider


def create_ai_provider(config: Settings | None = None) -> AIProvider | None:
    """Return the configured AIProvider adapter, or ``None`` when AI is disabled."""
    cfg = config or settings

    if cfg.ai_provider == "disabled":
        return None

    if cfg.ai_provider == "ollama":
        return OllamaProvider(
            base_url=cfg.ollama_base_url,
            chat_model=cfg.ollama_chat_model,
            embed_model=cfg.ollama_embed_model,
            expected_dim=cfg.ollama_embed_dim,
            timeout_seconds=cfg.ai_timeout_seconds,
        )

    if cfg.ai_provider == "openai":
        return OpenAIProvider(
            api_key=cfg.openai_api_key,
            chat_model=cfg.openai_chat_model,
            embed_model=cfg.openai_embed_model,
            expected_dim=cfg.openai_embed_dim,
            timeout_seconds=cfg.ai_timeout_seconds,
        )

    raise ValueError(f"Unsupported AI_PROVIDER value: {cfg.ai_provider!r}")
