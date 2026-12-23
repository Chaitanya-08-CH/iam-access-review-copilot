import re
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app import commands
from app.config import Settings
from tests.conftest import sign_in

Run = Callable[..., int]


@pytest.fixture
def run(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Run:
    monkeypatch.setattr(commands, "get_settings", lambda: settings)

    def start(*arguments: str) -> int:
        monkeypatch.setattr("sys.argv", ["commands", *arguments])
        return commands.main()

    return start


def test_seeded_users_can_sign_in_and_seeding_twice_is_refused(
    run: Run, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run("seed-demo") == 0
    users = re.findall(r"^  (\S+@\S+)  (\S+)$", capsys.readouterr().out, re.MULTILINE)
    assert len(users) == 6
    for email, password in users:
        assert sign_in(client, email, password) == 303

    assert run("seed-demo") == 1
    output = capsys.readouterr()
    assert "already has users" in output.err
    assert output.out == ""
    assert run("seed-demo", "--if-empty") == 0
    assert "already exist" in capsys.readouterr().out


def test_a_failed_command_leaves_nothing_behind(
    run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong = ("create-organisation", "--name", "Gamma", "--admin-email", "x", "--admin-name", "Gil")
    assert run(*wrong) == 1
    assert "Enter an email address" in capsys.readouterr().err
    right = tuple("gil@gamma.example" if value == "x" else value for value in wrong)
    assert run(*right) == 0
    assert run(*right) == 1
    assert "already exists" in capsys.readouterr().err
