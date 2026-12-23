"""The audit log."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.security.access import AdminOrAuditor
from app.services import audit as service
from app.services.audit import Action
from app.services.paging import parse_page
from app.templating import templates

router = APIRouter()


@router.get("/audit")
def show_audit_log(
    request: Request, signed_in: AdminOrAuditor, action: str = "", page: str = "1"
) -> Response:
    # Unknown values are ignored, so an old link still opens the page.
    chosen = Action(action) if action in Action else None
    return templates.TemplateResponse(
        request,
        "audit.html",
        {
            "verification": service.verify(signed_in.db),
            "page": service.list_events(signed_in.db, chosen, parse_page(page)),
            "actions": list(Action),
            "chosen": chosen,
        },
    )
