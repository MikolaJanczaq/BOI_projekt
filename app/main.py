"""FastAPI application entrypoint, middleware setup, and global exception handlers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.core.config import settings
from app.core.database import Base, engine
import app.models  # noqa: F401 - register ORM tables on Base.metadata
from app.presentation.dependencies import (
    LoginRequiredRedirect,
    RoleForbiddenError,
    flash,
    render_template,
)
from app.presentation.routers.admin_router import router as admin_router
from app.presentation.routers.auth_router import router as auth_router
from app.presentation.routers.ticket_router import router as ticket_router

STATIC_DIR = Path(__file__).resolve().parent / "presentation" / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure database tables exist for the active profile on server startup."""
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="IT Helpdesk AI & RAG",
    version="0.1.0",
    lifespan=lifespan,
)

# Signed HttpOnly cookie session middleware (WNF-03).
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="helpdesk_session",
    same_site="lax",
    https_only=False,
    max_age=60 * 60 * 8,
)

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR), check_dir=False),
    name="static",
)


@app.exception_handler(LoginRequiredRedirect)
async def handle_login_required(
    request: Request,
    _exc: LoginRequiredRedirect,
) -> RedirectResponse:
    """Redirect unauthenticated visitors to /login with an i18n flash code."""
    flash(request, "auth.login_required", category="warning")
    return RedirectResponse(url="/login", status_code=303)


@app.exception_handler(RoleForbiddenError)
async def handle_role_forbidden(
    request: Request,
    _exc: RoleForbiddenError,
) -> HTMLResponse:
    """Return HTTP 403 rendered inside the base UI layout using an i18n error code."""
    return render_template(
        request,
        "base.html",
        context={"forbidden_code": "auth.forbidden"},
        status_code=403,
    )


@app.get("/health", tags=["system"])
def healthcheck() -> dict[str, str | int]:
    """Lightweight operational status endpoint exposing active AI profile metadata."""
    return {
        "status": "ok",
        "ai_provider": settings.ai_provider,
        "embedding_dim": settings.embedding_dim,
    }


app.include_router(auth_router)
app.include_router(ticket_router)
app.include_router(admin_router)
