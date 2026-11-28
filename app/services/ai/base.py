"""Abstract Strategy/Adapter interface and shared prompt helpers for AI providers."""

from abc import ABC, abstractmethod

from app.schemas.ai import AIAnalysisResult, SimilarTicketDTO


class AIProviderError(RuntimeError):
    """Uniform exception raised when an AI backend fails, times out, or returns invalid data."""


class AIProvider(ABC):
    """Abstract interface decoupling TicketService from concrete LLM/embedding vendors."""

    @abstractmethod
    def generate_embedding(self, text: str) -> list[float]:
        """Convert ticket problem text into a dense embedding vector."""

    @abstractmethod
    def analyze_and_advise(
        self,
        title: str,
        description: str,
        categories: list[str],
        similar_tickets: list[SimilarTicketDTO],
    ) -> AIAnalysisResult:
        """Classify a ticket and produce RAG-grounded troubleshooting advice in a single LLM call."""


def build_analysis_prompts(
    title: str,
    description: str,
    categories: list[str],
    similar_tickets: list[SimilarTicketDTO],
) -> tuple[str, str]:
    """Build consistent system and user prompts shared across all AIProvider adapters."""
    categories_text = ", ".join(categories) if categories else "Inne"

    system_prompt = (
        "You are an experienced IT Helpdesk L1/L2 support assistant.\n"
        "Analyze the user's ticket and return ONLY a JSON object matching the required schema:\n"
        f"- category_name: choose strictly one category from [{categories_text}].\n"
        "- priority: choose strictly one of LOW, MEDIUM, HIGH, CRITICAL.\n"
        "- suggested_solution: provide concise, numbered self-service troubleshooting steps "
        "in the same language as the ticket (use Polish for Polish tickets).\n"
        "- used_rag_ticket_ids: list ONLY integer IDs from the provided historical RAG tickets "
        "that you actually relied on, or [] if none were relevant.\n"
        "Never invent facts or ticket IDs that were not provided."
    )

    if similar_tickets:
        rag_blocks = [
            (
                f"Ticket #{item.ticket_id} (similarity={item.similarity:.2f}, "
                f"category={item.category_name or 'N/A'}):\n"
                f"Problem: {item.title} — {item.description}\n"
                f"Verified resolution: {item.final_resolution}"
            )
            for item in similar_tickets
        ]
        rag_section = "\n\n".join(rag_blocks)
    else:
        rag_section = "No matching historical tickets found in the RAG knowledge base."

    user_prompt = (
        f"New IT Helpdesk ticket:\n"
        f"Title: {title}\n"
        f"Description: {description}\n\n"
        f"Historical RAG knowledge base matches:\n{rag_section}"
    )
    return system_prompt, user_prompt


def filter_valid_rag_ids(
    reported_ids: list[int],
    similar_tickets: list[SimilarTicketDTO],
) -> list[int]:
    """Drop any hallucinated ticket IDs not present in the retrieved RAG context."""
    allowed = {ticket.ticket_id for ticket in similar_tickets}
    seen: set[int] = set()
    cleaned: list[int] = []
    for ticket_id in reported_ids:
        if ticket_id in allowed and ticket_id not in seen:
            seen.add(ticket_id)
            cleaned.append(ticket_id)
    return cleaned
