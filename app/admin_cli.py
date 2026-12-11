"""CLI за управление на администратори.

Употреба:
    python -m app.admin_cli list
    python -m app.admin_cli grant ime@primer.bg
    python -m app.admin_cli revoke ime@primer.bg
    python -m app.admin_cli create-admin ime@primer.bg парола

`create-admin` създава акаунт с парола и веднага му дава админ права —
удобно за първия администратор, преди да има регистрирани потребители.
"""

from __future__ import annotations

import sys

from . import auth, db


def _usage() -> None:
    print(__doc__)


def main(argv: list[str]) -> int:
    db.init_db()

    if len(argv) < 2:
        _usage()
        return 1

    command = argv[1]

    if command == "list":
        users = db.list_users()
        if not users:
            print("Няма регистрирани потребители.")
            return 0
        print(f"{'ИМЕЙЛ':<40} {'РОЛЯ':<16} {'ВХОД':<10} РЕГИСТРИРАН")
        for u in users:
            role = "администратор" if u["is_admin"] else "потребител"
            print(f"{u['email']:<40} {role:<16} {u['provider']:<10} {u['created_at'][:19]}")
        return 0

    if command in {"grant", "revoke"}:
        if len(argv) < 3:
            print("Липсва имейл.")
            return 1
        email = argv[2].strip().lower()
        user = db.get_user_by_email(email)
        if not user:
            print(f"Няма потребител с имейл {email}.")
            print("Ако още не е регистриран, използвай: create-admin <имейл> <парола>")
            return 1
        db.set_admin(user["id"], command == "grant")
        print(f"{email}: {'администратор' if command == 'grant' else 'потребител'}")
        return 0

    if command == "create-admin":
        if len(argv) < 4:
            print("Употреба: create-admin <имейл> <парола>")
            return 1
        email = auth.validate_email(argv[2])
        password = auth.validate_password(argv[3])

        existing = db.get_user_by_email(email)
        if existing:
            db.set_admin(existing["id"], True)
            print(f"{email} вече съществува — дадени са админ права.")
            return 0

        user = db.create_user(
            email, password_hash=auth.hash_password(password), is_admin=True
        )
        print(f"Създаден администратор: {user['email']}")
        return 0

    _usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
