"""A reviewer's own queue and decisions."""

from typing import Annotated

from fastapi import APIRouter, Form, Path, Request
from fastapi.responses import RedirectResponse, Response

from app.errors import Invalid
from app.routes.ids import MAX_ID
from app.security.access import AdminOrReviewer, SignedIn
from app.services import decisions as service
from app.services.paging import parse_page
from app.templating import templates

router = APIRouter()

ItemId = Annotated[int, Path(le=MAX_ID)]


@router.get("/reviews")
def show_queue(
    request: Request,
    signed_in: AdminOrReviewer,
    status: str = "",
    page: str = "1",
    saved: str = "",
) -> Response:
    show_decided = status == "decided"
    return templates.TemplateResponse(
        request,
        "reviews.html",
        {
            "queue": service.get_queue(
                signed_in.db,
                signed_in.viewer.user_id,
                show_decided=show_decided,
                page=parse_page(page),
            ),
            "show_decided": show_decided,
            "just_saved": saved == "1",
        },
    )


def _item_page(
    request: Request,
    signed_in: SignedIn,
    item_id: int,
    *,
    typed: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    just_saved: bool = False,
) -> Response:
    review = service.get_review(
        signed_in.db,
        organisation_id=signed_in.viewer.organisation_id,
        reviewer_id=signed_in.viewer.user_id,
        item_id=item_id,
    )
    current = review.listed.decision
    saved = {"outcome": current.outcome, "reason": current.reason or ""} if current else {}
    return templates.TemplateResponse(
        request,
        "review.html",
        {
            "review": review,
            "typed": saved if typed is None else typed,
            "errors": errors or {},
            "just_saved": just_saved,
            "minimum_length": service.MIN_REASON_LENGTH,
            "maximum_length": service.MAX_REASON_LENGTH,
        },
        status_code=Invalid.status if errors else 200,
    )


@router.get("/reviews/{item_id}")
def show_item(
    request: Request, signed_in: AdminOrReviewer, item_id: ItemId, saved: str = ""
) -> Response:
    return _item_page(request, signed_in, item_id, just_saved=saved == "1")


@router.post("/reviews/{item_id}/decision")
def save_decision(
    request: Request,
    signed_in: AdminOrReviewer,
    item_id: ItemId,
    outcome: Annotated[str, Form()] = "",
    reason: Annotated[str, Form()] = "",
) -> Response:
    try:
        service.save_decision(
            signed_in.db,
            organisation_id=signed_in.viewer.organisation_id,
            reviewer_id=signed_in.viewer.user_id,
            item_id=item_id,
            outcome=outcome,
            reason=reason,
        )
    except Invalid as error:
        typed = {"outcome": outcome, "reason": reason}
        return _item_page(request, signed_in, item_id, typed=typed, errors=error.fields)
    next_id = service.find_next(signed_in.db, signed_in.viewer.user_id)
    # The page's heading is named in the address, so the browser moves the focus there.
    address = f"/reviews/{next_id}" if next_id else "/reviews"
    return RedirectResponse(f"{address}?saved=1#title", status_code=303)
