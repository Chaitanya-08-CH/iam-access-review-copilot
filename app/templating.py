"""The shared Jinja environment. Autoescaping is on for every .html template."""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.models import Role
from app.security.csrf import csrf_token
from app.services.sessions import IDLE_LIMIT, Viewer

APP_DIR = Path(__file__).parent

NAVIGATION: tuple[tuple[str, str, frozenset[Role]], ...] = (
    ("/snapshots", "Snapshots", frozenset({Role.ADMIN, Role.AUDITOR})),
    ("/campaigns", "Campaigns", frozenset({Role.ADMIN, Role.AUDITOR})),
    ("/reviews", "My reviews", frozenset({Role.ADMIN, Role.REVIEWER})),
    ("/audit", "Audit log", frozenset({Role.ADMIN, Role.AUDITOR})),
    ("/users", "Users", frozenset({Role.ADMIN})),
)


def _page_context(request: Request) -> dict[str, Any]:  # Any: Jinja values have no fixed type
    viewer: Viewer | None = getattr(request.state, "viewer", None)
    return {
        "viewer": viewer,
        "navigation": [
            (path, label) for path, label, roles in NAVIGATION if viewer and viewer.role in roles
        ],
        "csrf_token": csrf_token(request),
        "idle_minutes": int(IDLE_LIMIT.total_seconds() // 60),
    }


templates = Jinja2Templates(directory=APP_DIR / "templates", context_processors=[_page_context])
