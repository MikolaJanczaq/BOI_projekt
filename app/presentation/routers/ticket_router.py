"""Ticket web routes (Part 1: list, creation with AI/RAG, and WF-05 self-service review)."""

from enum import Enum
from typing import TypeVar

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from app.models.enums import TicketPriority, TicketStatus
from app.models.user import User
from app.presentation.dependencies import (
    RoleForbiddenError,
    flash,
    get_admin_service,
    get_current_user,
    get_ticket_service,
    render_template,
)
from app.schemas.ticket import TicketCreateInput
from app.services import (
    AdminService,
    TicketAccessDeniedError,
    TicketNotFoundError,
    TicketService,
)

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
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Display role-scoped tickets with optional status and priority filters."""
    parsed_status = _parse_enum_filter(TicketStatus, status)
    parsed_priority = _parse_enum_filter(TicketPriority, priority)

    tickets = ticket_service.list_tickets_for_user(
        actor=current_user,
        status=parsed_status,
        priority=parsed_priority,
    )
    return render_template(
        request,
        "tickets/list.html",
        current_user=current_user,
        context={
            "tickets": tickets,
            "selected_status": parsed_status.value if parsed_status else "",
            "selected_priority": parsed_priority.value if parsed_priority else "",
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
    """Validate input, run AI/RAG analysis (or graceful fallback), and apply PRG redirect."""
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
        return RedirectResponse(url="/tickets", status_code=303)

    return RedirectResponse(url=f"/tickets/{ticket.id}/ai-review", status_code=303)


@router.get("/{ticket_id}/ai-review", response_class=HTMLResponse)
def ai_review_page(
    ticket_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    ticket_service: TicketService = Depends(get_ticket_service),
) -> Response:
    """Display the AI/RAG self-service suggestion screen with self-service action buttons."""
    try:
        ticket = ticket_service.get_ticket_for_user(ticket_id=ticket_id, actor=current_user)
    except TicketNotFoundError:
        flash(request, "ticket.not_found", category="danger", ticket_id=ticket_id)
        return RedirectResponse(url="/tickets", status_code=303)
    except TicketAccessDeniedError as exc:
        raise RoleForbiddenError(str(exc)) from exc

    if ticket.ai_fallback_used or not ticket.ai_suggested_solution:
        return RedirectResponse(url="/tickets", status_code=303)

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
    """Record the reporter's self-service confirmation or escalate to the staff queue."""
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

    return RedirectResponse(url="/tickets", status_code=303)
