"""Administrative business logic for managing users and ticket categories (WF-10)."""

from app.core.security import hash_password
from app.models.category import Category
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.category_repository import CategoryRepository
from app.repositories.user_repository import UserRepository

MIN_PASSWORD_LENGTH = 6
MAX_BCRYPT_BYTES = 72


class DomainValidationError(ValueError):
    """Raised when an administrative command violates domain invariants."""


class AdminService:
    """Provides user account administration and category dictionary management."""

    def __init__(
        self,
        *,
        user_repo: UserRepository,
        category_repo: CategoryRepository,
    ) -> None:
        self._user_repo = user_repo
        self._category_repo = category_repo

    def list_users(self) -> list[User]:
        """Return all user accounts ordered by ID."""
        return self._user_repo.list_all()

    def create_user(
        self,
        *,
        email: str,
        full_name: str,
        password: str,
        role: UserRole,
    ) -> User:
        """Create a new active user account with a bcrypt-hashed password."""
        normalized_email = email.strip().lower()
        cleaned_name = full_name.strip()

        if not normalized_email or "@" not in normalized_email:
            raise DomainValidationError("A valid email address is required.")
        if not cleaned_name:
            raise DomainValidationError("Full name cannot be empty.")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise DomainValidationError(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
            )
        if len(password.encode("utf-8")) > MAX_BCRYPT_BYTES:
            raise DomainValidationError("Password exceeds the 72-byte bcrypt limit.")
        if self._user_repo.get_by_email(normalized_email) is not None:
            raise DomainValidationError(f"User with email {normalized_email!r} already exists.")

        user = User(
            email=normalized_email,
            full_name=cleaned_name,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        return self._user_repo.create(user)

    def update_user_role(self, *, user_id: int, role: UserRole, actor: User) -> User:
        """Change a user's RBAC role while preventing an admin from demoting themselves."""
        user = self._require_user(user_id)
        if user.id == actor.id and role != UserRole.ADMIN:
            raise DomainValidationError("Administrators cannot revoke their own ADMIN role.")
        user.role = role
        return self._user_repo.update(user)

    def toggle_user_active(self, *, user_id: int, actor: User) -> User:
        """Block or unblock a user account while protecting the acting admin's own account."""
        user = self._require_user(user_id)
        if user.id == actor.id:
            raise DomainValidationError("Administrators cannot deactivate their own account.")
        user.is_active = not user.is_active
        return self._user_repo.update(user)

    def list_categories(self, *, active_only: bool = False) -> list[Category]:
        """Return categories ordered alphabetically."""
        return self._category_repo.list_all(active_only=active_only)

    def create_category(self, *, name: str, description: str = "") -> Category:
        """Add a new active ticket category with uniqueness validation."""
        cleaned_name = name.strip()
        if not cleaned_name:
            raise DomainValidationError("Category name cannot be empty.")
        if self._category_repo.get_by_name(cleaned_name) is not None:
            raise DomainValidationError(f"Category {cleaned_name!r} already exists.")

        category = Category(
            name=cleaned_name,
            description=description.strip(),
            is_active=True,
        )
        return self._category_repo.create(category)

    def update_category(
        self,
        *,
        category_id: int,
        name: str,
        description: str = "",
    ) -> Category:
        """Update a category's name and description while preserving uniqueness."""
        category = self._require_category(category_id)
        cleaned_name = name.strip()
        if not cleaned_name:
            raise DomainValidationError("Category name cannot be empty.")

        existing = self._category_repo.get_by_name(cleaned_name)
        if existing is not None and existing.id != category.id:
            raise DomainValidationError(f"Category {cleaned_name!r} already exists.")

        category.name = cleaned_name
        category.description = description.strip()
        return self._category_repo.update(category)

    def toggle_category_active(self, *, category_id: int) -> Category:
        """Enable or disable a category without breaking historical tickets."""
        category = self._require_category(category_id)
        category.is_active = not category.is_active
        return self._category_repo.update(category)

    def _require_user(self, user_id: int) -> User:
        user = self._user_repo.get_by_id(user_id)
        if user is None:
            raise DomainValidationError(f"User #{user_id} was not found.")
        return user

    def _require_category(self, category_id: int) -> Category:
        category = self._category_repo.get_by_id(category_id)
        if category is None:
            raise DomainValidationError(f"Category #{category_id} was not found.")
        return category
