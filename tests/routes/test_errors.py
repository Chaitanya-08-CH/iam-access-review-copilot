import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import AppError, Conflict, Forbidden, Invalid, NotFound
from app.main import create_app
from app.security.headers import HEADERS


def client_that_raises(settings: Settings, error: Exception) -> TestClient:
    app = create_app(settings)

    @app.get("/raise")
    def raise_error() -> None:
        raise error

    return TestClient(app)


def test_pages_load_with_security_headers(client: TestClient) -> None:
    response = client.get("/login")
    assert response.status_code == 200
    for name, value in HEADERS.items():
        assert response.headers[name] == value


def test_unknown_address_shows_the_not_found_page(client: TestClient) -> None:
    response = client.get("/nothing-here")
    assert response.status_code == 404
    assert "Page not found" in response.text


def test_wrong_method_keeps_its_status_and_allow_header(client: TestClient) -> None:
    response = client.post("/health")
    assert response.status_code == 405
    assert response.headers["allow"] == "GET"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_generated_documentation_is_off(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("error", [NotFound, Forbidden, Conflict, Invalid])
def test_typed_errors_map_to_their_status(settings: Settings, error: type[AppError]) -> None:
    response = client_that_raises(settings, error("Plain words.")).get("/raise")
    assert response.status_code == error.status
    assert "Plain words." in response.text


def test_unexpected_error_shows_only_a_reference_that_is_in_the_log(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    client = client_that_raises(settings, RuntimeError("secret detail"))
    with caplog.at_level(logging.ERROR, logger="app"):
        response = client.get("/raise?email=person@example.com")

    assert response.status_code == 500
    assert "secret detail" not in response.text
    assert response.headers["X-Content-Type-Options"] == "nosniff"

    found = re.search(r"<code>([0-9a-f]{8})</code>", response.text)
    assert found is not None
    message = caplog.records[-1].getMessage()
    assert found.group(1) in message
    assert "person@example.com" not in message
