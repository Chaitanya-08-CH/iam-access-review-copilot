"""Sends each role to its first page."""

from fastapi import APIRouter
from fastapi.responses import RedirectResponse, Response

from app.models import Role
from app.security.access import Everyone

router = APIRouter()

FIRST_PAGE = {Role.ADMIN: "/snapshots", Role.REVIEWER: "/reviews", Role.AUDITOR: "/audit"}


@router.get("/")
def home(signed_in: Everyone) -> Response:
    return RedirectResponse(FIRST_PAGE[signed_in.viewer.role], status_code=303)
