"""Sends each role to its first page."""

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from app.models import Role
from app.security.access import Everyone
from app.templating import templates

router = APIRouter()

FIRST_PAGE = {Role.ADMIN: "/snapshots", Role.AUDITOR: "/audit"}


@router.get("/")
def home(request: Request, signed_in: Everyone) -> Response:
    first_page = FIRST_PAGE.get(signed_in.viewer.role)
    if first_page:
        return RedirectResponse(first_page, status_code=303)
    return templates.TemplateResponse(request, "home.html")
