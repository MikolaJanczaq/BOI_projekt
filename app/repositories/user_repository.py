"""SQLAlchemy repository for User persistence and lookup queries."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import UserRole
from app.models.user import User


class UserRepository:
    """Encapsulates all database queries for the ``users`` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, user_id: int) -> User | None:
        """Return a user by primary key, or ``None`` if not found."""
        return self._db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        """Return a user matching an email address (case-insensitive)."""
        normalized = email.strip().lower()
        stmt = select(User).where(func.lower(User.email) == normalized)
        return self._db.scalar(stmt)

    def list_all(self) -> list[User]:
        """Return all users ordered by ID."""
        stmt = select(User).order_by(User.id.asc())
        return list(self._db.scalars(stmt).all())

    def list_by_role(self, role: UserRole, active_only: bool = True) -> list[User]:
        """Return users with a given role, optionally filtering to active accounts."""
        stmt = select(User).where(User.role == role)
        if active_only:
            stmt = stmt.where(User.is_active.is_(True))
        stmt = stmt.order_by(User.full_name.asc())
        return list(self._db.scalars(stmt).all())

    def create(self, user: User) -> User:
        """Persist a new user record and return the refreshed entity."""
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user

    def update(self, user: User) -> User:
        """Commit modifications to an existing user record."""
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user
