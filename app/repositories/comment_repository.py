"""SQLAlchemy repository for Comment persistence and thread queries."""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.comment import Comment


class CommentRepository:
    """Encapsulates all database queries for the ``comments`` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_by_ticket(self, ticket_id: int) -> list[Comment]:
        """Return all comments for a ticket ordered chronologically."""
        stmt = (
            select(Comment)
            .options(joinedload(Comment.author))
            .where(Comment.ticket_id == ticket_id)
            .order_by(Comment.created_at.asc(), Comment.id.asc())
        )
        return list(self._db.scalars(stmt).all())

    def create(self, comment: Comment) -> Comment:
        """Persist a new comment record and return the refreshed entity."""
        self._db.add(comment)
        self._db.commit()
        self._db.refresh(comment)
        return comment
