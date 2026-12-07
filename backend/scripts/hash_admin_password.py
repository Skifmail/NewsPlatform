"""Генерация scrypt-хеша для пароля панели управления.

Пароль вводится скрыто и нигде не сохраняется — в выводе только хеш,
который кладётся в `.env` как `ADMIN_PASSWORD_HASH`:

    docker compose exec -it backend python scripts/hash_admin_password.py

Ввести новый пароль, получить строку `scrypt:...`, заменить ею старое
значение `ADMIN_PASSWORD_HASH` (и удалить `ADMIN_PASSWORD`), перезапустить
backend. Открытый пароль остаётся только у владельца.
"""

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.security import hash_password  # noqa: E402


def main() -> int:
    """Читает пароль и печатает его scrypt-хеш.

    Returns:
        int: код возврата (`1` — пустой пароль или несовпадение повтора).
    """
    password = getpass.getpass("Новый пароль: ")
    if not password.strip():
        print("Пустой пароль недопустим.", file=sys.stderr)
        return 1
    repeat = getpass.getpass("Повторите пароль: ")
    if password != repeat:
        print("Пароли не совпадают.", file=sys.stderr)
        return 1
    print("\nADMIN_PASSWORD_HASH=" + hash_password(password))
    print("\nСкопируйте строку в .env (ADMIN_PASSWORD_HASH) и удалите ADMIN_PASSWORD.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
