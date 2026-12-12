"""Извличане на актуалните спектакли от dramadobrich.com.

Сайтът на Драматичен театър „Йордан Йовков“ е WordPress, но **без плъгин
за събития** — програмата е обикновена HTML таблица в страницата
„Програма“:

    https://www.dramadobrich.com/програма/

Таблицата има пет колони:

    Дата | Час | Спектакъл / Събитие | Място / Сцена | Статус

Особености, които определят парсера:

1. **Няма година.** Датите са от вида `2.11.`, `30.11.`. Годината се
   извежда от полето `modified` на страницата — така декемврийска
   програма, обновена в края на декември, не става на миналата година,
   а януарска програма, обновена в края на декември, отива в следващата.
2. **Има турнета.** Статус `Турне` означава спектакъл в друг град
   (Тутракан, Варна, Бургас…) — такива **не** се взимат, защото
   приложението е за Добрич. `Наша сцена` и `Гостува` са в театъра в
   Добрич и се взимат.
3. **Часът често липсва** (`–`). Тогава слагаме 19:00 — стандартният
   начален час на театъра.
4. **Снимките** не са в таблицата. Взимат се от карусела на началната
   страница, където всяка пиеса има постер с надпис (figcaption).

Използване:
    from app.drama_source import fetch_events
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

BASE_URL = "https://www.dramadobrich.com"
API = f"{BASE_URL}/wp-json/wp/v2"

# Страницата „Програма“ — там е таблицата с датите.
PROGRAM_PAGE_ID = 1593
# Началната страница — там са постерите на пиесите.
HOME_PAGE_ID = 147

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Language": "bg-BG,bg;q=0.9,en;q=0.8",
}

VENUE = "Драматичен театър „Йордан Йовков“"
ADDRESS = "ул. „Независимост“ 4, Добрич"
ORGANIZER = "ДТ „Йордан Йовков“ – Добрич"

# Статуси, които означават „в Добрич“. „Турне“ е в друг град → пропускаме.
LOCAL_STATUSES = {"наша сцена", "гостува"}

# Час по подразбиране, когато в таблицата има „–“.
DEFAULT_HOUR = 19

# `<td>2.11.</td>`
DATE_CELL = re.compile(r"^(\d{1,2})\.(\d{1,2})\.$")
# `<td>19:00 ч.</td>`
TIME_CELL = re.compile(r"^(\d{1,2})[:.](\d{2})")
# `<tr>…</tr>`
ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
# `<td>…</td>`
CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.DOTALL | re.IGNORECASE)
# Постер в карусела: `<figure>…<img src="…">…<figcaption>Име</figcaption>…</figure>`
FIGURE_RE = re.compile(r"<figure[\s\S]*?</figure>", re.IGNORECASE)
IMG_SRC_RE = re.compile(r"<img[^>]*\bsrc=\"([^\"]+)\"", re.IGNORECASE)
FIGCAPTION_RE = re.compile(r"<figcaption[^>]*>([\s\S]*?)</figcaption>", re.IGNORECASE)
# Visual Composer shortcodes: `[vc_row ...]`, `[/vc_column_text]`
SHORTCODE_RE = re.compile(r"\[/?[a-z_][^\]]*\]", re.IGNORECASE)


class DramaSourceError(RuntimeError):
    """Проблем при достъп до dramadobrich.com."""


# ---------------------------------------------------------------------- #
# Помощни
# ---------------------------------------------------------------------- #
def _clean_html(value: str | None) -> str:
    """Маха тагове, shortcodes и нормализира интервали."""
    if not value:
        return ""
    text = SHORTCODE_RE.sub(" ", value)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _cell_text(cell: str) -> str:
    """Текстът на една клетка без тагове."""
    return _clean_html(cell).strip()


def _clean_title(raw: str) -> str:
    """Маха българските кавички и излишните интервали от заглавието."""
    title = _cell_text(raw)
    title = title.strip("„“\"'«» ")
    title = re.sub(r"\s{2,}", " ", title)
    return title.strip()


def _infer_year(month: int, modified: datetime, now: datetime) -> int:
    """Извежда годината на събитието от датата на обновяване на страницата.

    Таблицата няма година, затова ползваме `modified` на страницата:
    програмата се обновява за текущия месец. Ако месецът на събитието е
    „заднал“ спрямо месеца на обновяване с повече от половин година,
    значи е от следващата година (напр. декемврийска програма, обновена
    на 28.12, съдържа януарски дати → януари е следващата година).
    """
    year = modified.year
    if modified.month - month > 6:
        year += 1

    # Предпазна мярка: ако изведената дата е много назад, вдигаме годината.
    try:
        candidate = datetime(year, month, 1)
    except ValueError:
        return year
    while candidate < now.replace(day=1) and (now - candidate).days > 300:
        year += 1
        try:
            candidate = datetime(year, month, 1)
        except ValueError:
            break
    return year


def _stable_id(title: str, start: datetime) -> str:
    """Детерминистичен id — `hash()` е рандомизиран между процесите."""
    raw = f"{title.lower()}|{start.isoformat()}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:12]


def _map_category(title: str) -> str:
    """Всичко от драматичния театър е театър, освен детските заглавия."""
    low = title.lower()
    if any(word in low for word in ("куклите", "аладин", "съкровището", "джуджи", "хитър петър")):
        return "Детски"
    return "Театър"


def _posters(home_html: str) -> dict[str, str]:
    """Карта „заглавие на пиеса“ → URL на постера от карусела."""
    out: dict[str, str] = {}

    for block in FIGURE_RE.findall(home_html):
        img = IMG_SRC_RE.search(block)
        cap = FIGCAPTION_RE.search(block)
        if not img or not cap:
            continue

        title = _clean_title(cap.group(1))
        if not title:
            continue

        src = img.group(1).strip()
        if src.startswith("//"):
            src = "https:" + src
        elif src.startswith("/"):
            src = BASE_URL + src

        out.setdefault(title.lower(), src)

    return out


def _descriptions(pages: list[dict[str, Any]]) -> dict[str, str]:
    """Карта „заглавие на пиеса“ → кратко описание от нейната страница."""
    out: dict[str, str] = {}

    for page in pages:
        title = _clean_title(page.get("title", {}).get("rendered", ""))
        if not title:
            continue

        text = _clean_html(page.get("content", {}).get("rendered", ""))
        # Първият ред често е само заглавието — махаме го.
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        lines = [ln for ln in lines if ln.lower() != title.lower()]
        body = " ".join(lines)

        if len(body) > 400:
            cut = body[:400]
            dot = cut.rfind(". ")
            body = cut[: dot + 1] if dot > 200 else cut.rsplit(" ", 1)[0] + "…"

        if body:
            out[title.lower()] = body

    return out


def _parse_rows(
    program_html: str, *, modified: datetime, now: datetime
) -> list[dict[str, Any]]:
    """Парсва таблицата с програмата в списък от редове.

    Изнася се отделно, за да може да се тества офлайн с фиктивен HTML.
    """
    rows: list[dict[str, Any]] = []

    for row_html in ROW_RE.findall(program_html):
        cells = CELL_RE.findall(row_html)
        if len(cells) < 5:
            continue  # заглавен ред или нещо друго

        date_text = _cell_text(cells[0])
        match = DATE_CELL.match(date_text)
        if not match:
            continue

        day = int(match.group(1))
        month = int(match.group(2))

        status = _cell_text(cells[4]).lower()
        if status not in LOCAL_STATUSES:
            continue  # „Турне“ е в друг град

        time_text = _cell_text(cells[1])
        time_match = TIME_CELL.match(time_text)
        if time_match:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2))
        else:
            hour, minute = DEFAULT_HOUR, 0

        title = _clean_title(cells[2])
        if not title:
            continue

        stage = _cell_text(cells[3])
        year = _infer_year(month, modified, now)

        try:
            start = datetime(year, month, day, hour, minute)
        except ValueError:
            continue

        rows.append(
            {
                "title": title,
                "start": start,
                "stage": stage,
                "status": status,
            }
        )

    return rows


# ---------------------------------------------------------------------- #
# Публичен API
# ---------------------------------------------------------------------- #
def _get_page(client: httpx.Client, page_id: int, fields: str) -> dict[str, Any]:
    try:
        response = client.get(f"{API}/pages/{page_id}", params={"_fields": fields})
    except httpx.HTTPError as exc:
        raise DramaSourceError(f"Мрежова грешка: {exc}") from exc

    if response.status_code != 200:
        raise DramaSourceError(f"dramadobrich.com върна HTTP {response.status_code}")

    return response.json()


def _get_play_pages(client: httpx.Client) -> list[dict[str, Any]]:
    """Всички страници (за описанията на пиесите)."""
    try:
        response = client.get(
            f"{API}/pages",
            params={
                "per_page": 100,
                "_fields": "id,title,content,link",
            },
        )
    except httpx.HTTPError:
        return []

    if response.status_code != 200:
        return []

    data = response.json()
    return data if isinstance(data, list) else []


def fetch_events(*, limit: int = 50, timeout: float = 30.0) -> list[Event]:
    """Изтегля актуалните (предстоящи) спектакли в Добрич.

    Връща списък `Event`. Хвърля `DramaSourceError` при проблем с мрежата.

    Миналите спектакли се пропускат — приложението показва какво предстои.
    """
    now = datetime.now()

    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=timeout) as client:
        program = _get_page(client, PROGRAM_PAGE_ID, "id,modified,content")
        home = _get_page(client, HOME_PAGE_ID, "id,content")
        pages = _get_play_pages(client)

    program_html = program.get("content", {}).get("rendered", "")
    if not program_html:
        raise DramaSourceError("Страницата „Програма“ е празна.")

    modified_raw = program.get("modified") or ""
    try:
        modified = datetime.fromisoformat(modified_raw)
    except ValueError:
        modified = now

    rows = _parse_rows(program_html, modified=modified, now=now)
    if not rows:
        return []

    posters = _posters(home.get("content", {}).get("rendered", ""))
    descriptions = _descriptions(pages)

    events: list[Event] = []
    seen: set[str] = set()

    for row in sorted(rows, key=lambda r: r["start"]):
        start: datetime = row["start"]
        if start < now:
            continue  # минало — не ни трябва

        title: str = row["title"]
        key = f"{title.lower()}|{start.isoformat()}"
        if key in seen:
            continue
        seen.add(key)

        stage = row["stage"]
        venue = f"{VENUE} – {stage}" if stage else VENUE

        events.append(
            Event(
                id=f"drama-{_stable_id(title, start)}",
                title=title,
                description=descriptions.get(title.lower(), ""),
                category=_map_category(title),
                start=start,
                end=None,
                venue=venue,
                address=ADDRESS,
                price=None,
                organizer=ORGANIZER,
                source_url=f"{BASE_URL}/%d0%bf%d1%80%d0%be%d0%b3%d1%80%d0%b0%d0%bc%d0%b0/",
                image_url=posters.get(title.lower()),
                tags=["drama", "театър", "добрич"],
                posted_at=datetime.now(),
                is_placeholder=False,
            )
        )

        if len(events) >= limit:
            break

    return events
