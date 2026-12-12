"""Извличане на събития от eventim.bg (официален билетен портал).

Eventim е голям международен билетен портал. Страницата за град Добрич:

    https://www.eventim.bg/city/добрич-7528/?shownonbookable=true

Сайтът е server-side рендиран (custom elements `product-listing`,
`product-group-item`, `product-item`), но изисква реалистични browser
headers — иначе връзката се реже (бот защита). Затова пращаме пълен
набор `Sec-Fetch-*` / `sec-ch-ua` headers.

Структура на HTML-а (опростено):

    <product-listing>
      <product-group-item>              ← серия (напр. „Любовна магия“)
        <listing-item>                  ← заглавие на серията + обхват от дати
        <div class="nested-products">
          <product-item>                ← ЕДНО конкретно събитие
            <div class="listing-subheadline">
              <span>Добрич</span>, пт. 29.01.2027, 18:30
            </div>
            <div class="listing-subheadline">
              <span>Любовна магия - сезон втори</span>
            </div>
            <a href="/event/...-22429587/">Билети</a>
          </product-item>
        </div>
      </product-group-item>
    </product-listing>

Използване:
    from app.eventim_source import fetch_events
    events = fetch_events(limit=50)
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime
from typing import Any

import httpx

from .models import Event
from .post_parser import _find_category

BASE_URL = "https://www.eventim.bg"
CITY_URL = f"{BASE_URL}/city/%D0%B4%D0%BE%D0%B1%D1%80%D0%B8%D1%87-7528/"

# Eventim изисква реалистични browser headers — иначе реже връзката.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "Cache-Control": "max-age=0",
}

# Български съкращения за дни от седмицата, както ги пише Eventim.
WEEKDAYS = {
    "пн": 0,
    "вт": 1,
    "ср": 2,
    "чт": 3,
    "пт": 4,
    "сб": 5,
    "нд": 6,
}

# „Добрич, пт. 29.01.2027, 18:30“
DATE_RE = re.compile(
    r"(?P<city>[^,<]+),\s*(?P<wd>[а-я]{2})\.?\s*"
    r"(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>\d{4}),?\s*"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})",
    re.IGNORECASE,
)

# „15.12.2026 ─ 05.02.2027“ (обхват на серия)
RANGE_RE = re.compile(
    r"(?P<d1>\d{1,2})\.(?P<m1>\d{1,2})\.(?P<y1>\d{4})\s*[─–-]\s*"
    r"(?P<d2>\d{1,2})\.(?P<m2>\d{1,2})\.(?P<y2>\d{4})"
)

# Цена: „Билети от 13,02 EUR*“
PRICE_RE = re.compile(r"от\s*([\d.,]+)\s*(EUR|лв)", re.IGNORECASE)


class EventimSourceError(RuntimeError):
    """Проблем при достъп до eventim.bg."""


# ---------------------------------------------------------------------- #
# Помощни
# ---------------------------------------------------------------------- #
def _clean(value: str | None) -> str:
    """Маха тагове, декодира entities и нормализира интервали."""
    if not value:
        return ""
    text = re.sub(r"<[^>]+>", " ", value)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _parse_event_date(text: str) -> datetime | None:
    """Парсва „Добрич, пт. 29.01.2027, 18:30“ → datetime."""
    m = DATE_RE.search(text)
    if not m:
        return None
    try:
        return datetime(
            int(m.group("year")),
            int(m.group("month")),
            int(m.group("day")),
            int(m.group("hour")),
            int(m.group("minute")),
        )
    except ValueError:
        return None


def _parse_range(text: str) -> tuple[datetime | None, datetime | None]:
    """Парсва „15.12.2026 ─ 05.02.2027“ → (начало, край)."""
    m = RANGE_RE.search(text)
    if not m:
        return None, None
    try:
        start = datetime(int(m.group("y1")), int(m.group("m1")), int(m.group("d1")))
        end = datetime(int(m.group("y2")), int(m.group("m2")), int(m.group("d2")), 23, 59)
        return start, end
    except ValueError:
        return None, None


def _absolute_url(href: str) -> str:
    if not href:
        return ""
    if href.startswith("http"):
        return href
    return BASE_URL + ("" if href.startswith("/") else "/") + href


def _stable_id(key: tuple[str, str]) -> str:
    """Стабилен id от (заглавие, дата).

    `hash()` в Python е рандомизиран между процесите (PYTHONHASHSEED),
    затова не може да се ползва за id в база — при всяко рестартиране
    създаваше нови записи. Тук ползваме md5, който е детерминистичен.
    """
    raw = f"{key[0]}|{key[1]}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:12]


def _slug_title(url: str) -> str:
    """Извлича четимо заглавие от URL-а (fallback)."""
    m = re.search(r"/(?:event|eventseries)/([^/]+)/?$", url)
    if not m:
        return ""
    slug = m.group(1)
    slug = re.sub(r"-\d{6,}$", "", slug)  # маха ID-то в края
    slug = slug.replace("-", " ")
    return slug.strip().capitalize()


# Познати места в Добрич — срещат се в URL-а на събитието.
VENUE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("organova-zala", "Органова зала"),
    ("органова-зала", "Органова зала"),
    ("kontsertna-zala", "Концертна зала"),
    ("концертна-зала", "Концертна зала"),
    ("letен-teatar", "Летен театър"),
    ("летен-театър", "Летен театър"),
    ("dramatichen-teatar", "Драматичен театър"),
    ("драматичен-театър", "Драматичен театър"),
    ("dzhaz-klub", "Джаз клуб"),
    ("джаз-клуб", "Джаз клуб"),
    ("galeria", "Галерия"),
    ("галерия", "Галерия"),
    ("muzei", "Музей"),
    ("музей", "Музей"),
    ("biblioteka", "Библиотека"),
    ("библиотека", "Библиотека"),
    ("ploshtad", "Площад"),
    ("площад", "Площад"),
    ("park", "Парк"),
    ("парк", "Парк"),
    ("stadion", "Стадион"),
    ("стадион", "Стадион"),
    ("zala", "Зала"),
    ("зала", "Зала"),
)


def _venue_from_url(url: str) -> str:
    """Извлича мястото от URL-а на събитието.

    Eventim слага мястото в slug-а, напр.
    `/event/любовна-магия-сезон-втори-органова-зала-добрич-22429587/`
    → „Органова зала“.
    """
    if not url:
        return ""
    m = re.search(r"/event/([^/]+)/?$", url)
    if not m:
        return ""
    slug = m.group(1).lower()
    slug = re.sub(r"-\d{6,}$", "", slug)  # маха ID-то

    for pattern, name in VENUE_PATTERNS:
        if pattern in slug:
            return name
    return ""


def _map_category(title: str, venue: str = "") -> str:
    """Категория по ключови думи.

    Eventim не дава категория в листинга, затова гадаем от заглавието,
    а ако не успеем — от мястото (концертните зали са музика).
    """
    low = title.lower()

    # По-конкретни правила за типичните eventim заглавия.
    if any(w in low for w in ("оркестър", "orchestra", "philharmonie", "симфони")):
        return "Музика"
    if any(w in low for w in ("магия", "сезон", "комедия", "спектакъл", "постановка")):
        return "Театър"
    if any(w in low for w in ("stand up", "стендъп", "stand-up")):
        return "Театър"
    if any(w in low for w in ("концерт", "concert", "live", "tour", "фест")):
        return "Музика"

    guessed = _find_category(title)
    if guessed != "Друго":
        return guessed

    # Fallback по място: концертните зали почти винаги са музика.
    if venue in ("Органова зала", "Концертна зала"):
        return "Музика"
    if venue in ("Драматичен театър", "Летен театър"):
        return "Театър"
    if venue in ("Галерия", "Музей"):
        return "Изложба"

    return "Друго"


# ---------------------------------------------------------------------- #
# Парсване
# ---------------------------------------------------------------------- #
def _split_groups(page: str) -> list[str]:
    """Разделя HTML-а на блокове по `<product-group-item>`.

    Всяка група е една серия (напр. „Любовна магия“) и съдържа:
    - заглавие на серията + обхват от дати
    - снимка (в групата, не в отделните събития)
    - един или повече `<product-item>` с конкретни дати
    """
    blocks = re.split(r"<product-group-item\b", page, flags=re.IGNORECASE)
    return blocks[1:]


def _group_image(group: str) -> str:
    """Снимката на серията (в началото на групата)."""
    # Режем до първия product-item — снимката е преди него.
    head = re.split(r"<product-item\b", group, maxsplit=1, flags=re.IGNORECASE)[0]
    m = re.search(r'<img[^>]+(?:data-src|src)="([^"]+)"', head)
    if not m:
        return ""
    src = m.group(1)
    if src.startswith("data:"):
        return ""
    return _absolute_url(src)


def _group_title(group: str) -> str:
    """Заглавието на серията (първият listing-subheadline преди product-item)."""
    head = re.split(r"<product-item\b", group, maxsplit=1, flags=re.IGNORECASE)[0]
    m = re.search(
        r'<div class="event-listing-city[^"]*"[^>]*>(.*?)</div>', head, re.S | re.IGNORECASE
    )
    if m:
        title = _clean(m.group(1))
        if title:
            return title
    return ""


def _parse_product(block: str, *, group_title: str = "", group_image: str = "") -> dict[str, Any] | None:
    """Извлича данни от един `<product-item>` блок."""
    # Режем до затварящия таг, за да не хванем следващия блок.
    end = block.find("</product-item>")
    body = block[:end] if end > 0 else block

    subheads = re.findall(
        r'<div class="listing-subheadline[^"]*"[^>]*>(.*?)</div>',
        body,
        re.S | re.IGNORECASE,
    )
    if not subheads:
        return None

    when_text = _clean(subheads[0])
    title_text = _clean(subheads[1]) if len(subheads) > 1 else ""

    start = _parse_event_date(when_text)
    if not start:
        return None

    # Линк към събитието
    href = ""
    m = re.search(r'href="(/event/[^"]+)"', body)
    if m:
        href = _absolute_url(m.group(1))

    if not title_text:
        title_text = group_title or _slug_title(href)
    if not title_text:
        return None

    # Град от „Добрич, пт. 29.01.2027, 18:30“
    city = ""
    cm = DATE_RE.search(when_text)
    if cm:
        city = cm.group("city").strip()

    return {
        "title": title_text,
        "start": start,
        "city": city,
        "url": href,
        "image": group_image,
        "venue": _venue_from_url(href),
    }


def _parse_page(page: str, *, limit: int = 100) -> list[Event]:
    """Парсва цялата страница и връща списък събития."""
    events: list[Event] = []
    seen: set[tuple[str, str]] = set()

    for group in _split_groups(page):
        g_title = _group_title(group)
        g_image = _group_image(group)

        for block in re.split(r"<product-item\b", group, flags=re.IGNORECASE)[1:]:
            data = _parse_product(block, group_title=g_title, group_image=g_image)
            if not data:
                continue

            key = (data["title"].lower(), data["start"].isoformat())
            if key in seen:
                continue
            seen.add(key)

            title = data["title"]
            city = data["city"] or "Добрич"
            venue = data["venue"]

            events.append(
                Event(
                    # Детерминистичен id — `hash()` е рандомизиран между
                    # процесите в Python, което създаваше дубликати при
                    # всяко рестартиране.
                    id=f"evt-{_stable_id(key)}",
                    title=title,
                    description="",
                    category=_map_category(title, venue),
                    start=data["start"],
                    end=None,
                    venue=venue,
                    address=city,
                    price=None,
                    organizer="Eventim.bg",
                    source_url=data["url"],
                    image_url=data["image"] or None,
                    tags=["eventim"],
                    posted_at=datetime.now(),
                    is_placeholder=False,
                )
            )

            if len(events) >= limit:
                return events

    return events


# ---------------------------------------------------------------------- #
# Публичен API
# ---------------------------------------------------------------------- #
def fetch_events(*, limit: int = 100, timeout: float = 45.0) -> list[Event]:
    """Изтегля предстоящите събития в Добрич от eventim.bg.

    Връща списък `Event`. Хвърля `EventimSourceError` при проблем.
    """
    url = f"{CITY_URL}?shownonbookable=true"

    try:
        with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=timeout) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise EventimSourceError(f"Мрежова грешка: {exc}") from exc

    if response.status_code != 200:
        raise EventimSourceError(f"Eventim върна HTTP {response.status_code}")

    events = _parse_page(response.text, limit=limit)
    if not events:
        raise EventimSourceError("Не са намерени събития в страницата на Eventim.")

    return events
