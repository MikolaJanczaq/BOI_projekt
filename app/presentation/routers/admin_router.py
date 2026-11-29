"""Administrator routes for user account and category management."""

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.models.enums import UserRole
from app.models.user import User
from app.presentation.dependencies import (
    flash,
    get_admin_service,
    render_template,
    require_role,
)
from app.services import AdminService, DomainValidationError

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


def _map_user_error_code(exc: DomainValidationError) -> str:
    """Translate an AdminService user validation exception into a stable i18n code."""
    message = str(exc).lower()
    if "already exists" in message:
        return "admin.user_email_exists"
    if "at least" in message:
        return "admin.password_too_short"
    if "72-byte" in message:
        return "admin.password_too_long"
    if "revoke their own" in message:
        return "admin.cannot_demote_self"
    if "deactivate their own" in message:
        return "admin.cannot_deactivate_self"
    if "was not found" in message:
        return "admin.user_not_found"
    return "admin.user_invalid_input"


def _map_category_error_code(exc: DomainValidationError) -> str:
    """Translate an AdminService category validation exception into a stable i18n code."""
    message = str(exc).lower()
    if "already exists" in message:
        return "admin.category_exists"
    if "was not found" in message:
        return "admin.category_not_found"
    return "admin.category_invalid_input"


@router.get("/users", response_class=HTMLResponse)
def list_users_page(
    request: Request,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Render the user administration view."""
    users = admin_service.list_users()
    return render_template(
        request,
        "admin/users.html",
        current_user=current_user,
        context={"users": users},
    )


@router.post("/users")
def create_user_submit(
    request: Request,
    email: str = Form(default=""),
    full_name: str = Form(default=""),
    password: str = Form(default=""),
    role: str = Form(default=UserRole.REPORTER.value),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Create a new user account and apply PRG redirect."""
    try:
        parsed_role = UserRole(role)
        user = admin_service.create_user(
            email=email,
            full_name=full_name,
            password=password,
            role=parsed_role,
        )
    except ValueError as exc:
        code = (
            _map_user_error_code(exc)
            if isinstance(exc, DomainValidationError)
            else "admin.user_invalid_input"
        )
        flash(request, code, category="danger")
        return RedirectResponse(url="/admin/users", status_code=303)

    flash(request, "admin.user_created", category="success", email=user.email)
    return RedirectResponse(url="/admin/users", status_code=303)


@router.post("/users/{user_id}/role")
def update_user_role_submit(
    user_id: int,
    request: Request,
    role: str = Form(...),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Change a user's access role while protecting the active admin's own role."""
    try:
        parsed_role = UserRole(role)
        user = admin_service.update_user_role(
            user_id=user_id,
            role=parsed_role,
            actor=current_user,
        )
    except ValueError as exc:
        code = (
            _map_user_error_code(exc)
            if isinstance(exc, DomainValidationError)
            else "admin.user_invalid_input"
        )
        flash(request, code, category="danger")
        return RedirectResponse(url="/admin/users", status_code=303)

    flash(request, "admin.user_role_updated", category="success", email=user.email)
    return RedirectResponse(url="/admin/users", status_code=303)


@router.post("/users/{user_id}/toggle-active")
def toggle_user_active_submit(
    user_id: int,
    request: Request,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Activate or deactivate a user account."""
    try:
        user = admin_service.toggle_user_active(
            user_id=user_id,
            actor=current_user,
        )
    except DomainValidationError as exc:
        flash(request, _map_user_error_code(exc), category="danger")
        return RedirectResponse(url="/admin/users", status_code=303)

    code = "admin.user_activated" if user.is_active else "admin.user_deactivated"
    category = "success" if user.is_active else "warning"
    flash(request, code, category=category, email=user.email)
    return RedirectResponse(url="/admin/users", status_code=303)


@router.get("/categories", response_class=HTMLResponse)
def list_categories_page(
    request: Request,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Render the ticket category management view."""
    categories = admin_service.list_categories(active_only=False)
    return render_template(
        request,
        "admin/categories.html",
        current_user=current_user,
        context={"categories": categories},
    )


@router.post("/categories")
def create_category_submit(
    request: Request,
    name: str = Form(default=""),
    description: str = Form(default=""),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Create a new ticket category and apply PRG redirect."""
    try:
        category = admin_service.create_category(name=name, description=description)
    except DomainValidationError as exc:
        flash(request, _map_category_error_code(exc), category="danger")
        return RedirectResponse(url="/admin/categories", status_code=303)

    flash(request, "admin.category_created", category="success", name=category.name)
    return RedirectResponse(url="/admin/categories", status_code=303)


@router.post("/categories/{category_id}/edit")
def edit_category_submit(
    category_id: int,
    request: Request,
    name: str = Form(default=""),
    description: str = Form(default=""),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Update an existing category's name and description."""
    try:
        category = admin_service.update_category(
            category_id=category_id,
            name=name,
            description=description,
        )
    except DomainValidationError as exc:
        flash(request, _map_category_error_code(exc), category="danger")
        return RedirectResponse(url="/admin/categories", status_code=303)

    flash(request, "admin.category_updated", category="success", name=category.name)
    return RedirectResponse(url="/admin/categories", status_code=303)


@router.post("/categories/{category_id}/toggle-active")
def toggle_category_active_submit(
    category_id: int,
    request: Request,
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Activate or deactivate a category without breaking existing ticket references."""
    try:
        category = admin_service.toggle_category_active(category_id=category_id)
    except DomainValidationError as exc:
        flash(request, _map_category_error_code(exc), category="danger")
        return RedirectResponse(url="/admin/categories", status_code=303)

    code = "admin.category_activated" if category.is_active else "admin.category_deactivated"
    category_alert = "success" if category.is_active else "warning"
    flash(request, code, category=category_alert, name=category.name)
    return RedirectResponse(url="/admin/categories", status_code=303)
