"""SQLAlchemy repository for Ticket queries and pgvector cosine similarity RAG search."""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.comment import Comment
from app.models.enums import TicketPriority, TicketStatus
from app.models.ticket import Ticket


class TicketRepository:
    """Encapsulates all SQL and pgvector queries for the ``tickets`` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, ticket_id: int) -> Ticket | None:
        """Return a ticket with eager-loaded author, assignee, category, and comments."""
        stmt = (
            select(Ticket)
            .options(
                joinedload(Ticket.author),
                joinedload(Ticket.assigned_to),
                joinedload(Ticket.category),
                selectinload(Ticket.comments).joinedload(Comment.author),
            )
            .where(Ticket.id == ticket_id)
        )
        return self._db.scalar(stmt)

    def list_tickets(
        self,
        *,
        author_id: int | None = None,
        status: TicketStatus | None = None,
        priority: TicketPriority | None = None,
        category_id: int | None = None,
        assigned_to_id: int | None = None,
    ) -> list[Ticket]:
        """Return filtered tickets ordered newest-first with eager-loaded relations."""
        stmt = select(Ticket).options(
            joinedload(Ticket.author),
            joinedload(Ticket.assigned_to),
            joinedload(Ticket.category),
        )
        if author_id is not None:
            stmt = stmt.where(Ticket.author_id == author_id)
        if status is not None:
            stmt = stmt.where(Ticket.status == status)
        if priority is not None:
            stmt = stmt.where(Ticket.priority == priority)
        if category_id is not None:
            stmt = stmt.where(Ticket.category_id == category_id)
        if assigned_to_id is not None:
            stmt = stmt.where(Ticket.assigned_to_id == assigned_to_id)

        stmt = stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc())
        return list(self._db.scalars(stmt).unique().all())

    def create(self, ticket: Ticket) -> Ticket:
        """Persist a new ticket record and return the refreshed entity."""
        self._db.add(ticket)
        self._db.commit()
        self._db.refresh(ticket)
        return ticket

    def update(self, ticket: Ticket) -> Ticket:
        """Commit modifications to an existing ticket record."""
        self._db.add(ticket)
        self._db.commit()
        self._db.refresh(ticket)
        return ticket

    def find_similar_rag_tickets(
        self,
        query_embedding: list[float],
        *,
        top_k: int = 3,
        min_similarity: float = 0.55,
    ) -> list[tuple[Ticket, float]]:
        """Find top-K RAG-indexed historical tickets using pgvector cosine similarity.

        pgvector's ``cosine_distance`` returns values in ``[0, 2]`` where ``0`` means
        identical direction, so cosine similarity equals ``1.0 - cosine_distance``.
        """
        distance_expr = Ticket.embedding.cosine_distance(query_embedding)
        max_distance = 1.0 - min_similarity

        stmt = (
            select(Ticket, distance_expr.label("distance"))
            .options(joinedload(Ticket.category))
            .where(
                Ticket.is_indexed_in_rag.is_(True),
                Ticket.embedding.is_not(None),
                Ticket.final_resolution.is_not(None),
                distance_expr <= max_distance,
            )
            .order_by(distance_expr.asc())
            .limit(top_k)
        )

        rows = self._db.execute(stmt).all()
        return [(ticket, round(1.0 - float(distance), 4)) for ticket, distance in rows]
