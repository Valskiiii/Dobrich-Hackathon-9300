"""Извличане на събития от ycd.bg (Младежки център – Добрич).

Сайтът е WordPress с публичен REST API:

    https://ycd.bg/wp-json/wp/v2/posts

За разлика от visit.dobrich.bg, тук **няма** специализиран плъгин за
събития — публикациите са новини, а датата на събитието е в заглавието
или в текста („Общуване без агресия | 09.12.2026 г.“). Затова:

1. Изтегляме последните N публикации през REST API-то.
2. Търсим дата в заглавието, после в началото на текста.
3. Пропускаме публикациите без дата или с минала дата.
4. Взимаме снимката през `/wp/v2/media/{id}`.

Мястото е винаги Младежки център – Добрич (пл. „Стария орех“ 1), освен
ако в текста не е споменато друго.

Използване:
    from app.ycd_source import fetch_events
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

BASE_URL = "https://ycd.bg"
API = f"{BASE_URL}/wp-json/wp/v2"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Language": "bg-BG,bg;q=0.9,en;q=0.8",
}

# Адресът на Младежкия център — ползва се по подразбиране.
DEFAULT_VENUE = "Младежки център – Добрич"
DEFAULT_ADDRESS = "пл. „Стария орех“ 1, Добрич"

# Категории в сайта → наши категории.
CATEGORY_MAP: dict[str, str] = {
    "конкурс": "Образование",
    "конкурси": "Образование",
    "обучение": "Образование",
    "образование": "Образование",
    "кампания": "Общност",
    "доброволчество": "Общност",
    "изложение": "Изложба",
    "изложба": "Изложба",
    "галерия": "Изложба",
    "концерт": "Музика",
    "музика": "Музика",
    "рок": "Музика",
    "поп": "Музика",
    "театър": "Театър",
    "танци": "Музика",
    "спорт": "Спорт",
    "игри": "Детски",
    "деца": "Детски",
    "младеж": "Общност",
}

MONTHS = {
    "януари": 1,
    "февруари": 2,
    "март": 3,
    "април": 4,
    "май": 5,
    "юни": 6,
    "юли": 7,
    "август": 8,
    "септември": 9,
    "октомври": 10,
    "ноември": 11,
    "декември": 12,
}

# „09.12.2026“, „9.12.2026 г.“
DATE_DOT = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")
# „9 декември 2026“
DATE_WORD = re.compile(
    r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})", re.IGNORECASE
)
# Диапазон от дати: „04-12.12.2026“, „04–12.12.2026“, „4-12 декември 2026“
# Групи 1-4: „04-12.12.2026“ → (04, 12, 12, 2026)
# Групи 5-8: „4-12 декември 2026“ → (4, 12, декември, 2026)
DATE_RANGE = re.compile(
    r"(\d{1,2})\s*[-–—]\s*(\d{1,2})\.(\d{1,2})\.(\d{4})"
    r"|(\d{1,2})\s*[-–—]\s*(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})",
    re.IGNORECASE,
)
# Час: изискваме контекст, за да не хванем част от дата.
TIME_RE = re.compile(
    r"(?:^|[\s,|(])(?:от|в|начало|старт)?\s*(\d{1,2})[:.](\d{2})\s*(?:ч\.?|часа|h\b)",
    re.IGNORECASE,
)


class YcdSourceError(RuntimeError):
    """Проблем при достъп до ycd.bg."""


# ---------------------------------------------------------------------- #
# Помощни
# ---------------------------------------------------------------------- #
def _clean_html(value: str | None) -> str:
    """Маха HTML тагове, декодира entities и нормализира интервали."""
    if not value:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _find_dates(text: str) -> list[datetime]:
    """Връща всички дати, намерени в текста."""
    out: list[datetime] = []

    for m in DATE_DOT.finditer(text):
        try:
            out.append(datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))))
        except ValueError:
            continue

    for m in DATE_WORD.finditer(text):
        try:
            out.append(datetime(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))))
        except (ValueError, KeyError):
            continue

    return out


def _find_time(text: str) -> tuple[int, int] | None:
    """Търси час във формат „14:00“, „19.30 ч.“."""
    for m in TIME_RE.finditer(text):
        hour = int(m.group(1))
        minute = int(m.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    return None


def _find_range(text: str) -> tuple[datetime, datetime] | None:
    """Търси диапазон от дати — „04-12.12.2026“ или „4-12 декември 2026“.

    Връща `(начало, край)`. Много публикации в ycd.bg описват кампания,
    която тече няколко дни; ако хванем само крайната дата, събитието
    изчезва от списъка още в първия си ден.
    """
    m = DATE_RANGE.search(text)
    if not m:
        return None

    try:
        if m.group(1):  # „04-12.12.2026“
            day_from = int(m.group(1))
            day_to = int(m.group(2))
            month = int(m.group(3))
            year = int(m.group(4))
        else:  # „4-12 декември 2026“
            day_from = int(m.group(5))
            day_to = int(m.group(6))
            month = MONTHS[m.group(7).lower()]
            year = int(m.group(8))

        start = datetime(year, month, day_from)
        end = datetime(year, month, day_to)
    except (ValueError, KeyError):
        return None

    if end < start:
        return None
    return start, end


def _map_category(title: str, content: str) -> str:
    """Категория по ключови думи от заглавието и текста."""
    low = f"{title} {content}".lower()

    for key, mapped in CATEGORY_MAP.items():
        if key in low:
            return mapped

    guessed = _find_category(f"{title}\n{content}")
    return guessed if guessed != "Друго" else "Общност"


def _clean_title(raw: str) -> str:
    """Маха датата от заглавието — тя отива в полето `start`."""
    title = _clean_html(raw)
    original = title

    # 1. Диапазон: „Кампания | 04-12.12.2026 г.“
    title = DATE_RANGE.sub("", title)
    # 2. Единична дата: „Общуване без агресия | 09.12.2026 г.“
    title = DATE_DOT.sub("", title)
    title = DATE_WORD.sub("", title)

    # 3. Махаме останалите разделители и „г.“ в края.
    title = re.sub(r"\s*[|I]\s*$", "", title)
    title = re.sub(r"\s*[|I]\s*[|I]\s*", " ", title)
    title = re.sub(r"\s*\bг\.?\s*$", "", title)
    title = re.sub(r"\s{2,}", " ", title)
    title = title.strip(" -–|,.")

    return title or original.strip()


def _short_description(content: str, *, title: str = "", limit: int = 400) -> str:
    """Първите няколко изречения от текста, без повтореното заглавие."""
    text = _clean_html(content)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]

    # Махаме редовете, които са само заглавие/дата/хаштаг.
    cleaned: list[str] = []
    title_low = title.lower().strip()
    for line in lines:
        low = line.lower().strip()
        if not low:
            continue
        # Същият ред като заглавието (или началото му).
        if title_low and (low == title_low or low.startswith(title_low[:40])):
            continue
        # Само хаштаг.
        if low.startswith("#") and len(low) < 60:
            continue
        # Само дата.
        if DATE_DOT.fullmatch(low) or DATE_WORD.fullmatch(low):
            continue
        cleaned.append(line)

    text = " ".join(cleaned)
    text = re.sub(r"\s+", " ", text).strip()

    if len(text) > limit:
        cut = text[:limit]
        dot = cut.rfind(". ")
        text = cut[: dot + 1] if dot > limit * 0.5 else cut.rsplit(" ", 1)[0] + "…"

    return text


# ---------------------------------------------------------------------- #
# Публичен API
# ---------------------------------------------------------------------- #
def _fetch_posts(client: httpx.Client, *, pages: int = 3, per_page: int = 100) -> list[dict[str, Any]]:
    """Изтегля последните публикации (най-новите първи)."""
    posts: list[dict[str, Any]] = []

    for page in range(1, pages + 1):
        try:
            response = client.get(
                f"{API}/posts",
                params={
                    "per_page": per_page,
                    "page": page,
                    "orderby": "date",
                    "order": "desc",
                    "_fields": "id,date,link,title,content,excerpt,featured_media,categories",
                },
            )
        except httpx.HTTPError as exc:
            raise YcdSourceError(f"Мрежова грешка: {exc}") from exc

        if response.status_code == 400:
            # WordPress връща 400, когато страницата е извън обхвата.
            break
        if response.status_code != 200:
            raise YcdSourceError(f"ycd.bg върна HTTP {response.status_code}")

        batch = response.json()
        if not batch:
            break

        posts.extend(batch)
        if len(batch) < per_page:
            break

    return posts


def _fetch_image(client: httpx.Client, media_id: int) -> str:
    """URL на снимката към публикацията."""
    if not media_id:
        return ""
    try:
        response = client.get(f"{API}/media/{media_id}", params={"_fields": "source_url"})
        if response.status_code == 200:
            return response.json().get("source_url", "")
    except httpx.HTTPError:
        pass
    return ""


def _to_event(post: dict[str, Any], image_url: str, *, now: datetime) -> Event | None:
    """Превръща публикация в `Event`, ако има бъдеща дата."""
    raw_title = post.get("title", {}).get("rendered", "")
    content = post.get("content", {}).get("rendered", "")

    title = _clean_title(raw_title)
    if not title:
        return None

    clean_title_text = _clean_html(raw_title)
    clean_content = _clean_html(content)

    # 1. Диапазон от дати („04-12.12.2026“) — най-точен за многодневни прояви.
    date_range = _find_range(clean_title_text) or _find_range(clean_content[:600])

    # 2. Единична дата от заглавието (най-надеждно).
    dates = _find_dates(clean_title_text)

    # 3. Ако няма — от началото на текста.
    if not dates:
        dates = _find_dates(clean_content[:600])

    if date_range:
        start, end = date_range
        # Ако диапазонът вече е приключил — пропускаме.
        if end.date() < now.date():
            return None
    elif dates:
        # Взимаме най-ранната бъдеща дата; ако няма бъдеща — пропускаме.
        future = sorted(d for d in dates if d.date() >= now.date())
        if not future:
            return None
        start = future[0]
        end = None
    else:
        return None

    # Час — само ако има ясен контекст („от 14:00 ч.“), иначе 10:00.
    time_part = _find_time(clean_title_text) or _find_time(clean_content[:400])
    if time_part:
        start = start.replace(hour=time_part[0], minute=time_part[1])
        if end:
            end = end.replace(hour=time_part[0], minute=time_part[1])
    else:
        start = start.replace(hour=10, minute=0)
        if end:
            end = end.replace(hour=18, minute=0)

    description = _short_description(content, title=title)
    category = _map_category(title, description)

    return Event(
        id=f"ycd-{post['id']}",
        title=title,
        description=description,
        category=category,
        start=start,
        end=end,
        venue=DEFAULT_VENUE,
        address=DEFAULT_ADDRESS,
        price=None,
        organizer="Младежки център – Добрич",
        source_url=post.get("link", ""),
        image_url=image_url or None,
        tags=["ycd", "младежки център"],
        posted_at=datetime.now(),
        is_placeholder=False,
    )


def fetch_events(
    *,
    limit: int = 50,
    lookback_days: int = 0,
    timeout: float = 30.0,
) -> list[Event]:
    """Изтегля предстоящите събития от ycd.bg.

    Връща списък `Event`. Хвърля `YcdSourceError` при проблем с мрежата.

    `lookback_days` позволява да се включат и събития, започнали преди
    няколко дни (напр. двудневен форум).
    """
    now = datetime.now()
    earliest = now - timedelta(days=lookback_days)

    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=timeout) as client:
        posts = _fetch_posts(client)
        if not posts:
            raise YcdSourceError("Не са намерени публикации в ycd.bg.")

        events: list[Event] = []
        seen: set[tuple[str, str]] = set()

        for post in posts:
            image = _fetch_image(client, post.get("featured_media") or 0)
            event = _to_event(post, image, now=earliest)
            if not event:
                continue

            key = (event.title.lower(), event.start.isoformat())
            if key in seen:
                continue
            seen.add(key)

            events.append(event)
            if len(events) >= limit:
                break

    return events
