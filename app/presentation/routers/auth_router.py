"""Authentication routes (/login, /logout) and root entry redirect (WF-01)."""

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.models.user import User
from app.presentation.dependencies import (
    SESSION_USER_ID_KEY,
    flash,
    get_auth_service,
    get_optional_current_user,
    render_template,
)
from app.services import AccountDisabledError, AuthenticationError, AuthService

router = APIRouter(tags=["auth"])


@router.get("/", response_class=HTMLResponse)
def root_entry(
    request: Request,
    current_user: User | None = Depends(get_optional_current_user),
) -> Response:
    """Redirect anonymous users to /login or show the authenticated start view."""
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    return render_template(
        request,
        "base.html",
        current_user=current_user,
        context={"show_welcome_panel": True},
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    current_user: User | None = Depends(get_optional_current_user),
) -> Response:
    """Render the login form or redirect already authenticated users."""
    if current_user is not None:
        return RedirectResponse(url="/", status_code=303)
    return render_template(request, "login.html")


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    auth_service: AuthService = Depends(get_auth_service),
) -> Response:
    """Authenticate user credentials, initialize the signed session, and apply PRG redirect."""
    try:
        user = auth_service.authenticate(email=email, password=password)
    except AuthenticationError:
        return render_template(
            request,
            "login.html",
            context={
                "error_code": "auth.invalid_credentials",
                "submitted_email": email,
            },
            status_code=401,
        )
    except AccountDisabledError:
        return render_template(
            request,
            "login.html",
            context={
                "error_code": "auth.account_disabled",
                "submitted_email": email,
            },
            status_code=403,
        )

    request.session.clear()
    request.session[SESSION_USER_ID_KEY] = user.id
    flash(request, "auth.login_success", category="success", name=user.full_name)
    return RedirectResponse(url="/", status_code=303)


@router.post("/logout")
@router.get("/logout")
def logout(request: Request) -> RedirectResponse:
    """Clear the signed session cookie and redirect to the login page."""
    request.session.clear()
    flash(request, "auth.logout_success", category="info")
    return RedirectResponse(url="/login", status_code=303)
