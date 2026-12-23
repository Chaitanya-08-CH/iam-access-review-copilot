"""Application setup. Run with: uvicorn --factory app.main:create_app"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.error_pages import register_error_handlers
from app.routes import audit, auth, campaigns, health, home, password, reviews, snapshots, users
from app.security.access import check_every_route
from app.security.headers import add_security_headers
from app.security.rate_limit import RateLimiter
from app.services import drafts
from app.services.ai import build_provider
from app.services.sign_in import FAILURES_PER_EMAIL, WINDOW_SECONDS, SignInLimits
from app.templating import APP_DIR

# Large enough for any form. The import page sets its own limit.
MAX_BODY_BYTES = 64 * 1024


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = build_engine(settings.database_url.get_secret_value())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    # The API is internal, so the generated documentation pages are off.
    app = FastAPI(
        title="IAM Access Review Copilot",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
        max_body_size=MAX_BODY_BYTES,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)
    app.state.sign_in_limits = SignInLimits()
    app.state.password_limiter = RateLimiter(FAILURES_PER_EMAIL, WINDOW_SECONDS)
    app.state.ai_provider = build_provider(settings)
    app.state.draft_limiter = RateLimiter(drafts.DRAFTS_PER_USER, drafts.WINDOW_SECONDS)

    app.middleware("http")(add_security_headers)
    register_error_handlers(app)
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    for area in (health, auth, home, password, snapshots, campaigns, reviews, users, audit):
        app.include_router(area.router)
    check_every_route(app)
    return app
