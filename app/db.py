"""Database engine, and sessions that are tied to one organisation."""

from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

CONNECT_TIMEOUT_SECONDS = 3
ORGANISATION_KEY = "organisation_id"

SessionFactory = sessionmaker[Session]


def build_engine(url: str) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,  # they can be personal data, and errors end up in the log
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )


def is_reachable(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True


def build_session_factory(engine: Engine) -> SessionFactory:
    factory = sessionmaker(engine, expire_on_commit=False)
    event.listen(factory, "after_begin", _set_organisation)
    return factory


def _set_organisation(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    """Tell row-level security which organisation this transaction belongs to.

    The value lasts for one transaction, so it can't leak to the next user of a pooled
    connection. Without it, every query on an organisation's tables returns nothing.
    """
    organisation_id = session.info.get(ORGANISATION_KEY)
    if organisation_id is not None:
        connection.execute(
            text("SELECT set_config('app.organisation_id', :id, true)"),
            {"id": str(organisation_id)},
        )


def organisation_session(factory: SessionFactory, organisation_id: int) -> Session:
    return factory(info={ORGANISATION_KEY: organisation_id})
