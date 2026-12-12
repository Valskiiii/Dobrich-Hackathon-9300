"""Извличане на прожекциите от Кино Арена DS Park Добрич.

Сайтът kinoarena.com има отделна страница за всеки ден:

    https://www.kinoarena.com/bg/cinema/kino-arena-dobrich/movies/12-12-2026

Страницата е HTML (не REST API), но структурата е стабилна:

    <div class="scheduleRow">
      <aside class="sideInfo">
        <div class="movieBox"><img class="thumbnail" src="…"></div>
      </aside>
      <div class="contentWrapper">
        <header class="rowHeader">
          <h5 class="title"><a href="/bg/movie/slug">Заглавие</a></h5>
        </header>
        <div class="timeTable">
          <div class="row">
            <div class="timelineSet">
              <span class="time">19:00</span>   ← един прожекция
              <span class="time">21:30</span>
            </div>
          </div>
        </div>
      </div>
    </div>

Всяка прожекция става **отделно събитие**, защото приложението показва
събития по начален час — така „Дюн в 19:00“ и „Дюн в 21:30“ се виждат
като два отделни записа в програмата за деня.

Използване:
    from app.kino_source import fetch_events
    events = fetch_events(days=7)
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from .models import Event

BASE_URL = "https://www.kinoarena.com"
CINEMA_PATH = "/bg/cinema/kino-arena-dobrich"
MOVIES_URL = f"{BASE_URL}{CINEMA_PATH}/movies"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "bg-BG,bg;q=0.9,en;q=0.8",
}

VENUE = "Кино Арена DS Park Добрич"
ADDRESS = "бул. „Добруджа“ 4, Ритейл Парк DS PARK, ет. 1, Добрич"
ORGANIZER = "Кино Арена"
# Единна цена за всички прожекции. Сайтът не дава цени в програмата,
# затова слагаме фиксирана стойност — така събитията не излизат „Безплатно“.
PRICE = "8.50 €"
# Координатите са от официалния линк „Виж ни на картата“ на сайта.
LAT = 43.568659276540174
LON = 27.84747841337525

# Колко дни напред да обхождаме. Сайтът показва ~13 дни.
DEFAULT_DAYS = 7
MAX_DAYS = 14

# `<div class="scheduleRow">…</div>` — но внимаваме с вложените div-ове,
# затова режем по следващия `scheduleRow` или края.
ROW_SPLIT = re.compile(r'<div class="scheduleRow"', re.IGNORECASE)
TITLE_RE = re.compile(
    r'<h5 class="title">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE
)
IMG_RE = re.compile(r'<img[^>]*class="thumbnail"[^>]*src="([^"]+)"', re.IGNORECASE)
IMG_RE_ALT = re.compile(r'<img[^>]*src="([^"]+)"[^>]*class="thumbnail"', re.IGNORECASE)
TIME_RE = re.compile(r'<span class="time"[^>]*>(\d{1,2}:\d{2})</span>', re.IGNORECASE)
BOOKING_RE = re.compile(r'href="(/bg/booking/[^"]+)"', re.IGNORECASE)
# `<em class="gold"><strong>премиера</strong> Петък, 04.12.2026</em>`
PREMIERE_RE = re.compile(
    r'<em class="gold">\s*<strong>([^<]+)</strong>\s*([^<]*)</em>', re.IGNORECASE
)
# Възрастово ограничение: `<span class="scheduleAgeRating__text"><p>…</p></span>`
AGE_RE = re.compile(
    r'<span class="scheduleAgeRating__text">\s*<p>(.*?)</p>', re.DOTALL | re.IGNORECASE
)
# Технология: `<div class="item" data-title="LUXE">`
ATTR_RE = re.compile(r'<div class="item" data-title="([^"]+)"', re.IGNORECASE)


class KinoSourceError(RuntimeError):
    """Проблем при достъп до kinoarena.com."""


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


def _absolute(url: str) -> str:
    """Правен абсолютен URL от относителен."""
    if not url:
        return ""
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        return BASE_URL + url
    return url


def _stable_id(title: str, start: datetime) -> str:
    """Детерминистичен id — `hash()` е рандомизиран между процесите."""
    raw = f"{title.lower()}|{start.isoformat()}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:12]


def _map_category(title: str, age: str) -> str:
    """Всичко от киното е „Кино“, освен детските заглавия."""
    low = f"{title} {age}".lower()
    kids = (
        "астерикс",
        "вещерия",
        "работилницата",
        "дядо коледа",
        "котаракът",
        "зайко",
        "мечо",
        "принцес",
        "феи",
        "играчки",
    )
    if any(word in low for word in kids):
        return "Детски"
    return "Кино"


def _day_url(day: date) -> str:
    """URL на програмата за конкретен ден."""
    return f"{MOVIES_URL}/{day.strftime('%d-%m-%Y')}"


def _split_rows(page: str) -> list[str]:
    """Реже HTML-а на отделни `.scheduleRow` блокове."""
    parts = ROW_SPLIT.split(page)
    # parts[0] е всичко преди първия scheduleRow — изхвърляме го.
    return parts[1:]


def _parse_row(block: str, day: date) -> list[dict[str, Any]]:
    """Парсва един филмов блок → списък от прожекции (по една на час)."""
    title_match = TITLE_RE.search(block)
    if not title_match:
        return []

    movie_path = title_match.group(1)
    title = _clean(title_match.group(2))
    if not title:
        return []

    img_match = IMG_RE.search(block) or IMG_RE_ALT.search(block)
    image = _absolute(img_match.group(1)) if img_match else ""

    age_match = AGE_RE.search(block)
    age = _clean(age_match.group(1)) if age_match else ""

    # Технология (LUXE, Digital, 3D, IMAX…) — слагаме я като таг.
    techs = [t for t in ATTR_RE.findall(block) if t and t.lower() not in {"bg subtitles"}]

    # Премиера/предпремиера — само информативно, слагаме в описанието.
    premiere_match = PREMIERE_RE.search(block)
    premiere = ""
    if premiere_match:
        label = _clean(premiere_match.group(1))
        when = _clean(premiere_match.group(2))
        premiere = f"{label} {when}".strip()

    # Всички часове в блока, заедно с линка за резервация до тях.
    times = TIME_RE.findall(block)
    if not times:
        return []

    bookings = BOOKING_RE.findall(block)

    out: list[dict[str, Any]] = []
    for index, raw_time in enumerate(times):
        try:
            hour, minute = (int(x) for x in raw_time.split(":"))
            start = datetime(day.year, day.month, day.day, hour, minute)
        except ValueError:
            continue

        booking = _absolute(bookings[index]) if index < len(bookings) else ""

        out.append(
            {
                "title": title,
                "start": start,
                "image": image,
                "age": age,
                "techs": techs,
                "premiere": premiere,
                "movie_url": _absolute(movie_path),
                "booking_url": booking,
            }
        )

    return out


def _parse_page(page: str, day: date) -> list[dict[str, Any]]:
    """Парсва цялата страница за един ден.

    Изнася се отделно, за да може да се тества офлайн с фиктивен HTML.
    """
    out: list[dict[str, Any]] = []
    for block in _split_rows(page):
        out.extend(_parse_row(block, day))
    return out


def _description(item: dict[str, Any]) -> str:
    """Кратко описание от наличните данни (сайтът не дава резюме)."""
    parts: list[str] = []

    if item["techs"]:
        parts.append("Формат: " + ", ".join(item["techs"]) + ".")
    if item["age"]:
        parts.append(item["age"][0].upper() + item["age"][1:] + ".")
    if item["premiere"]:
        parts.append(item["premiere"][0].upper() + item["premiere"][1:] + ".")

    return " ".join(parts)


# ---------------------------------------------------------------------- #
# Публичен API
# ---------------------------------------------------------------------- #
def _fetch_day(client: httpx.Client, day: date) -> str:
    """Изтегля HTML-а на програмата за един ден."""
    try:
        response = client.get(_day_url(day))
    except httpx.HTTPError as exc:
        raise KinoSourceError(f"Мрежова грешка: {exc}") from exc

    if response.status_code == 404:
        return ""  # няма програма за този ден
    if response.status_code != 200:
        raise KinoSourceError(f"kinoarena.com върна HTTP {response.status_code}")

    return response.text


def fetch_events(
    *,
    days: int = DEFAULT_DAYS,
    limit: int = 500,
    timeout: float = 30.0,
) -> list[Event]:
    """Изтегля предстоящите прожекции в Кино Арена Добрич.

    Връща списък `Event` — по едно на прожекция. Хвърля `KinoSourceError`
    при проблем с мрежата.

    Миналите часове се пропускат: ако днес е 20:00, прожекцията в 19:00
    днес вече не се връща.
    """
    now = datetime.now()
    days = max(1, min(days, MAX_DAYS))

    events: list[Event] = []
    seen: set[str] = set()

    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=timeout) as client:
        for offset in range(days):
            day = (now + timedelta(days=offset)).date()

            page = _fetch_day(client, day)
            if not page:
                continue

            for item in _parse_page(page, day):
                start: datetime = item["start"]
                if start < now:
                    continue  # вече е минало

                key = f"{item['title'].lower()}|{start.isoformat()}"
                if key in seen:
                    continue
                seen.add(key)

                tags = ["кино", "kino arena", "добрич"]
                for tech in item["techs"]:
                    tag = tech.lower()
                    if tag not in tags:
                        tags.append(tag)

                events.append(
                    Event(
                        id=f"kino-{_stable_id(item['title'], start)}",
                        title=item["title"],
                        description=_description(item),
                        category=_map_category(item["title"], item["age"]),
                        start=start,
                        end=None,
                        venue=VENUE,
                        address=ADDRESS,
                        price=PRICE,
                        organizer=ORGANIZER,
                        source_url=item["booking_url"] or item["movie_url"] or MOVIES_URL,
                        image_url=item["image"] or None,
                        tags=tags,
                        posted_at=datetime.now(),
                        is_placeholder=False,
                    )
                )

                if len(events) >= limit:
                    return events

    return events
