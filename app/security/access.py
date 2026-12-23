"""Who may open a route. Every route declares this, or the app refuses to start."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy.orm import Session

from app.db import organisation_session
from app.errors import Forbidden, SignInRequired
from app.models import Role
from app.security import cookies
from app.security.csrf import verify_csrf
from app.services import sessions
from app.services.sessions import Viewer


@dataclass(frozen=True)
class SignedIn:
    """What a route gets: who is asking, and a database session for their organisation."""

    viewer: Viewer
    db: Session


class Access:
    """Allows the given roles."""

    def __init__(self, *roles: Role) -> None:
        self.roles = frozenset(roles)

    def __call__(
        self, request: Request, _: Annotated[None, Depends(verify_csrf)]
    ) -> Iterator[SignedIn]:
        token = cookies.session_token(request)
        factory = request.app.state.session_factory
        viewer = sessions.find_viewer(factory, token) if token else None
        if viewer is None:
            raise SignInRequired
        request.state.viewer = viewer
        if viewer.role not in self.roles:
            raise Forbidden
        with organisation_session(factory, viewer.organisation_id) as db:
            yield SignedIn(viewer, db)


class Public:
    """Allows everyone. Forms still need a valid token."""

    def __call__(self, _: Annotated[None, Depends(verify_csrf)]) -> None:
        return


Everyone = Annotated[SignedIn, Depends(Access(*Role))]
AdminOnly = Annotated[SignedIn, Depends(Access(Role.ADMIN))]
AdminOrAuditor = Annotated[SignedIn, Depends(Access(Role.ADMIN, Role.AUDITOR))]
AdminOrReviewer = Annotated[SignedIn, Depends(Access(Role.ADMIN, Role.REVIEWER))]
public = Depends(Public())


def check_every_route(app: FastAPI) -> None:
    """Stop the app from starting if someone forgot to say who may open a route."""
    for route in iter_route_contexts(app.routes):
        if isinstance(route.original_route, APIRoute) and declared_access(route.dependant) is None:
            raise RuntimeError(f"{route.path} does not declare who may open it")


def declared_access(dependant: Dependant) -> Access | Public | None:
    for dependency in dependant.dependencies:
        if isinstance(dependency.call, Access | Public):
            return dependency.call
    return None
