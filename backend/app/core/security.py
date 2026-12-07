"""JWT-токены и пароль панели управления."""

import base64
import binascii
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import InvalidTokenError

from app.core.config import get_settings

ALGORITHM = "HS256"
TOKEN_EXPIRE_HOURS = 24

# scrypt-хеш пароля панели. Формат строки: scrypt:N:r:p:salt_b64:hash_b64
# (разделитель «:», чтобы значение безопасно жило в .env и Compose env_file).
_PASSWORD_SCHEME = "scrypt"
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_SALT_LEN = 16


def _b64encode(raw: bytes) -> str:
    """Кодирует байты в base64 без переносов строк."""
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    """Создаёт scrypt-хеш пароля для `ADMIN_PASSWORD_HASH`.

    Args:
        password: пароль в открытом виде.

    Returns:
        str: строка вида `scrypt:N:r:p:salt:hash`.
    """
    salt = secrets.token_bytes(_SCRYPT_SALT_LEN)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return ":".join(
        (
            _PASSWORD_SCHEME,
            str(_SCRYPT_N),
            str(_SCRYPT_R),
            str(_SCRYPT_P),
            _b64encode(salt),
            _b64encode(digest),
        )
    )


def verify_password(password: str, stored: str) -> bool:
    """Сверяет пароль с сохранённым значением.

    Поддерживает два формата: scrypt-хеш (`ADMIN_PASSWORD_HASH`) и
    открытый пароль (`ADMIN_PASSWORD`, оставлен для локальной разработки).

    Args:
        password: введённый пароль.
        stored: хеш или открытый пароль из настроек.

    Returns:
        bool: True, если пароль совпадает.
    """
    stored = (stored or "").strip()
    if not stored:
        return False
    if not stored.startswith(f"{_PASSWORD_SCHEME}:"):
        return secrets.compare_digest(password, stored)
    try:
        scheme, n, r, p, salt_b64, hash_b64 = stored.split(":")
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(hash_b64, validate=True)
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError, binascii.Error):
        return False
    if scheme != _PASSWORD_SCHEME:
        return False
    return secrets.compare_digest(digest, expected)


def create_access_token(username: str) -> str:
    """Создаёт JWT для авторизованного пользователя.

    Args:
        username: логин панели.

    Returns:
        str: подписанный JWT.
    """
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(hours=TOKEN_EXPIRE_HOURS)
    payload = {"sub": username, "exp": expire}
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> str | None:
    """Проверяет JWT и возвращает логин.

    Args:
        token: строка Bearer-токена.

    Returns:
        str | None: логин или None при невалидном токене.
    """
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except InvalidTokenError:
        return None
    sub = payload.get("sub")
    return str(sub) if sub else None
