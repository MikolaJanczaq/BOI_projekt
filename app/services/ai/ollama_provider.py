"""Local Ollama adapter implementing AIProvider via HTTP REST endpoints."""

import httpx
from pydantic import ValidationError

from app.schemas.ai import AIAnalysisResult, SimilarTicketDTO
from app.services.ai.base import (
    AIProvider,
    AIProviderError,
    build_analysis_prompts,
    filter_valid_rag_ids,
)


class OllamaProvider(AIProvider):
    """Adapter communicating with a local Ollama server (DEV profile, 768 dims)."""

    def __init__(
        self,
        *,
        base_url: str,
        chat_model: str,
        embed_model: str,
        expected_dim: int,
        timeout_seconds: float,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._chat_model = chat_model
        self._embed_model = embed_model
        self._expected_dim = expected_dim
        self._timeout = httpx.Timeout(timeout_seconds)

    def generate_embedding(self, text: str) -> list[float]:
        """Request an embedding vector from Ollama (/api/embed with /api/embeddings fallback)."""
        try:
            with httpx.Client(base_url=self._base_url, timeout=self._timeout) as client:
                vector = self._request_embedding_vector(client, text)
        except httpx.HTTPError as exc:
            raise AIProviderError(f"Ollama embedding request failed: {exc}") from exc

        if len(vector) != self._expected_dim:
            raise AIProviderError(
                f"Ollama embedding dimension mismatch: expected {self._expected_dim}, "
                f"got {len(vector)}."
            )
        return vector

    def analyze_and_advise(
        self,
        title: str,
        description: str,
        categories: list[str],
        similar_tickets: list[SimilarTicketDTO],
    ) -> AIAnalysisResult:
        """Perform a single Ollama chat call constrained by AIAnalysisResult JSON Schema."""
        system_prompt, user_prompt = build_analysis_prompts(
            title=title,
            description=description,
            categories=categories,
            similar_tickets=similar_tickets,
        )
        payload = {
            "model": self._chat_model,
            "stream": False,
            "format": AIAnalysisResult.model_json_schema(),
            "options": {"temperature": 0.2},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        try:
            with httpx.Client(base_url=self._base_url, timeout=self._timeout) as client:
                response = client.post("/api/chat", json=payload)
                response.raise_for_status()
                content = response.json()["message"]["content"]
            result = AIAnalysisResult.model_validate_json(content)
        except (httpx.HTTPError, KeyError, ValueError, ValidationError) as exc:
            raise AIProviderError(f"Ollama analysis request failed: {exc}") from exc

        result.used_rag_ticket_ids = filter_valid_rag_ids(
            result.used_rag_ticket_ids,
            similar_tickets,
        )
        return result

    def _request_embedding_vector(self, client: httpx.Client, text: str) -> list[float]:
        """Support both modern /api/embed and legacy /api/embeddings Ollama endpoints."""
        response = client.post(
            "/api/embed",
            json={"model": self._embed_model, "input": text},
        )
        if response.status_code == 404:
            legacy = client.post(
                "/api/embeddings",
                json={"model": self._embed_model, "prompt": text},
            )
            legacy.raise_for_status()
            vector = legacy.json().get("embedding")
        else:
            response.raise_for_status()
            embeddings = response.json().get("embeddings") or []
            vector = embeddings[0] if embeddings else None

        if not isinstance(vector, list) or not vector:
            raise AIProviderError("Ollama returned an empty embedding vector.")
        return [float(value) for value in vector]
