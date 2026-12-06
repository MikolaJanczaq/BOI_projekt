"""OpenAI API adapter implementing AIProvider with Structured Outputs."""

from typing import Any

from openai import OpenAI, OpenAIError
from pydantic import ValidationError

from app.schemas.ai import AIAnalysisResult, SimilarTicketDTO
from app.services.ai.base import (
    AIProvider,
    AIProviderError,
    build_analysis_prompts,
    filter_valid_rag_ids,
)


class OpenAIProvider(AIProvider):
    """Adapter communicating with OpenAI API (DEMO/PROD profile, 1536 dims)."""

    def __init__(
        self,
        *,
        api_key: str,
        chat_model: str,
        embed_model: str,
        expected_dim: int,
        timeout_seconds: float,
    ) -> None:
        self._api_key = api_key.strip()
        self._chat_model = chat_model
        self._embed_model = embed_model
        self._expected_dim = expected_dim
        self._timeout_seconds = timeout_seconds

    def generate_embedding(self, text: str) -> list[float]:
        """Request an embedding vector from OpenAI Embeddings API."""
        client = self._build_client()
        try:
            response = client.embeddings.create(
                model=self._embed_model,
                input=text,
            )
            vector = [float(value) for value in response.data[0].embedding]
        except (OpenAIError, IndexError, ValueError) as exc:
            raise AIProviderError(f"OpenAI embedding request failed: {exc}") from exc

        if len(vector) != self._expected_dim:
            raise AIProviderError(
                f"OpenAI embedding dimension mismatch: expected {self._expected_dim}, "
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
        """Perform a single OpenAI Structured Outputs call returning AIAnalysisResult."""
        client = self._build_client()
        system_prompt, user_prompt = build_analysis_prompts(
            title=title,
            description=description,
            categories=categories,
            similar_tickets=similar_tickets,
        )

        try:
            completion = client.chat.completions.parse(
                model=self._chat_model,
                response_format=AIAnalysisResult,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                **self._build_completion_options(),
            )
            parsed = completion.choices[0].message.parsed
            if parsed is None:
                raise AIProviderError("OpenAI returned an empty structured response.")
        except (OpenAIError, IndexError, ValidationError) as exc:
            raise AIProviderError(f"OpenAI analysis request failed: {exc}") from exc

        parsed.used_rag_ticket_ids = filter_valid_rag_ids(
            parsed.used_rag_ticket_ids,
            similar_tickets,
        )
        return parsed

    def _build_completion_options(self) -> dict[str, Any]:
        """Return model-compatible sampling or reasoning options for Chat Completions."""
        model = self._chat_model.strip().lower()
        if model.startswith(("gpt-6", "gpt-5.2", "gpt-5.4")):
            return {"reasoning_effort": "none"}
        if model.startswith("gpt-5"):
            return {"reasoning_effort": "minimal"}
        if model.startswith(("o1", "o3", "o4")):
            return {"reasoning_effort": "low"}
        return {"temperature": 0.2}

    def _build_client(self) -> OpenAI:
        """Instantiate an OpenAI client with strict timeout and zero silent retries (WNF-01)."""
        if not self._api_key or self._api_key == "sk-...":
            raise AIProviderError("OPENAI_API_KEY is missing or still set to a placeholder.")
        return OpenAI(
            api_key=self._api_key,
            timeout=self._timeout_seconds,
            max_retries=0,
        )
