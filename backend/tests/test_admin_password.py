"""Проверки хеширования пароля панели управления."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routers import auth as auth_router
from app.api.schemas.auth import LoginRequest
from app.core import security


def test_hash_does_not_contain_password() -> None:
    """Хеш не должен содержать пароль в открытом виде."""
    stored = security.hash_password("correct horse battery staple")

    assert stored.startswith("scrypt:")
    assert "correct horse battery staple" not in stored


def test_verify_accepts_correct_password() -> None:
    """Верный пароль проходит проверку хеша."""
    stored = security.hash_password("s3cret-pass")

    assert security.verify_password("s3cret-pass", stored) is True


def test_verify_rejects_wrong_password() -> None:
    """Неверный пароль не проходит проверку хеша."""
    stored = security.hash_password("s3cret-pass")

    assert security.verify_password("s3cret-pas", stored) is False


def test_verify_supports_legacy_plaintext() -> None:
    """Старый формат с открытым паролем продолжает работать."""
    assert security.verify_password("legacy", "legacy") is True
    assert security.verify_password("other", "legacy") is False


@pytest.mark.parametrize(
    "stored",
    ["", "scrypt:", "scrypt:1:2", "scrypt:x:y:z:a:b", "scrypt:1:2:3:!!!:???"],
)
def test_verify_rejects_malformed_hash(stored: str) -> None:
    """Битое значение в настройках не пускает и не падает."""
    assert security.verify_password("any", stored) is False


async def test_login_uses_password_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Роутер входа сверяет пароль с хешем, а не с открытым значением."""
    stored_hash = security.hash_password("hash-only-pass")
    settings = SimpleNamespace(
        admin_username="admin",
        admin_password_hash=stored_hash,
        admin_password="dev_api_key_change_me",
        secret_key="test-secret",
    )
    monkeypatch.setattr(auth_router, "get_settings", lambda: settings)
    monkeypatch.setattr(
        security, "get_settings", lambda: SimpleNamespace(secret_key="test-secret")
    )

    token = await auth_router.login(
        LoginRequest(username="admin", password="hash-only-pass")
    )
    assert token.access_token

    with pytest.raises(HTTPException) as exc_info:
        await auth_router.login(
            LoginRequest(username="admin", password="dev_api_key_change_me")
        )
    assert exc_info.value.status_code == 401
