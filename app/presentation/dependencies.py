"""FastAPI dependencies, RBAC guards, i18n flash messaging, and Jinja2 UI helpers."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.user import User
from app.repositories import (
    CategoryRepository,
    CommentRepository,
    TicketRepository,
    UserRepository,
)
from app.services import AdminService, AuthService, TicketService
from app.services.ai import create_ai_provider

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
SESSION_USER_ID_KEY = "user_id"
SESSION_FLASH_KEY = "_flashes"

# Bootstrap CSS badge classes (language-neutral presentation metadata).
ROLE_BADGES: dict[str, str] = {
    UserRole.REPORTER.value: "bg-secondary",
    UserRole.TECHNICIAN.value: "bg-primary",
    UserRole.ADMIN.value: "bg-dark",
}

STATUS_BADGES: dict[str, str] = {
    TicketStatus.NEW.value: "bg-primary",
    TicketStatus.IN_PROGRESS.value: "bg-warning text-dark",
    TicketStatus.RESOLVED_BY_AI.value: "bg-info text-dark",
    TicketStatus.RESOLVED.value: "bg-success",
    TicketStatus.CLOSED.value: "bg-secondary",
}

PRIORITY_BADGES: dict[str, str] = {
    TicketPriority.LOW.value: "bg-secondary",
    TicketPriority.MEDIUM.value: "bg-info text-dark",
    TicketPriority.HIGH.value: "bg-warning text-dark",
    TicketPriority.CRITICAL.value: "bg-danger",
}


class LoginRequiredRedirect(Exception):
    """Raised when an anonymous visitor accesses a protected route."""


class RoleForbiddenError(Exception):
    """Raised when an authenticated user lacks the required RBAC role."""


def _enum_key(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _create_templates() -> Jinja2Templates:
    engine = Jinja2Templates(directory=str(TEMPLATES_DIR))
    engine.env.filters["role_badge"] = lambda v: ROLE_BADGES.get(_enum_key(v), "bg-secondary")
    engine.env.filters["status_badge"] = lambda v: STATUS_BADGES.get(_enum_key(v), "bg-secondary")
    engine.env.filters["priority_badge"] = lambda v: PRIORITY_BADGES.get(
        _enum_key(v), "bg-secondary"
    )
    engine.env.globals["UserRole"] = UserRole
    engine.env.globals["TicketStatus"] = TicketStatus
    engine.env.globals["TicketPriority"] = TicketPriority
    engine.env.globals["ai_provider_code"] = settings.ai_provider
    return engine


templates = _create_templates()


def flash(
    request: Request,
    code: str,
    category: str = "info",
    **params: Any,
) -> None:
    """Queue a one-time i18n message code in the signed session cookie (PRG pattern)."""
    flashes: list[dict[str, Any]] = list(request.session.get(SESSION_FLASH_KEY, []))
    flashes.append({"code": code, "category": category, "params": params})
    request.session[SESSION_FLASH_KEY] = flashes


def consume_flashes(request: Request) -> list[dict[str, Any]]:
    """Pop all pending flash messages from the session so they render exactly once."""
    return list(request.session.pop(SESSION_FLASH_KEY, []))


def render_template(
    request: Request,
    template_name: str,
    *,
    current_user: User | None = None,
    context: dict[str, Any] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """Render a Jinja2 template with standard navigation and flash context."""
    payload: dict[str, Any] = {
        "current_user": current_user,
        "flashes": consume_flashes(request),
    }
    if context:
        payload.update(context)
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=payload,
        status_code=status_code,
    )


def get_auth_service(db: Session = Depends(get_db)) -> AuthService:
    """Wire AuthService with a request-scoped UserRepository."""
    return AuthService(UserRepository(db))


def get_ticket_service(db: Session = Depends(get_db)) -> TicketService:
    """Wire TicketService with repositories and the configured AIProvider adapter."""
    return TicketService(
        ticket_repo=TicketRepository(db),
        category_repo=CategoryRepository(db),
        comment_repo=CommentRepository(db),
        ai_provider=create_ai_provider(settings),
        config=settings,
    )


def get_admin_service(db: Session = Depends(get_db)) -> AdminService:
    """Wire AdminService with user and category repositories."""
    return AdminService(
        user_repo=UserRepository(db),
        category_repo=CategoryRepository(db),
    )


def get_optional_current_user(
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
) -> User | None:
    """Resolve the active logged-in user from the signed HttpOnly session cookie."""
    raw_user_id = request.session.get(SESSION_USER_ID_KEY)
    if not isinstance(raw_user_id, int):
        return None

    user = auth_service.get_active_user(raw_user_id)
    if user is None:
        request.session.clear()
        return None
    return user


def get_current_user(
    user: User | None = Depends(get_optional_current_user),
) -> User:
    """Require an authenticated, active user or trigger a redirect to /login."""
    if user is None:
        raise LoginRequiredRedirect()
    return user


def require_role(*allowed_roles: UserRole) -> Callable[..., User]:
    """Dependency factory enforcing RBAC membership in one of ``allowed_roles``."""

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise RoleForbiddenError("Insufficient permissions for this resource.")
        return user

    return _dependency
