"""Извличане на събития от visit.dobrich.bg (официален туристически портал).

Сайтът е WordPress с плъгина **The Events Calendar**, който предоставя
публичен REST API:

    https://visit.dobrich.bg/wp-json/tribe/events/v1/events

Това е официален, документиран endpoint — за разлика от скрейпването на
Facebook, тук няма нарушение на условията за ползване и няма анти-бот
защита. API-то връща структурирани данни (дати, място, цена, категории,
организатор), така че не се налага HTML парсване.

Използване:
    from app.dobrich_source import fetch_events
    events = fetch_events(limit=50)
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from typing import Any

import httpx

from .models import Event
from .post_parser import _find_category

BASE_URL = "https://visit.dobrich.bg"
EVENTS_ENDPOINT = f"{BASE_URL}/wp-json/tribe/events/v1/events"

# Категориите на сайта → нашите категории.
# Реалните категории на visit.dobrich.bg (проверени): Концерти, Литература,
# Изложби, Театър, Общоградски събития, Работилница, Фестивали, Пленер,
# Семинар.
CATEGORY_MAP: dict[str, str] = {
    "концерти": "Музика",
    "концерт": "Музика",
    "музика": "Музика",
    "фестивали": "Музика",
    "фестивал": "Музика",
    "театър": "Театър",
    "театрални": "Театър",
    "куклен": "Театър",
    "изложби": "Изложба",
    "изложба": "Изложба",
    "пленер": "Изложба",
    "литература": "Образование",
    "семинар": "Образование",
    "образование": "Образование",
    "обучения": "Образование",
    "работилница": "Образование",
    "уъркшоп": "Образование",
    "спорт": "Спорт",
    "кулинарни": "Храна",
    "храна": "Храна",
    "кино": "Кино",
    "деца": "Детски",
    "детски": "Детски",
    "общоградски събития": "Общност",
    "събития": "Общност",
}


class DobrichSourceError(RuntimeError):
    """Проблем при достъп до visit.dobrich.bg."""


# ---------------------------------------------------------------------- #
# Помощни
# ---------------------------------------------------------------------- #
def _clean_html(value: str | None) -> str:
    """Маха HTML тагове и декодира entities."""
    if not value:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _map_category(
    categories: list[dict[str, Any]] | None,
    *,
    title: str = "",
    description: str = "",
) -> str:
    """Категория от сайта → наша категория.

    Ако сайтът няма категория („No Category Given“), правим fallback
    по ключови думи от заглавието и описанието.
    """
    for cat in categories or []:
        name = (cat.get("name") or "").strip().lower()
        if name in CATEGORY_MAP:
            return CATEGORY_MAP[name]
        for key, mapped in CATEGORY_MAP.items():
            if key in name:
                return mapped

    guessed = _find_category(f"{title}\n{description}")
    return guessed if guessed != "Друго" else "Друго"


def _extract_tags(description: str, categories: list[dict[str, Any]] | None) -> list[str]:
    tags: list[str] = []
    for cat in categories or []:
        name = (cat.get("name") or "").strip().lower()
        if name and name not in tags:
            tags.append(name)
    for match in re.findall(r"#([\wа-яА-Я\-]+)", description or ""):
        low = match.lower()
        if low not in tags:
            tags.append(low)
    return tags[:8]


def _first_dict(value: Any) -> dict[str, Any]:
    """API-то връща venue като обект, но organizer като списък."""
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return {}


def _to_event(raw: dict[str, Any]) -> Event | None:
    """Превръща един запис от API-то в наш `Event`."""
    start = _parse_dt(raw.get("start_date"))
    if not start:
        return None

    title = _clean_html(raw.get("title"))
    if not title:
        return None

    description = _clean_html(raw.get("description")) or _clean_html(raw.get("excerpt"))
    venue_data = _first_dict(raw.get("venue"))
    organizer_data = _first_dict(raw.get("organizer"))

    venue = _clean_html(venue_data.get("venue"))
    address_parts = [
        _clean_html(venue_data.get("address")),
        _clean_html(venue_data.get("city")),
    ]
    address = ", ".join(p for p in address_parts if p)

    cost = _clean_html(raw.get("cost")) or None
    if cost and cost.lower() in {"0", "0.00", "free"}:
        cost = "Безплатно"

    image = raw.get("image")
    image_url = image.get("url") if isinstance(image, dict) else None

    return Event(
        id=f"vd-{raw.get('id')}",
        title=title,
        description=description[:2000],
        category=_map_category(
            raw.get("categories"), title=title, description=description
        ),
        start=start,
        end=_parse_dt(raw.get("end_date")),
        venue=venue,
        address=address,
        price=cost,
        organizer=_clean_html(organizer_data.get("organizer")),
        source_url=raw.get("url") or "",
        image_url=image_url,
        tags=_extract_tags(description, raw.get("categories")),
        posted_at=_parse_dt(raw.get("date")),
        is_placeholder=False,
    )


# ---------------------------------------------------------------------- #
# Публична функция
# ---------------------------------------------------------------------- #
def fetch_events(
    *,
    limit: int = 100,
    start_date: datetime | None = None,
    include_ongoing: bool = True,
    lookback_days: int = 60,
    timeout: float = 20.0,
) -> list[Event]:
    """Извлича събития от visit.dobrich.bg.

    API-то по подразбиране връща само събития, които **започват** от днес
    нататък. Така многоседмични събития (напр. коледен базар от 5 до 19
    декември) изчезват, след като започнат — макар още да текат.

    Затова при `include_ongoing=True` правим втора заявка назад във
    времето и добавяме само тези, чийто край е в бъдещето.

    Args:
        limit: максимален брой събития на заявка (API-то дава до 100).
        start_date: от коя дата нататък (по подразбиране — от днес).
        include_ongoing: включи и започналите, но още неприключили събития.
        lookback_days: колко дни назад да търсим текущи събития.
        timeout: таймаут за HTTP заявката в секунди.

    Raises:
        DobrichSourceError: при мрежова грешка или неочакван отговор.
    """
    now = datetime.now()

    def _request(params: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                response = client.get(EVENTS_ENDPOINT, params=params)
        except httpx.HTTPError as exc:
            raise DobrichSourceError(f"Няма връзка с visit.dobrich.bg: {exc}") from exc

        if response.status_code != 200:
            raise DobrichSourceError(
                f"visit.dobrich.bg върна {response.status_code} за {EVENTS_ENDPOINT}"
            )
        try:
            return response.json().get("events") or []
        except ValueError as exc:
            raise DobrichSourceError("Невалиден JSON от visit.dobrich.bg") from exc

    # 1) Предстоящи (започват от днес нататък).
    params: dict[str, Any] = {
        "per_page": min(max(limit, 1), 100),
        "page": 1,
        "status": "publish",
    }
    if start_date:
        params["start_date"] = start_date.strftime("%Y-%m-%d")

    raw_events = _request(params)

    # 2) Текущи — започнали преди днес, но още не са приключили.
    # ВАЖНО: не подаваме `end_date` — API-то тогава изключва събития,
    # чийто край е след датата (точно многоседмичните, които търсим).
    if include_ongoing:
        lookback = (start_date or now) - timedelta(days=max(lookback_days, 1))
        ongoing_params = {
            "per_page": min(max(limit, 1), 100),
            "page": 1,
            "status": "publish",
            "start_date": lookback.strftime("%Y-%m-%d"),
        }
        seen = {raw.get("id") for raw in raw_events}
        for raw in _request(ongoing_params):
            if raw.get("id") in seen:
                continue
            start = _parse_dt(raw.get("start_date"))
            end = _parse_dt(raw.get("end_date"))
            # Само ако вече е започнало и още тече.
            if start and end and start <= now <= end:
                raw_events.append(raw)
                seen.add(raw.get("id"))

    events: list[Event] = []
    for raw in raw_events:
        event = _to_event(raw)
        if event:
            events.append(event)

    events.sort(key=lambda e: e.start)
    return events[:limit]


def fetch_event_by_url(url: str, *, timeout: float = 20.0) -> Event | None:
    """Извлича едно събитие по линка му от visit.dobrich.bg."""
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    if not slug:
        return None

    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.get(EVENTS_ENDPOINT, params={"search": slug, "per_page": 5})
    except httpx.HTTPError as exc:
        raise DobrichSourceError(f"Няма връзка с visit.dobrich.bg: {exc}") from exc

    if response.status_code != 200:
        return None

    for raw in response.json().get("events") or []:
        if (raw.get("url") or "").rstrip("/") == url.rstrip("/"):
            return _to_event(raw)
    return None
