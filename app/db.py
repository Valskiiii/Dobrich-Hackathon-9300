"""SQLite хранилище за потребители, сесии и събития.

Използва се един файл (`data/app.db` по подразбиране, конфигурируем през
`DB_PATH`). Всяка операция отваря собствена връзка — достатъчно за мащаба
на приложението и безопасно при многопоточен достъп от FastAPI.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .models import Event

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "app.db"
DB_PATH = Path(os.getenv("DB_PATH", str(DEFAULT_DB)))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    provider      TEXT NOT NULL DEFAULT 'password',
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS events (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT 'Друго',
    start          TEXT NOT NULL,
    end            TEXT,
    venue          TEXT NOT NULL DEFAULT '',
    address        TEXT NOT NULL DEFAULT '',
    price          TEXT,
    organizer      TEXT NOT NULL DEFAULT '',
    source_url     TEXT NOT NULL DEFAULT '',
    image_url      TEXT,
    tags           TEXT NOT NULL DEFAULT '[]',
    posted_at      TEXT,
    is_placeholder INTEGER NOT NULL DEFAULT 0,
    created_by     TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_start ON events(start);

CREATE TABLE IF NOT EXISTS tickets (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status         TEXT NOT NULL DEFAULT 'pending',
    title          TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT 'Друго',
    start          TEXT NOT NULL,
    end            TEXT,
    venue          TEXT NOT NULL DEFAULT '',
    address        TEXT NOT NULL DEFAULT '',
    price          TEXT,
    organizer      TEXT NOT NULL DEFAULT '',
    source_url     TEXT NOT NULL DEFAULT '',
    image_url      TEXT,
    tags           TEXT NOT NULL DEFAULT '[]',
    created_at     TEXT NOT NULL,
    reviewed_at    TEXT,
    reviewed_by    TEXT,
    review_note    TEXT,
    event_id       TEXT
);

CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets(user_id);

-- Настройки на приложението (ключ/стойност). Пазим напр. Facebook Page ID
-- и Page Access Token, за да може одобрените събития да се публикуват
-- автоматично през Graph API.
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

-- История на публикациите във Facebook (за да не се публикува два пъти
-- едно и също събитие и да се вижда какво е станало).
CREATE TABLE IF NOT EXISTS fb_posts (
    event_id   TEXT PRIMARY KEY,
    post_id    TEXT,
    status     TEXT NOT NULL DEFAULT 'pending',
    message    TEXT NOT NULL DEFAULT '',
    error      TEXT,
    created_at TEXT NOT NULL
);

-- Кеш за геокодиране (място → координати). Nominatim има лимит
-- 1 заявка/секунда, затова пазим резултатите, за да не го удряме повторно.
CREATE TABLE IF NOT EXISTS geo_cache (
    query      TEXT PRIMARY KEY,
    lat        REAL NOT NULL,
    lon        REAL NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- „Ще дойда“ — кой потребител на кое събитие е потвърдил присъствие.
-- Първичният ключ (event_id, user_id) гарантира, че един акаунт може да
-- натисне бутона само веднъж за дадено събитие.
CREATE TABLE IF NOT EXISTS attendance (
    event_id   TEXT NOT NULL,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (event_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_attendance_event ON attendance(event_id);
CREATE INDEX IF NOT EXISTS idx_attendance_user ON attendance(user_id);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


# ---------------------------------------------------------------------- #
# Потребители
# ---------------------------------------------------------------------- #
def _row_to_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "provider": row["provider"],
        "is_admin": bool(row["is_admin"]),
        "created_at": row["created_at"],
        "has_password": bool(row["password_hash"]),
    }


def create_user(
    email: str,
    *,
    password_hash: str | None = None,
    provider: str = "password",
    is_admin: bool = False,
) -> dict[str, Any]:
    email = email.strip().lower()
    user_id = uuid.uuid4().hex
    with connect() as conn:
        conn.execute(
            "INSERT INTO users (id, email, password_hash, provider, is_admin, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, email, password_hash, provider, int(is_admin), datetime.now().isoformat()),
        )
    return get_user_by_id(user_id)  # type: ignore[return-value]


def get_user_by_email(email: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
        ).fetchone()
    return _row_to_user(row) if row else None


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _row_to_user(row) if row else None


def get_password_hash(user_id: str) -> str | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    return row["password_hash"] if row else None


def set_password(user_id: str, password_hash: str) -> bool:
    """Сменя паролата на потребител."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE users SET password_hash = ?, provider = 'password' WHERE id = ?",
            (password_hash, user_id),
        )
    return cur.rowcount > 0


def list_users() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY created_at").fetchall()
    return [_row_to_user(r) for r in rows]


def set_admin(user_id: str, is_admin: bool) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE users SET is_admin = ? WHERE id = ?", (int(is_admin), user_id)
        )
    return cur.rowcount > 0


def count_admins() -> int:
    with connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM users WHERE is_admin = 1").fetchone()
    return int(row["n"])


def upsert_oauth_user(email: str, provider: str) -> dict[str, Any]:
    """Намира или създава потребител от OAuth доставчик (без парола)."""
    existing = get_user_by_email(email)
    if existing:
        return existing
    return create_user(email, provider=provider)


# ---------------------------------------------------------------------- #
# Сесии
# ---------------------------------------------------------------------- #
def create_session(user_id: str, *, days: int = 30) -> str:
    import secrets

    token = secrets.token_urlsafe(32)
    now = datetime.now()
    with connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.isoformat(), (now + timedelta(days=days)).isoformat()),
        )
    return token


def get_session_user(token: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token = ? AND s.expires_at > ?",
            (token, datetime.now().isoformat()),
        ).fetchone()
    return _row_to_user(row) if row else None


def delete_session(token: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def purge_expired_sessions() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (datetime.now().isoformat(),))


# ---------------------------------------------------------------------- #
# Събития
# ---------------------------------------------------------------------- #
def _parse_dt(value: str | None) -> datetime | None:
    """Парсва ISO дата и я привежда към локално naive време.

    Индексът работи с naive дати; админ API-то приема ISO с timezone (`Z`),
    затова тук конвертираме, за да няма сравнения между aware и naive.
    """
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def _row_to_event(row: sqlite3.Row) -> Event:
    return Event(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        category=row["category"],
        start=_parse_dt(row["start"]),  # type: ignore[arg-type]
        end=_parse_dt(row["end"]),
        venue=row["venue"],
        address=row["address"],
        price=row["price"],
        organizer=row["organizer"],
        source_url=row["source_url"],
        image_url=row["image_url"],
        tags=json.loads(row["tags"] or "[]"),
        posted_at=_parse_dt(row["posted_at"]),
        is_placeholder=bool(row["is_placeholder"]),
    )


def list_events() -> list[Event]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM events ORDER BY start").fetchall()
    return [_row_to_event(r) for r in rows]


def get_event(event_id: str) -> Event | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    return _row_to_event(row) if row else None


def save_event(event: Event, *, created_by: str | None = None) -> Event:
    # Съхраняваме naive локално време, за да е консистентно с индекса.
    start = _parse_dt(event.start.isoformat())
    end = _parse_dt(event.end.isoformat()) if event.end else None
    posted = _parse_dt(event.posted_at.isoformat()) if event.posted_at else None

    with connect() as conn:
        conn.execute(
            """
            INSERT INTO events (id, title, description, category, start, end, venue, address,
                                price, organizer, source_url, image_url, tags, posted_at,
                                is_placeholder, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, description=excluded.description,
                category=excluded.category, start=excluded.start, end=excluded.end,
                venue=excluded.venue, address=excluded.address, price=excluded.price,
                organizer=excluded.organizer, source_url=excluded.source_url,
                image_url=excluded.image_url, tags=excluded.tags,
                posted_at=excluded.posted_at, is_placeholder=excluded.is_placeholder
            """,
            (
                event.id,
                event.title,
                event.description,
                event.category,
                start.isoformat() if start else event.start.isoformat(),
                end.isoformat() if end else None,
                event.venue,
                event.address,
                event.price,
                event.organizer,
                event.source_url,
                event.image_url,
                json.dumps(event.tags, ensure_ascii=False),
                posted.isoformat() if posted else None,
                int(event.is_placeholder),
                created_by,
            ),
        )
    return event


def delete_event(event_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
    return cur.rowcount > 0


def delete_placeholder_events() -> int:
    with connect() as conn:
        cur = conn.execute("DELETE FROM events WHERE is_placeholder = 1")
    return cur.rowcount


def count_events() -> int:
    with connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()
    return int(row["n"])


# ---------------------------------------------------------------------- #
# Тикети (заявки за събития)
# ---------------------------------------------------------------------- #
TICKET_STATUSES = ("pending", "approved", "rejected")


def _row_to_ticket(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "status": row["status"],
        "title": row["title"],
        "description": row["description"],
        "category": row["category"],
        "start": _parse_dt(row["start"]),
        "end": _parse_dt(row["end"]),
        "venue": row["venue"],
        "address": row["address"],
        "price": row["price"],
        "organizer": row["organizer"],
        "source_url": row["source_url"],
        "image_url": row["image_url"],
        "tags": json.loads(row["tags"] or "[]"),
        "created_at": _parse_dt(row["created_at"]),
        "reviewed_at": _parse_dt(row["reviewed_at"]),
        "reviewed_by": row["reviewed_by"],
        "review_note": row["review_note"],
        "event_id": row["event_id"],
    }


def create_ticket(user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    ticket_id = f"tkt-{uuid.uuid4().hex[:10]}"
    start = _parse_dt(data["start"].isoformat()) if data.get("start") else None
    end = _parse_dt(data["end"].isoformat()) if data.get("end") else None

    with connect() as conn:
        conn.execute(
            """
            INSERT INTO tickets (id, user_id, status, title, description, category, start, end,
                                 venue, address, price, organizer, source_url, image_url, tags,
                                 created_at)
            VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                user_id,
                data["title"],
                data.get("description", ""),
                data.get("category", "Друго"),
                start.isoformat() if start else "",
                end.isoformat() if end else None,
                data.get("venue", ""),
                data.get("address", ""),
                data.get("price"),
                data.get("organizer", ""),
                data.get("source_url", ""),
                data.get("image_url"),
                json.dumps(data.get("tags", []), ensure_ascii=False),
                datetime.now().isoformat(),
            ),
        )
    return get_ticket(ticket_id)  # type: ignore[return-value]


def get_ticket(ticket_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    return _row_to_ticket(row) if row else None


def list_tickets(
    *, status: str | None = None, user_id: str | None = None
) -> list[dict[str, Any]]:
    query = "SELECT * FROM tickets"
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if user_id:
        clauses.append("user_id = ?")
        params.append(user_id)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY created_at DESC"

    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_ticket(r) for r in rows]


def update_ticket(ticket_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """Редакция на тикет от админ (преди одобрение)."""
    fields: list[str] = []
    params: list[Any] = []

    simple = ("title", "description", "category", "venue", "address", "price",
              "organizer", "source_url", "image_url")
    for key in simple:
        if key in data:
            fields.append(f"{key} = ?")
            params.append(data[key])

    if "start" in data and data["start"]:
        start = _parse_dt(data["start"].isoformat())
        fields.append("start = ?")
        params.append(start.isoformat() if start else "")
    if "end" in data:
        end = _parse_dt(data["end"].isoformat()) if data["end"] else None
        fields.append("end = ?")
        params.append(end.isoformat() if end else None)
    if "tags" in data:
        fields.append("tags = ?")
        params.append(json.dumps(data["tags"], ensure_ascii=False))

    if not fields:
        return get_ticket(ticket_id)

    params.append(ticket_id)
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE tickets SET {', '.join(fields)} WHERE id = ?", params
        )
    return get_ticket(ticket_id) if cur.rowcount else None


def review_ticket(
    ticket_id: str,
    *,
    status: str,
    reviewed_by: str,
    note: str | None = None,
    event_id: str | None = None,
) -> dict[str, Any] | None:
    if status not in TICKET_STATUSES:
        raise ValueError(f"Невалиден статус: {status}")
    with connect() as conn:
        cur = conn.execute(
            "UPDATE tickets SET status = ?, reviewed_at = ?, reviewed_by = ?, "
            "review_note = ?, event_id = ? WHERE id = ?",
            (
                status,
                datetime.now().isoformat(),
                reviewed_by,
                note,
                event_id,
                ticket_id,
            ),
        )
    return get_ticket(ticket_id) if cur.rowcount else None


def delete_ticket(ticket_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
    return cur.rowcount > 0


def count_tickets(status: str | None = None) -> int:
    query = "SELECT COUNT(*) AS n FROM tickets"
    params: list[Any] = []
    if status:
        query += " WHERE status = ?"
        params.append(status)
    with connect() as conn:
        row = conn.execute(query, params).fetchone()
    return int(row["n"])


# ---------------------------------------------------------------------- #
# Настройки (ключ/стойност)
# ---------------------------------------------------------------------- #
def get_setting(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (key, value, datetime.now().isoformat()),
        )


def delete_setting(key: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))


# ---------------------------------------------------------------------- #
# Facebook публикации
# ---------------------------------------------------------------------- #
def get_fb_post(event_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM fb_posts WHERE event_id = ?", (event_id,)).fetchone()
    return dict(row) if row else None


def save_fb_post(
    event_id: str,
    *,
    status: str,
    post_id: str | None = None,
    message: str = "",
    error: str | None = None,
) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO fb_posts (event_id, post_id, status, message, error, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                post_id=excluded.post_id, status=excluded.status,
                message=excluded.message, error=excluded.error
            """,
            (event_id, post_id, status, message, error, datetime.now().isoformat()),
        )


def list_fb_posts() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM fb_posts ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def delete_fb_post(event_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM fb_posts WHERE event_id = ?", (event_id,))
    return cur.rowcount > 0


# ---------------------------------------------------------------------- #
# Кеш за геокодиране
# ---------------------------------------------------------------------- #
def get_geo_cache(query: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM geo_cache WHERE query = ?", (query,)).fetchone()
    return dict(row) if row else None


def save_geo_cache(query: str, lat: float, lon: float, label: str = "") -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO geo_cache (query, lat, lon, label, created_at) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(query) DO UPDATE SET lat=excluded.lat, lon=excluded.lon, label=excluded.label
            """,
            (query, lat, lon, label, datetime.now().isoformat()),
        )


def count_geo_cache() -> int:
    with connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM geo_cache").fetchone()
    return int(row["n"])


# ---------------------------------------------------------------------- #
# „Ще дойда“ (присъствие)
# ---------------------------------------------------------------------- #
def add_attendance(event_id: str, user_id: str) -> bool:
    """Отбелязва, че потребителят ще дойде. Връща False, ако вече е отбелязан."""
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO attendance (event_id, user_id, created_at) VALUES (?, ?, ?)
            ON CONFLICT(event_id, user_id) DO NOTHING
            """,
            (event_id, user_id, datetime.now().isoformat()),
        )
    return cur.rowcount > 0


def remove_attendance(event_id: str, user_id: str) -> bool:
    """Маха отбелязването. Връща False, ако не е било отбелязано."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM attendance WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        )
    return cur.rowcount > 0


def has_attendance(event_id: str, user_id: str) -> bool:
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM attendance WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        ).fetchone()
    return row is not None


def count_attendance(event_id: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM attendance WHERE event_id = ?", (event_id,)
        ).fetchone()
    return int(row["n"])


def attendance_counts(event_ids: list[str] | None = None) -> dict[str, int]:
    """Брой „Ще дойда“ за много събития наведнъж (за списъци)."""
    query = "SELECT event_id, COUNT(*) AS n FROM attendance"
    params: list[Any] = []
    if event_ids:
        placeholders = ",".join("?" * len(event_ids))
        query += f" WHERE event_id IN ({placeholders})"
        params = list(event_ids)
    query += " GROUP BY event_id"

    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return {row["event_id"]: int(row["n"]) for row in rows}


def list_attendance_users(event_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Кои потребители ще дойдат (имейл + дата на отбелязване)."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT u.email, a.created_at
            FROM attendance a
            JOIN users u ON u.id = a.user_id
            WHERE a.event_id = ?
            ORDER BY a.created_at
            LIMIT ?
            """,
            (event_id, limit),
        ).fetchall()
    return [{"email": r["email"], "created_at": r["created_at"]} for r in rows]


def user_attendance(user_id: str) -> list[str]:
    """ID-тата на събитията, за които потребителят е натиснал „Ще дойда“."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT event_id FROM attendance WHERE user_id = ?", (user_id,)
        ).fetchall()
    return [r["event_id"] for r in rows]


def delete_attendance_for_event(event_id: str) -> int:
    """Изчиства отбелязванията при изтриване на събитие."""
    with connect() as conn:
        cur = conn.execute("DELETE FROM attendance WHERE event_id = ?", (event_id,))
    return cur.rowcount
