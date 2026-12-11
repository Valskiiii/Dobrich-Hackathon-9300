"""Добрич Събития — backend пакет.

Тук се зарежда `.env` файлът (ако съществува), преди който и да е модул да
прочете env променливи. Така `GOOGLE_CLIENT_ID`, `ADMIN_EMAIL` и т.н. работят
локално без да е нужно да ги задаваш ръчно в терминала всеки път.
"""

from __future__ import annotations

import os
from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def _load_env_file(path: Path) -> None:
    """Минимален парсер на `.env` (без външни зависимости).

    Поддържа `KEY=value`, коментари с `#`, празни редове и кавички.
    Съществуващите env променливи НЕ се презаписват — така на хостинг
    стойностите от Dashboard-а имат приоритет.
    """
    if not path.exists():
        return

    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()

        # махаме обграждащи кавички
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]

        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file(_ENV_FILE)
