"""Health check for Docker and monitoring. It gives no details about a failure."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.db import is_reachable
from app.security.access import public

router = APIRouter()


@router.get("/health", dependencies=[public])
def health(request: Request) -> JSONResponse:
    if is_reachable(request.app.state.engine):
        return JSONResponse({"status": "ok"})
    return JSONResponse({"status": "unavailable"}, status_code=503)
