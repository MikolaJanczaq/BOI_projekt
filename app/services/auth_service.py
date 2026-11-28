"""Authentication and active-session user validation business logic."""

from app.core.security import verify_password
from app.models.user import User
from app.repositories.user_repository import UserRepository


class AuthenticationError(ValueError):
    """Raised when login credentials do not match any user."""


class AccountDisabledError(PermissionError):
    """Raised when an authenticated user's account has been deactivated (WF-10)."""


class AuthService:
    """Handles credential verification and active-account checks for session auth."""

    def __init__(self, user_repo: UserRepository) -> None:
        self._user_repo = user_repo

    def authenticate(self, email: str, password: str) -> User:
        """Validate email and password and ensure the account is active."""
        user = self._user_repo.get_by_email(email)
        if user is None or not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid email or password.")

        if not user.is_active:
            raise AccountDisabledError("This user account has been deactivated.")

        return user

    def get_active_user(self, user_id: int) -> User | None:
        """Resolve a session user ID only if the account still exists and is active."""
        user = self._user_repo.get_by_id(user_id)
        if user is None or not user.is_active:
            return None
        return user
