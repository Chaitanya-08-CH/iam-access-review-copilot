"""Start page. It will redirect to each role's first page once sign-in exists."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.templating import templates

router = APIRouter()


@router.get("/")
def home(request: Request) -> Response:
    return templates.TemplateResponse(request, "home.html")
