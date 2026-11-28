"""SQLAlchemy repository for Category persistence and lookup queries."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.category import Category


class CategoryRepository:
    """Encapsulates all database queries for the ``categories`` table."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, category_id: int) -> Category | None:
        """Return a category by primary key, or ``None`` if not found."""
        return self._db.get(Category, category_id)

    def get_by_name(self, name: str) -> Category | None:
        """Return a category by name (case-insensitive)."""
        normalized = name.strip().lower()
        stmt = select(Category).where(func.lower(Category.name) == normalized)
        return self._db.scalar(stmt)

    def list_all(self, active_only: bool = False) -> list[Category]:
        """Return categories ordered alphabetically, optionally only active ones."""
        stmt = select(Category)
        if active_only:
            stmt = stmt.where(Category.is_active.is_(True))
        stmt = stmt.order_by(Category.name.asc())
        return list(self._db.scalars(stmt).all())

    def create(self, category: Category) -> Category:
        """Persist a new category record and return the refreshed entity."""
        self._db.add(category)
        self._db.commit()
        self._db.refresh(category)
        return category

    def update(self, category: Category) -> Category:
        """Commit modifications to an existing category record."""
        self._db.add(category)
        self._db.commit()
        self._db.refresh(category)
        return category
