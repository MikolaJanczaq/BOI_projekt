"""Pydantic contracts for RAG context retrieval and structured LLM output."""

from pydantic import BaseModel, Field

from app.models.enums import TicketPriority


class SimilarTicketDTO(BaseModel):
    """Lightweight transfer object representing a matching historical RAG ticket."""

    ticket_id: int
    title: str
    description: str
    final_resolution: str
    category_name: str | None = None
    similarity: float = Field(ge=0.0, le=1.0)


class AIAnalysisResult(BaseModel):
    """Structured output returned by a single LLM classification and advisory call."""

    category_name: str = Field(
        description="Exact category name selected from the provided list of active categories."
    )
    priority: TicketPriority = Field(
        description="Assigned priority level: LOW, MEDIUM, HIGH, or CRITICAL."
    )
    suggested_solution: str = Field(
        min_length=5,
        description="Clear, step-by-step self-service troubleshooting advice for the reporter.",
    )
    used_rag_ticket_ids: list[int] = Field(
        default_factory=list,
        description="IDs of similar historical tickets actually used to compose the advice.",
    )
