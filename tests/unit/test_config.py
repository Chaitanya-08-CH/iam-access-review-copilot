import pytest
from pydantic import ValidationError

from app.config import Settings

URL = "postgresql+psycopg://app:hunter2@localhost/db"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def load(monkeypatch: pytest.MonkeyPatch, **values: str) -> Settings:
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return Settings()


def test_defaults_are_the_safe_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, DATABASE_URL=URL, SECRET_KEY="s" * 32)
    assert settings.cookie_secure is True
    assert settings.dormant_days == 90
    assert (settings.ai_provider, settings.ai_model, settings.ai_api_key) == (None, None, None)


def test_an_empty_value_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, DATABASE_URL=URL, SECRET_KEY="s" * 32, AI_PROVIDER="")
    assert settings.ai_provider is None


@pytest.mark.parametrize("missing", ["DATABASE_URL", "SECRET_KEY"])
def test_missing_required_value_stops_startup(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    values = {"DATABASE_URL": URL, "SECRET_KEY": "s" * 32}
    del values[missing]
    with pytest.raises(ValidationError, match=missing.lower()):
        load(monkeypatch, **values)


@pytest.mark.parametrize(
    "bad",
    [
        {"SECRET_KEY": "s" * 31},
        {"DATABASE_URL": "sqlite:///hunter2.db"},
        {"DORMANT_DAYS": "0"},
        {"AI_PROVIDER": "unknown"},
    ],
)
def test_invalid_value_stops_startup(monkeypatch: pytest.MonkeyPatch, bad: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        load(monkeypatch, **({"DATABASE_URL": URL, "SECRET_KEY": "s" * 32} | bad))


def test_secrets_never_appear_in_errors_or_output(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError) as error:
        load(monkeypatch, DATABASE_URL="mysql://app:hunter2@localhost", SECRET_KEY="tooshort")
    assert "hunter2" not in str(error.value)
    assert "tooshort" not in str(error.value)

    settings = load(monkeypatch, DATABASE_URL=URL, SECRET_KEY="s" * 32, AI_API_KEY="hunter3")
    assert "hunter2" not in repr(settings)
    assert "hunter3" not in repr(settings)
