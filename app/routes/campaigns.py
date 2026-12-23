"""Launching, following and closing campaigns."""

from typing import Annotated

from fastapi import APIRouter, Form, Path, Request
from fastapi.responses import RedirectResponse, Response

from app.errors import Invalid, NotFound
from app.models import Scope
from app.routes.ids import MAX_ID, parse_id
from app.security.access import AdminOnly, AdminOrAuditor, SignedIn
from app.services import campaigns as service
from app.services import evidence
from app.services.paging import parse_page
from app.templating import templates

router = APIRouter()

CampaignId = Annotated[int, Path(le=MAX_ID)]


def _form_page(
    request: Request,
    signed_in: SignedIn,
    snapshot_id: int | None,
    typed: service.LaunchForm | None = None,
    errors: dict[str, str] | None = None,
) -> Response:
    choices = service.get_launch_choices(
        signed_in.db, signed_in.viewer.organisation_id, snapshot_id
    )
    return templates.TemplateResponse(
        request,
        "campaign_new.html",
        {
            "choices": choices,
            # Every application is chosen at first, so leaving one out is a deliberate step.
            "typed": typed
            or service.LaunchForm(
                name="",
                due_on="",
                applications=choices.applications,
                scope=Scope.FLAGGED_AND_PRIVILEGED,
                fallback_reviewer_id=None,
            ),
            "errors": errors or {},
        },
        status_code=Invalid.status if errors else 200,
    )


@router.get("/campaigns")
def show_campaigns(request: Request, signed_in: AdminOrAuditor, page: str = "1") -> Response:
    return templates.TemplateResponse(
        request,
        "campaigns.html",
        {"page": service.list_campaigns(signed_in.db, parse_page(page))},
    )


@router.get("/campaigns/new")
def show_launch_form(request: Request, signed_in: AdminOnly, snapshot: str = "") -> Response:
    return _form_page(request, signed_in, parse_id(snapshot))


@router.post("/campaigns/new")
def launch_campaign(
    request: Request,
    signed_in: AdminOnly,
    snapshot: Annotated[str, Form()] = "",
    name: Annotated[str, Form()] = "",
    due_on: Annotated[str, Form()] = "",
    applications: Annotated[list[str] | None, Form()] = None,
    scope: Annotated[str, Form()] = "",
    fallback_reviewer: Annotated[str, Form()] = "",
) -> Response:
    snapshot_id = parse_id(snapshot)
    if snapshot_id is None:
        raise NotFound
    form = service.LaunchForm(
        name=name,
        due_on=due_on,
        applications=applications or [],
        scope=scope,
        fallback_reviewer_id=parse_id(fallback_reviewer),
    )
    try:
        campaign_id = service.launch_campaign(
            signed_in.db,
            organisation_id=signed_in.viewer.organisation_id,
            actor_id=signed_in.viewer.user_id,
            snapshot_id=snapshot_id,
            form=form,
        )
    except Invalid as error:
        return _form_page(request, signed_in, snapshot_id, form, error.fields)
    return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)


@router.get("/campaigns/{campaign_id}")
def show_campaign(
    request: Request, signed_in: AdminOrAuditor, campaign_id: CampaignId, page: str = "1"
) -> Response:
    details = service.get_campaign(
        signed_in.db,
        organisation_id=signed_in.viewer.organisation_id,
        campaign_id=campaign_id,
        page=parse_page(page),
    )
    return templates.TemplateResponse(request, "campaign.html", {"details": details})


@router.post("/campaigns/{campaign_id}/close")
def close_campaign(signed_in: AdminOnly, campaign_id: CampaignId) -> Response:
    service.close_campaign(
        signed_in.db,
        organisation_id=signed_in.viewer.organisation_id,
        actor_id=signed_in.viewer.user_id,
        campaign_id=campaign_id,
    )
    return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)


@router.get("/campaigns/{campaign_id}/revocations.csv")
def download_revocations(signed_in: AdminOrAuditor, campaign_id: CampaignId) -> Response:
    content = evidence.export_revocations(
        signed_in.db,
        organisation_id=signed_in.viewer.organisation_id,
        actor_id=signed_in.viewer.user_id,
        campaign_id=campaign_id,
    )
    return _download(content, "text/csv", f"revocations-campaign-{campaign_id}.csv")


@router.get("/campaigns/{campaign_id}/evidence.zip")
def download_evidence(signed_in: AdminOrAuditor, campaign_id: CampaignId) -> Response:
    content = evidence.export_pack(
        signed_in.db,
        organisation_id=signed_in.viewer.organisation_id,
        actor_id=signed_in.viewer.user_id,
        campaign_id=campaign_id,
    )
    return _download(content, "application/zip", f"evidence-campaign-{campaign_id}.zip")


def _download(content: bytes, media_type: str, filename: str) -> Response:
    disposition = f'attachment; filename="{filename}"'
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})
