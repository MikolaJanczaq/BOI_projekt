"""Ticket web routes: listing, AI creation, self-service review, details, comments, and staff actions."""

from enum import Enum
from typing import TypeVar

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.user import User
from app.presentation.dependencies import (
    RoleForbiddenError,
    flash,
    get_admin_service,
    get_current_user,
    get_ticket_service,
    render_template,
    require_role,
)
from app.schemas.ticket import (
    CommentCreateInput,
    TicketCreateInput,
    TicketResolveInput,
    TicketUpdateInput,
)
from app.services import (
    AdminService,
    TicketAccessDeniedError,
    TicketNotFoundError,
    TicketService,
)
from app.services.ticket_service import SortDirection, TicketSortField

router = APIRouter(prefix="/tickets", tags=["tickets"])

E = TypeVar("E", bound=Enum)


def _parse_enum_filter(enum_cls: type[E], raw_value: str | None) -> E | None:
    """Safely convert an optional query string parameter into an enum value."""
    if not raw_value:
        return None
    try:
        return enum_cls(raw_value)
    except ValueError:
        return None


def _parse_optional_int(raw_value: str | None) -> int | None:
    """Convert an optional HTML form select value to int, treating blanks as None."""
    if not raw_value or not raw_value.strip():
        return None
    try:
        return int(raw_value)
    except ValueError:
        return None


@router.get("", response_class=HTMLResponse)
def list_tickets(
    request: Request,
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    sort_by: str | None = Query(default=None),
    sort_dir: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Display role-scoped tickets with optional filtering and whitelisted sorting."""
    parsed_status = _parse_enum_filter(TicketStatus, status)
    parsed_priority = _parse_enum_filter(TicketPriority, priority)
    parsed_sort_by = _parse_enum_filter(TicketSortField, sort_by) or TicketSortField.CREATED_AT
    parsed_sort_dir = _parse_enum_filter(SortDirection, sort_dir) or SortDirection.DESC

    available_sort_fields = [
        field
        for field in TicketSortField
        if current_user.role != UserRole.REPORTER
        or field not in (TicketSortField.AUTHOR, TicketSortField.ASSIGNED_TO)
    ]
    if parsed_sort_by not in available_sort_fields:
        parsed_sort_by = TicketSortField.CREATED_AT

    tickets = ticket_service.list_tickets_for_user(
        actor=current_user,
        status=parsed_status,
        priority=parsed_priority,
        sort_by=parsed_sort_by,
        sort_dir=parsed_sort_dir,
    )
    return render_template(
        request,
        "tickets/list.html",
        current_user=current_user,
        context={
            "tickets": tickets,
            "selected_status": parsed_status.value if parsed_status else "",
            "selected_priority": parsed_priority.value if parsed_priority else "",
            "selected_sort_by": parsed_sort_by.value,
            "selected_sort_dir": parsed_sort_dir.value,
            "sort_fields": available_sort_fields,
            "sort_directions": list(SortDirection),
        },
    )


@router.get("/new", response_class=HTMLResponse)
def new_ticket_form(
    request: Request,
    current_user: User = Depends(get_current_user),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Render the new ticket creation form with optional manual category fallback."""
    categories = admin_service.list_categories(active_only=True)
    return render_template(
        request,
        "tickets/create.html",
        current_user=current_user,
        context={"categories": categories},
    )


@router.post("/new", response_class=HTMLResponse)
def create_ticket_submit(
    request: Request,
    title: str = Form(default=""),
    description: str = Form(default=""),
    manual_category_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Validate input, run AI/RAG analysis (or fallback), and apply PRG redirect."""
    parsed_category_id = _parse_optional_int(manual_category_id)
    try:
        payload = TicketCreateInput(
            title=title,
            description=description,
            manual_category_id=parsed_category_id,
        )
    except ValidationError:
        categories = admin_service.list_categories(active_only=True)
        return render_template(
            request,
            "tickets/create.html",
            current_user=current_user,
            context={
                "categories": categories,
                "error_code": "ticket.validation_error",
                "form_title": title,
                "form_description": description,
                "form_manual_category_id": parsed_category_id,
            },
            status_code=422,
        )

    ticket = ticket_service.create_with_ai_analysis(
        author=current_user,
        payload=payload,
    )

    if ticket.ai_fallback_used or not ticket.ai_suggested_solution:
        flash(
            request,
            "ticket.created_fallback",
            category="warning",
            ticket_id=ticket.id,
        )
        return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=303)

    return RedirectResponse(url=f"/tickets/{ticket.id}/ai-review", status_code=303)


@router.get("/{ticket_id}/ai-review", response_class=HTMLResponse)
def ai_review_page(
    ticket_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Display the AI/RAG self-service suggestion screen."""
    try:
        ticket = ticket_service.get_ticket_for_user(ticket_id=ticket_id, actor=current_user)
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)
    except TicketAccessDeniedError as exc:
        raise RoleForbiddenError(str(exc)) from exc

    if ticket.ai_fallback_used or not ticket.ai_suggested_solution:
        return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=303)

    return render_template(
        request,
        "tickets/ai_suggestion.html",
        current_user=current_user,
        context={"ticket": ticket},
    )


@router.post("/{ticket_id}/ai-review")
def ai_review_submit(
    ticket_id: int,
    request: Request,
    decision: str = Form(...),
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Record the reporter's self-service confirmation or keep the ticket in the staff queue."""
    helped = decision == "helped"
    try:
        ticket = ticket_service.apply_ai_review_decision(
            ticket_id=ticket_id,
            actor=current_user,
            helped=helped,
        )
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)
    except TicketAccessDeniedError as exc:
        raise RoleForbiddenError(str(exc)) from exc

    if helped:
        flash(request, "ticket.resolved_by_ai", category="success", ticket_id=ticket.id)
    else:
        flash(request, "ticket.escalated_to_staff", category="info", ticket_id=ticket.id)

    return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=303)


@router.get("/{ticket_id}", response_class=HTMLResponse)
def ticket_detail(
    ticket_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
    admin_service: AdminService = Depends(get_admin_service),
) -> Response:
    """Render ticket details, comment thread, and technician management controls."""
    try:
        ticket = ticket_service.get_ticket_for_user(ticket_id=ticket_id, actor=current_user)
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)
    except TicketAccessDeniedError as exc:
        raise RoleForbiddenError(str(exc)) from exc

    categories = (
        admin_service.list_categories(active_only=True)
        if current_user.role in (UserRole.TECHNICIAN, UserRole.ADMIN)
        else []
    )
    if ticket.category and all(cat.id != ticket.category.id for cat in categories):
        categories.append(ticket.category)

    return render_template(
        request,
        "tickets/detail.html",
        current_user=current_user,
        context={
            "ticket": ticket,
            "categories": categories,
        },
    )


@router.post("/{ticket_id}/comments")
def add_comment_submit(
    ticket_id: int,
    request: Request,
    content: str = Form(default=""),
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Append a comment to the ticket discussion thread."""
    try:
        payload = CommentCreateInput(content=content)
    except ValidationError:
        flash(request, "ticket.comment_empty", category="danger")
        return RedirectResponse(url=f"/tickets/{ticket_id}#comments", status_code=303)

    try:
        ticket_service.add_comment(
            ticket_id=ticket_id,
            actor=current_user,
            payload=payload,
        )
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)
    except TicketAccessDeniedError as exc:
        raise RoleForbiddenError(str(exc)) from exc

    flash(request, "ticket.comment_added", category="success")
    return RedirectResponse(url=f"/tickets/{ticket_id}#comments", status_code=303)


@router.post("/{ticket_id}/assign")
def assign_ticket_submit(
    ticket_id: int,
    request: Request,
    current_user: User = Depends(require_role(UserRole.TECHNICIAN, UserRole.ADMIN)),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Assign a ticket to the currently logged-in staff member."""
    try:
        ticket = ticket_service.assign_to_self(ticket_id=ticket_id, actor=current_user)
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)

    flash(request, "ticket.assigned_to_self", category="success", ticket_id=ticket.id)
    return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=303)


@router.post("/{ticket_id}/update")
def update_ticket_submit(
    ticket_id: int,
    request: Request,
    status: str = Form(...),
    priority: str = Form(...),
    category_id: str | None = Form(default=None),
    current_user: User = Depends(require_role(UserRole.TECHNICIAN, UserRole.ADMIN)),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Update ticket status, priority, and category from the technician panel."""
    try:
        payload = TicketUpdateInput(
            status=TicketStatus(status),
            priority=TicketPriority(priority),
            category_id=_parse_optional_int(category_id),
        )
        ticket = ticket_service.update_ticket(
            ticket_id=ticket_id,
            actor=current_user,
            payload=payload,
        )
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)
    except (ValueError, ValidationError):
        flash(request, "ticket.update_invalid", category="danger")
        return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=303)

    flash(request, "ticket.updated", category="success", ticket_id=ticket.id)
    return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=303)


@router.post("/{ticket_id}/resolve")
def resolve_ticket_submit(
    ticket_id: int,
    request: Request,
    final_resolution: str = Form(default=""),
    index_in_rag: bool = Form(default=False),
    current_user: User = Depends(require_role(UserRole.TECHNICIAN, UserRole.ADMIN)),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Record the final technician resolution and optionally index the ticket in RAG."""
    try:
        payload = TicketResolveInput(
            final_resolution=final_resolution,
            index_in_rag=index_in_rag,
        )
    except ValidationError:
        flash(request, "ticket.resolve_invalid", category="danger")
        return RedirectResponse(url=f"/tickets/{ticket_id}", status_code=303)

    try:
        ticket = ticket_service.resolve_ticket(
            ticket_id=ticket_id,
            actor=current_user,
            payload=payload,
        )
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)

    if payload.index_in_rag and ticket.is_indexed_in_rag:
        flash(request, "ticket.resolved_indexed", category="success", ticket_id=ticket.id)
    elif payload.index_in_rag and not ticket.is_indexed_in_rag:
        flash(request, "ticket.resolved_rag_unavailable", category="warning", ticket_id=ticket.id)
    else:
        flash(request, "ticket.resolved", category="success", ticket_id=ticket.id)

    return RedirectResponse(url=f"/tickets/{ticket.id}", status_code=303)
