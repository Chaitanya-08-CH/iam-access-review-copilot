"""The audit log."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.security.access import AdminOrAuditor
from app.services import audit as service
from app.services.audit import Action
from app.templating import templates

router = APIRouter()

MAX_PAGE_DIGITS = 9


@router.get("/audit")
def show_audit_log(
    request: Request, signed_in: AdminOrAuditor, action: str = "", page: str = "1"
) -> Response:
    # Unknown values are ignored, so an old link still opens the page.
    chosen = Action(action) if action in Action else None
    valid_page = page.isascii() and page.isdecimal() and len(page) <= MAX_PAGE_DIGITS
    return templates.TemplateResponse(
        request,
        "audit.html",
        {
            "verification": service.verify(signed_in.db),
            "page": service.list_events(signed_in.db, chosen, int(page) if valid_page else 1),
            "actions": list(Action),
            "chosen": chosen,
        },
    )
