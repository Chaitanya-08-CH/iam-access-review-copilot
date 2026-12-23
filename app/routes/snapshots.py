"""Importing and viewing snapshots."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Path, Request, UploadFile
from fastapi.responses import RedirectResponse, Response

from app.errors import Invalid
from app.routes.ids import MAX_ID
from app.rules import RULES
from app.rules.base import RuleName, Severity
from app.security.access import AdminOnly, AdminOrAuditor
from app.services import findings
from app.services import snapshots as service
from app.services.imports import ACCOUNTS, COLUMNS, GRANTS, IDENTITIES, ImportRejected
from app.services.imports import SnapshotFiles as Files
from app.services.paging import parse_page
from app.templating import templates

router = APIRouter()

MAX_FILE_BYTES = 5 * 1024 * 1024
# Three full files, plus room for the other fields and the form's own markers.
MAX_BODY_BYTES = 3 * MAX_FILE_BYTES + 64 * 1024
TOO_LARGE = 413

FILES = {"identities": IDENTITIES, "accounts": ACCOUNTS, "grants": GRANTS}


def _form_page(
    request: Request,
    *,
    typed: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    rejected: ImportRejected | None = None,
    status: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request,
        "snapshot_new.html",
        {
            "files": [(field, name, COLUMNS[name]) for field, name in FILES.items()],
            "typed": typed or {},
            "errors": errors or {},
            "rejected": rejected,
        },
        status_code=status,
    )


@router.get("/snapshots")
def show_snapshots(request: Request, signed_in: AdminOrAuditor, page: str = "1") -> Response:
    return templates.TemplateResponse(
        request, "snapshots.html", {"page": service.list_snapshots(signed_in.db, parse_page(page))}
    )


@router.get("/snapshots/new")
def show_import_form(request: Request, signed_in: AdminOnly) -> Response:
    return _form_page(request)


@router.post("/snapshots/new", max_body_size=MAX_BODY_BYTES)
def import_snapshot(
    request: Request,
    signed_in: AdminOnly,
    name: Annotated[str, Form()] = "",
    taken_on: Annotated[str, Form()] = "",
    identities: Annotated[UploadFile | None, File()] = None,
    accounts: Annotated[UploadFile | None, File()] = None,
    grants: Annotated[UploadFile | None, File()] = None,
) -> Response:
    typed = {"name": name, "taken_on": taken_on}
    content: dict[str, bytes] = {}
    missing: dict[str, str] = {}
    too_large: dict[str, str] = {}
    for field, upload in (("identities", identities), ("accounts", accounts), ("grants", grants)):
        if upload is None:
            missing[field] = f"Choose {FILES[field]}."
            continue
        content[field] = upload.file.read(MAX_FILE_BYTES + 1)
        if len(content[field]) > MAX_FILE_BYTES:
            too_large[field] = f"{FILES[field]} is larger than 5 MB."
    if missing or too_large:
        status = TOO_LARGE if too_large else Invalid.status
        return _form_page(request, typed=typed, errors=missing | too_large, status=status)
    try:
        snapshot_id = service.import_snapshot(
            signed_in.db,
            organisation_id=signed_in.viewer.organisation_id,
            actor_id=signed_in.viewer.user_id,
            name=name,
            taken_on=taken_on,
            files=Files(**content),
            dormant_days=request.app.state.settings.dormant_days,
        )
    except ImportRejected as error:
        return _form_page(request, typed=typed, rejected=error, status=error.status)
    except Invalid as error:
        return _form_page(request, typed=typed, errors=error.fields, status=error.status)
    return RedirectResponse(f"/snapshots/{snapshot_id}", status_code=303)


@router.get("/snapshots/{snapshot_id}")
def show_snapshot(
    request: Request,
    signed_in: AdminOrAuditor,
    snapshot_id: Annotated[int, Path(le=MAX_ID)],
    severity: str = "",
    rule: str = "",
    page: str = "1",
) -> Response:
    db = signed_in.db
    summary = service.get_summary(db, signed_in.viewer.organisation_id, snapshot_id)
    # Unknown values are ignored, so an old link still opens the page.
    chosen_severity = Severity(severity) if severity in Severity else None
    chosen_rule = RuleName(rule) if rule in RuleName else None
    filters = {"severity": chosen_severity, "rule": chosen_rule}
    counts = findings.count_by_rule(db, snapshot_id)
    return templates.TemplateResponse(
        request,
        "snapshot.html",
        {
            "summary": summary,
            "rules": [(RULES[name], count) for name, count in counts.items()],
            "severities": [
                (level, sum(n for name, n in counts.items() if RULES[name].severity is level))
                for level in Severity
            ],
            "page": findings.list_findings(
                db,
                snapshot_id,
                severity=chosen_severity,
                rule=chosen_rule,
                page=parse_page(page),
            ),
            "chosen_severity": chosen_severity,
            "chosen_rule": chosen_rule,
            "filter_query": urlencode({key: value for key, value in filters.items() if value}),
        },
    )
