"""SQLAlchemy repository for Ticket queries and pgvector cosine similarity RAG search."""

from enum import StrEnum

from sqlalchemy import case, select
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from app.models.category import Category
from app.models.comment import Comment
from app.models.enums import TicketPriority, TicketStatus
from app.models.ticket import Ticket
from app.models.user import User


class TicketSortField(StrEnum):
    """Whitelisted ticket columns supported for list sorting."""

    ID = "id"
    CATEGORY = "category"
    STATUS = "status"
    PRIORITY = "priority"
    AUTHOR = "author"
    ASSIGNED_TO = "assigned_to"
    CREATED_AT = "created_at"


class SortDirection(StrEnum):
    """Ordering direction for list queries."""

    ASC = "asc"
    DESC = "desc"


_STATUS_ORDER = case(
    (Ticket.status == TicketStatus.NEW, 1),
    (Ticket.status == TicketStatus.IN_PROGRESS, 2),
    (Ticket.status == TicketStatus.RESOLVED_BY_AI, 3),
    (Ticket.status == TicketStatus.RESOLVED, 4),
    (Ticket.status == TicketStatus.CLOSED, 5),
    else_=99,
)

_PRIORITY_ORDER = case(
    (Ticket.priority == TicketPriority.LOW, 1),
    (Ticket.priority == TicketPriority.MEDIUM, 2),
    (Ticket.priority == TicketPriority.HIGH, 3),
    (Ticket.priority == TicketPriority.CRITICAL, 4),
    else_=0,
)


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
        sort_by: TicketSortField = TicketSortField.CREATED_AT,
        sort_dir: SortDirection = SortDirection.DESC,
    ) -> list[Ticket]:
        """Return filtered and sorted tickets with eager-loaded relations."""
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

        if sort_by == TicketSortField.CATEGORY:
            stmt = stmt.outerjoin(Category, Ticket.category_id == Category.id)
            primary_expr = Category.name
        elif sort_by == TicketSortField.AUTHOR:
            author_alias = aliased(User)
            stmt = stmt.outerjoin(author_alias, Ticket.author_id == author_alias.id)
            primary_expr = author_alias.full_name
        elif sort_by == TicketSortField.ASSIGNED_TO:
            assignee_alias = aliased(User)
            stmt = stmt.outerjoin(assignee_alias, Ticket.assigned_to_id == assignee_alias.id)
            primary_expr = assignee_alias.full_name
        else:
            sort_column_map = {
                TicketSortField.ID: Ticket.id,
                TicketSortField.STATUS: _STATUS_ORDER,
                TicketSortField.PRIORITY: _PRIORITY_ORDER,
                TicketSortField.CREATED_AT: Ticket.created_at,
            }
            primary_expr = sort_column_map[sort_by]

        if sort_dir == SortDirection.ASC:
            stmt = stmt.order_by(primary_expr.asc().nulls_last(), Ticket.id.asc())
        else:
            stmt = stmt.order_by(primary_expr.desc().nulls_last(), Ticket.id.desc())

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
