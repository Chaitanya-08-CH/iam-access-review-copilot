import subprocess
import sys

from app.security.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    generate_password,
    hash_password,
    password_matches,
)


def test_hash_is_argon2id_and_different_every_time() -> None:
    first, second = hash_password("a long password"), hash_password("a long password")
    assert first.startswith("$argon2id$")
    assert first != second


def test_only_the_right_password_matches() -> None:
    stored = hash_password("a long password")
    assert password_matches(stored, "a long password")
    assert not password_matches(stored, "a long passwore")
    assert not password_matches(None, "a long password")


def test_overlong_password_is_refused_without_hashing_it() -> None:
    password = "p" * (MAX_PASSWORD_LENGTH + 1)
    assert not password_matches(hash_password(password), password)


def test_generated_passwords_are_long_enough_and_unique() -> None:
    passwords = {generate_password() for _ in range(20)}
    assert len(passwords) == 20
    assert all(len(password) >= MIN_PASSWORD_LENGTH for password in passwords)


def test_the_app_uses_the_full_strength_settings() -> None:
    # Runs in a new process, because the other tests use quicker settings.
    script = "from app.security.passwords import hash_password; print(hash_password('x' * 12))"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, check=True)  # noqa: S603
    assert b"$m=65536,t=3,p=4$" in result.stdout
