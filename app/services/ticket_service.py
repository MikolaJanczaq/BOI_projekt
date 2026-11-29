"""Core ticket lifecycle, AI/RAG orchestration, and WNF-02 fallback logic."""

from datetime import datetime, timezone
import logging

from app.core.config import Settings, settings
from app.models.category import Category
from app.models.comment import Comment
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User
from app.repositories.category_repository import CategoryRepository
from app.repositories.comment_repository import CommentRepository
from app.repositories.ticket_repository import (
    SortDirection,
    TicketRepository,
    TicketSortField,
)
from app.schemas.ai import AIAnalysisResult, SimilarTicketDTO
from app.schemas.ticket import (
    CommentCreateInput,
    TicketCreateInput,
    TicketResolveInput,
    TicketUpdateInput,
)
from app.services.ai.base import AIProvider, AIProviderError

logger = logging.getLogger(__name__)

FALLBACK_CATEGORY_NAME = "Inne"
STAFF_ROLES = frozenset({UserRole.TECHNICIAN, UserRole.ADMIN})
TERMINAL_STATUSES = frozenset(
    {TicketStatus.RESOLVED, TicketStatus.CLOSED, TicketStatus.RESOLVED_BY_AI}
)


class TicketNotFoundError(LookupError):
    """Raised when a requested ticket does not exist."""


class TicketAccessDeniedError(PermissionError):
    """Raised when a user lacks RBAC permissions for a ticket operation."""


class TicketService:
    """Orchestrates ticket workflows (WF-02..WF-09) decoupled from HTTP and AI vendors."""

    def __init__(
        self,
        *,
        ticket_repo: TicketRepository,
        category_repo: CategoryRepository,
        comment_repo: CommentRepository,
        ai_provider: AIProvider | None = None,
        config: Settings | None = None,
    ) -> None:
        self._ticket_repo = ticket_repo
        self._category_repo = category_repo
        self._comment_repo = comment_repo
        self._ai_provider = ai_provider
        self._config = config or settings

    def create_with_ai_analysis(
        self,
        *,
        author: User,
        payload: TicketCreateInput,
    ) -> Ticket:
        """Create a ticket using the 3-step RAG pipeline with graceful fallback.

        Pipeline order (< 4s):
        1. Generate problem embedding (title + description).
        2. Query pgvector for top-K similar historical RAG tickets.
        3. Execute a single structured LLM call for category, priority, and advice.
        """
        active_categories = self._category_repo.list_all(active_only=True)
        problem_text = self._build_embedding_text(payload.title, payload.description)

        if self._ai_provider is not None:
            try:
                embedding, analysis = self._run_ai_pipeline(
                    payload=payload,
                    problem_text=problem_text,
                    active_categories=active_categories,
                )
                category_id = self._resolve_ai_category_id(
                    suggested_name=analysis.category_name,
                    manual_category_id=payload.manual_category_id,
                    active_categories=active_categories,
                )
                ticket = Ticket(
                    title=payload.title,
                    description=payload.description,
                    status=TicketStatus.NEW,
                    priority=analysis.priority,
                    category_id=category_id,
                    ai_suggested_solution=self._format_suggested_solution(analysis),
                    ai_fallback_used=False,
                    embedding=embedding,
                    author_id=author.id,
                )
                return self._ticket_repo.create(ticket)
            except AIProviderError as exc:
                logger.warning("AI pipeline failed; switching to graceful fallback: %s", exc)

        fallback_category_id = self._resolve_fallback_category_id(
            manual_category_id=payload.manual_category_id,
            active_categories=active_categories,
        )
        fallback_ticket = Ticket(
            title=payload.title,
            description=payload.description,
            status=TicketStatus.NEW,
            priority=TicketPriority.MEDIUM,
            category_id=fallback_category_id,
            ai_suggested_solution=None,
            ai_fallback_used=True,
            embedding=None,
            author_id=author.id,
        )
        return self._ticket_repo.create(fallback_ticket)

    def apply_ai_review_decision(
        self,
        *,
        ticket_id: int,
        actor: User,
        helped: bool,
    ) -> Ticket:
        """Record the reporter's self-service decision after viewing AI advice."""
        ticket = self._require_ticket(ticket_id)
        if ticket.author_id != actor.id and actor.role != UserRole.ADMIN:
            raise TicketAccessDeniedError("Only the ticket author can confirm AI self-service.")

        if helped:
            ticket.status = TicketStatus.RESOLVED_BY_AI
            ticket.resolved_at = datetime.now(timezone.utc)
            return self._ticket_repo.update(ticket)

        return ticket

    def list_tickets_for_user(
        self,
        *,
        actor: User,
        status: TicketStatus | None = None,
        priority: TicketPriority | None = None,
        sort_by: TicketSortField = TicketSortField.CREATED_AT,
        sort_dir: SortDirection = SortDirection.DESC,
    ) -> list[Ticket]:
        """Return filtered and sorted tickets visible to the actor."""
        author_filter = actor.id if actor.role == UserRole.REPORTER else None
        return self._ticket_repo.list_tickets(
            author_id=author_filter,
            status=status,
            priority=priority,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )

    def get_ticket_for_user(self, *, ticket_id: int, actor: User) -> Ticket:
        """Fetch ticket details while enforcing role-based ownership rules."""
        ticket = self._require_ticket(ticket_id)
        if actor.role == UserRole.REPORTER and ticket.author_id != actor.id:
            raise TicketAccessDeniedError("You can only view your own tickets.")
        return ticket

    def add_comment(
        self,
        *,
        ticket_id: int,
        actor: User,
        payload: CommentCreateInput,
    ) -> Comment:
        """Append a comment to a ticket accessible by the actor."""
        ticket = self.get_ticket_for_user(ticket_id=ticket_id, actor=actor)
        comment = Comment(
            ticket_id=ticket.id,
            author_id=actor.id,
            content=payload.content,
        )
        return self._comment_repo.create(comment)

    def assign_to_self(self, *, ticket_id: int, actor: User) -> Ticket:
        """Assign a ticket to the acting technician and move NEW tickets to IN_PROGRESS."""
        self._require_staff(actor)
        ticket = self._require_ticket(ticket_id)
        ticket.assigned_to_id = actor.id
        if ticket.status == TicketStatus.NEW:
            ticket.status = TicketStatus.IN_PROGRESS
        return self._ticket_repo.update(ticket)

    def update_ticket(
        self,
        *,
        ticket_id: int,
        actor: User,
        payload: TicketUpdateInput,
    ) -> Ticket:
        """Update ticket status, priority, and category."""
        self._require_staff(actor)
        ticket = self._require_ticket(ticket_id)

        if payload.category_id is not None:
            category = self._category_repo.get_by_id(payload.category_id)
            if category is None:
                raise ValueError(f"Category {payload.category_id} does not exist.")

        ticket.status = payload.status
        ticket.priority = payload.priority
        ticket.category_id = payload.category_id

        if payload.status in TERMINAL_STATUSES:
            if ticket.resolved_at is None:
                ticket.resolved_at = datetime.now(timezone.utc)
        else:
            ticket.resolved_at = None

        return self._ticket_repo.update(ticket)

    def resolve_ticket(
        self,
        *,
        ticket_id: int,
        actor: User,
        payload: TicketResolveInput,
    ) -> Ticket:
        """Save the final technician resolution and optionally index the ticket in RAG."""
        self._require_staff(actor)
        ticket = self._require_ticket(ticket_id)

        ticket.final_resolution = payload.final_resolution
        ticket.status = TicketStatus.RESOLVED
        ticket.resolved_at = datetime.now(timezone.utc)
        if ticket.assigned_to_id is None:
            ticket.assigned_to_id = actor.id

        if payload.index_in_rag:
            if ticket.embedding is None and self._ai_provider is not None:
                problem_text = self._build_embedding_text(ticket.title, ticket.description)
                try:
                    ticket.embedding = self._ai_provider.generate_embedding(problem_text)
                except AIProviderError as exc:
                    logger.warning(
                        "Failed to generate RAG embedding while resolving ticket #%s: %s",
                        ticket.id,
                        exc,
                    )
            ticket.is_indexed_in_rag = ticket.embedding is not None
        else:
            ticket.is_indexed_in_rag = False

        return self._ticket_repo.update(ticket)

    def _run_ai_pipeline(
        self,
        *,
        payload: TicketCreateInput,
        problem_text: str,
        active_categories: list[Category],
    ) -> tuple[list[float], AIAnalysisResult]:
        assert self._ai_provider is not None
        embedding = self._ai_provider.generate_embedding(problem_text)
        matches = self._ticket_repo.find_similar_rag_tickets(
            embedding,
            top_k=self._config.rag_top_k,
            min_similarity=self._config.rag_similarity_threshold,
        )
        similar_dtos = [
            SimilarTicketDTO(
                ticket_id=matched_ticket.id,
                title=matched_ticket.title,
                description=matched_ticket.description,
                final_resolution=matched_ticket.final_resolution or "",
                category_name=matched_ticket.category.name if matched_ticket.category else None,
                similarity=score,
            )
            for matched_ticket, score in matches
        ]
        analysis = self._ai_provider.analyze_and_advise(
            title=payload.title,
            description=payload.description,
            categories=[category.name for category in active_categories],
            similar_tickets=similar_dtos,
        )
        return embedding, analysis

    @staticmethod
    def _build_embedding_text(title: str, description: str) -> str:
        """Concatenate title and description for semantic problem indexing."""
        return f"{title.strip()}\n{description.strip()}"

    @staticmethod
    def _format_suggested_solution(analysis: AIAnalysisResult) -> str:
        """Append referenced RAG ticket IDs at the end of the suggested solution text."""
        solution = analysis.suggested_solution.strip()
        if not analysis.used_rag_ticket_ids:
            return solution
        refs = ", ".join(f"#{ticket_id}" for ticket_id in analysis.used_rag_ticket_ids)
        return f"{solution}\n\nŹródła RAG: {refs}"

    def _resolve_ai_category_id(
        self,
        *,
        suggested_name: str,
        manual_category_id: int | None,
        active_categories: list[Category],
    ) -> int | None:
        normalized = suggested_name.strip().lower()
        for category in active_categories:
            if category.name.strip().lower() == normalized:
                return category.id
        return self._resolve_fallback_category_id(manual_category_id, active_categories)

    @staticmethod
    def _resolve_fallback_category_id(
        manual_category_id: int | None,
        active_categories: list[Category],
    ) -> int | None:
        active_ids = {category.id for category in active_categories}
        if manual_category_id is not None and manual_category_id in active_ids:
            return manual_category_id
        for category in active_categories:
            if category.name.strip().lower() == FALLBACK_CATEGORY_NAME.lower():
                return category.id
        return None

    def _require_ticket(self, ticket_id: int) -> Ticket:
        ticket = self._ticket_repo.get_by_id(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(f"Ticket #{ticket_id} was not found.")
        return ticket

    @staticmethod
    def _require_staff(actor: User) -> None:
        if actor.role not in STAFF_ROLES:
            raise TicketAccessDeniedError("This action requires TECHNICIAN or ADMIN role.")
