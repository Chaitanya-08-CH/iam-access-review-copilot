from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app


def test_health_is_ok_when_the_database_answers(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_fails_without_details_when_the_database_is_down(settings: Settings) -> None:
    down = settings.model_copy(
        update={"database_url": SecretStr("postgresql+psycopg://app:hunter2@127.0.0.1:1/none")}
    )
    with TestClient(create_app(down)) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
