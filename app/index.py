"""Индекс на събитията: търсене, филтриране и подреждане.

`EventIndex` държи събитията в паметта и предоставя:
  * пълнотекстово търсене (заглавие, описание, място, тагове, организатор);
  * филтри по категория, период и „само безплатни“;
  * подреждане по дата / заглавие / категория.

Класът е умишлено независим от източника на данни, за да може по-късно
плейсхолдър данните да бъдат заменени с реално извлечени от Facebook,
без да се пипа API слоят.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta

from .models import CategoryInfo, Event

# Икони за категориите (използват се от frontend-а).
CATEGORY_ICONS: dict[str, str] = {
    "Музика": "🎵",
    "Театър": "🎭",
    "Изложба": "🖼️",
    "Спорт": "🏃",
    "Храна": "🍽️",
    "Образование": "🎓",
    "Кино": "🎬",
    "Детски": "🧸",
    "Общност": "🤝",
    "Друго": "📌",
}

_CYRILLIC_MAP = str.maketrans(
    {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
        "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
        "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
        "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a",
        "ь": "y", "ю": "yu", "я": "ya",
    }
)


def normalize(text: str) -> str:
    """Нормализира текст за търсене: малки букви, без диакритика."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.translate(_CYRILLIC_MAP)


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^\w]+", normalize(text)) if t]


def _naive(dt: datetime | None) -> datetime | None:
    """Привежда aware datetime към локално naive време (индексът работи naive)."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


class EventIndex:
    """Индекс в паметта с търсене и филтри."""

    def __init__(self, events: list[Event] | None = None) -> None:
        self._events: list[Event] = []
        self._search_blob: dict[str, str] = {}
        self.last_indexed: datetime | None = None
        if events:
            self.reindex(events)

    # ------------------------------------------------------------------ #
    # Индексиране
    # ------------------------------------------------------------------ #
    def reindex(self, events: list[Event]) -> None:
        """Заменя съдържанието на индекса с нов набор от събития."""
        self._events = list(events)
        self._search_blob = {}
        for event in self._events:
            parts = [
                event.title,
                event.description,
                event.venue,
                event.address,
                event.organizer,
                event.category,
                " ".join(event.tags),
            ]
            self._search_blob[event.id] = normalize(" ".join(parts))
        self.last_indexed = datetime.now()

    @property
    def events(self) -> list[Event]:
        return list(self._events)

    def get(self, event_id: str) -> Event | None:
        return next((e for e in self._events if e.id == event_id), None)

    # ------------------------------------------------------------------ #
    # Търсене и филтри
    # ------------------------------------------------------------------ #
    def search(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        free_only: bool = False,
        include_past: bool = False,
        sort: str = "date",
        limit: int = 50,
        offset: int = 0,
        now: datetime | None = None,
    ) -> tuple[list[Event], int]:
        """Връща (страница със събития, общ брой резултати)."""
        now = _naive(now) or datetime.now()
        date_from = _naive(date_from)
        date_to = _naive(date_to)
        results = self._events

        if not include_past:
            results = [e for e in results if (e.end or e.start) >= now]

        if category:
            cat_norm = normalize(category)
            results = [e for e in results if normalize(e.category) == cat_norm]

        if date_from:
            results = [e for e in results if e.start >= date_from]
        if date_to:
            results = [e for e in results if e.start <= date_to]

        if free_only:
            results = [
                e
                for e in results
                if e.price is None or normalize(e.price) in {"bezplatno", "free", "0"}
            ]

        if query and query.strip():
            terms = _tokens(query)
            if terms:
                scored: list[tuple[int, Event]] = []
                for event in results:
                    blob = self._search_blob.get(event.id, "")
                    score = sum(1 for term in terms if term in blob)
                    if score:
                        scored.append((score, event))
                scored.sort(key=lambda pair: (-pair[0], pair[1].start))
                results = [event for _, event in scored]

        total = len(results)
        results = self._sort(results, sort)
        page = results[offset : offset + limit]
        return page, total

    @staticmethod
    def _sort(events: list[Event], sort: str) -> list[Event]:
        if sort == "title":
            return sorted(events, key=lambda e: normalize(e.title))
        if sort == "category":
            return sorted(events, key=lambda e: (normalize(e.category), e.start))
        if sort == "newest":
            return sorted(events, key=lambda e: e.posted_at or e.start, reverse=True)
        # default: по дата на провеждане
        return sorted(events, key=lambda e: e.start)

    # ------------------------------------------------------------------ #
    # Агрегати
    # ------------------------------------------------------------------ #
    def categories(self, *, include_past: bool = False, now: datetime | None = None) -> list[CategoryInfo]:
        now = _naive(now) or datetime.now()
        events = self._events
        if not include_past:
            events = [e for e in events if (e.end or e.start) >= now]
        counts = Counter(e.category for e in events)
        return [
            CategoryInfo(name=name, count=count, icon=CATEGORY_ICONS.get(name, "📌"))
            for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

    def stats(self, *, now: datetime | None = None) -> dict:
        now = _naive(now) or datetime.now()
        upcoming = [e for e in self._events if (e.end or e.start) >= now]
        week_end = now + timedelta(days=7)
        this_week = [e for e in upcoming if e.start <= week_end]
        next_event = min(upcoming, key=lambda e: e.start) if upcoming else None
        return {
            "total": len(self._events),
            "upcoming": len(upcoming),
            "this_week": len(this_week),
            "categories": len({e.category for e in upcoming}),
            "next_event": next_event,
            "last_indexed": self.last_indexed,
        }
