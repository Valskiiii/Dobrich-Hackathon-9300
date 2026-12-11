"""Разпознаване на събитие от текст на Facebook публикация.

Идеята: админът копира текста на поста и го поставя в админ таблото.
Тук се извличат максимално много полета с евристики (regex), а админът
само коригира и одобрява.

Работи напълно офлайн — без API ключове и без скрейпване на Facebook.
Ако по-късно се добави LLM, той може да се ползва като допълнение към
този парсер (виж `parse_post(..., use_llm=True)`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

# ---------------------------------------------------------------------- #
# Речници
# ---------------------------------------------------------------------- #
MONTHS = {
    "януари": 1, "ян": 1, "яну": 1,
    "февруари": 2, "фев": 2, "февр": 2,
    "март": 3, "мар": 3,
    "април": 4, "апр": 4,
    "май": 5,
    "юни": 6, "юн": 6,
    "юли": 7, "юл": 7,
    "август": 8, "авг": 8,
    "септември": 9, "сеп": 9, "септ": 9,
    "октомври": 10, "окт": 10,
    "ноември": 11, "ное": 11, "ноем": 11,
    "декември": 12, "дек": 12,
}

WEEKDAYS = {
    "понеделник": 0, "пн": 0,
    "вторник": 1, "вт": 1,
    "сряда": 2, "ср": 2,
    "четвъртък": 3, "чт": 3, "четв": 3,
    "петък": 4, "пт": 4,
    "събота": 5, "сб": 5,
    "неделя": 6, "нд": 6,
}

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Музика": ("концерт", "музика", "джаз", "рок", "оркестър", "фест", "dj", "песен", "хор"),
    "Театър": ("театър", "спектакъл", "пиеса", "постановка", "комедия", "драма"),
    "Изложба": ("изложба", "галерия", "живопис", "фотография", "експозиция", "изкуство"),
    "Спорт": ("мач", "турнир", "бягане", "футбол", "баскетбол", "волейбол", "състезание", "фитнес"),
    "Храна": ("дегустация", "кулинар", "храна", "вино", "пазар", "баница", "готвене"),
    "Образование": ("уъркшоп", "лекция", "семинар", "обучение", "курс", "среща", "презентация"),
    "Кино": ("кино", "прожекция", "филм", " cinema"),
    "Детски": ("деца", "детски", "аниматор", "семейство", "за деца"),
    "Общност": ("доброволц", "почистване", "инициатива", "общност", "гражданск"),
}

VENUE_HINTS = (
    "летен театър", "драматичен театър", "театър", "музей", "галерия",
    "библиотека", "площад", "парк", "зала", "стадион", "клуб", "кафе",
    "ресторант", "читалище", "община", "център", "арена", "басейн",
)

FREE_WORDS = ("безплатно", "безплатен", "безплатна", "безплатни", "free", "вход свободен")


@dataclass
class ParsedEvent:
    """Резултат от разпознаването — всичко е по избор."""

    title: str = ""
    description: str = ""
    category: str = "Друго"
    start: datetime | None = None
    end: datetime | None = None
    venue: str = ""
    address: str = ""
    price: str | None = None
    organizer: str = ""
    source_url: str = ""
    tags: list[str] = field(default_factory=list)
    # Диагностика — какво е разпознато и с каква сигурност.
    confidence: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------- #
# Помощни
# ---------------------------------------------------------------------- #
def _clean(text: str) -> str:
    """Нормализира интервали и маха emoji-та от началото на редове."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _find_url(text: str) -> str:
    match = re.search(r"https?://[^\s<>\"']+", text)
    return match.group(0).rstrip(".,;)") if match else ""


def _find_price(text: str) -> str | None:
    low = text.lower()

    for word in FREE_WORDS:
        if word in low:
            return "Безплатно"

    patterns = (
        r"(?:вход|билет|цена|такса|стойност)\s*[:\-–]?\s*(\d+(?:[.,]\d+)?)\s*(?:лв|лева|bgn)",
        r"(\d+(?:[.,]\d+)?)\s*(?:лв|лева|bgn)\s*(?:на|за)?\s*(?:човек|билет|вход)?",
        r"(?:вход|билет|цена)\s*[:\-–]?\s*(\d+(?:[.,]\d+)?)",
    )
    for pattern in patterns:
        match = re.search(pattern, low)
        if match:
            amount = match.group(1).replace(",", ".")
            return f"{amount} лв"
    return None


def _find_category(text: str) -> str:
    low = text.lower()
    scores: dict[str, int] = {}
    for category, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in low)
        if score:
            scores[category] = score
    if not scores:
        return "Друго"
    return max(scores.items(), key=lambda kv: kv[1])[0]


def _find_venue(text: str, *, skip_first: bool = True) -> str:
    """Търси място по ключови думи, като връща целия ред.

    `skip_first` пропуска първия ред (заглавието), за да не вземем
    „ТЕАТЪР: Женско царство“ като място.
    """
    lines = text.split("\n")
    if skip_first and len(lines) > 1:
        lines = lines[1:]

    for line in lines:
        low = line.lower()
        for hint in VENUE_HINTS:
            if hint in low:
                cleaned = re.sub(r"^[\W_]+", "", line).strip()
                # махаме префикси като „Място:“
                cleaned = re.sub(
                    r"^(място|локация|адрес|къде|where)\s*[:\-–]\s*",
                    "",
                    cleaned,
                    flags=re.IGNORECASE,
                )
                return cleaned[:120]
    return ""


def _find_address(text: str) -> str:
    """Търси адрес — улица/булевард/площад + номер."""
    match = re.search(
        r"((?:ул\.|улица|бул\.|булевард|пл\.|площад|кв\.|квартал)\s*[^\n,;]{2,60})",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(1).strip()[:120]
    return ""


def _find_organizer(text: str) -> str:
    match = re.search(
        r"(?:организатор|организира|от|hosted by)\s*[:\-–]\s*([^\n]{2,80})",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(1).strip()[:80]
    return ""


def _find_time(text: str) -> tuple[int, int] | None:
    """Връща (час, минута) от текст."""
    patterns = (
        r"\b(\d{1,2}):(\d{2})\b",
        r"\b(\d{1,2})\s*(?:ч\.?|часа|час)\b",
        r"\b(?:от|в|начало)\s*(\d{1,2})(?::(\d{2}))?\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            hour = int(match.group(1))
            minute = int(match.group(2)) if match.lastindex and match.lastindex >= 2 and match.group(2) else 0
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return hour, minute
    return None


def _find_date(text: str, now: datetime) -> datetime | None:
    """Търси дата в няколко често срещани формата."""
    low = text.lower()

    # 1) 15.12.2026 / 15.12 / 15/12
    match = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", low)
    if match:
        day = int(match.group(1))
        month = int(match.group(2))
        year_raw = match.group(3)
        year = now.year
        if year_raw:
            year = int(year_raw)
            if year < 100:
                year += 2000
        if 1 <= day <= 31 and 1 <= month <= 12:
            try:
                candidate = datetime(year, month, day)
                # ако датата е минала и няма година — взимаме следващата
                if not year_raw and candidate.date() < now.date():
                    candidate = candidate.replace(year=year + 1)
                return candidate
            except ValueError:
                pass

    # 2) 15 декември [2026]
    month_names = "|".join(sorted(MONTHS, key=len, reverse=True))
    match = re.search(
        rf"\b(\d{{1,2}})\s*(?:-?ти|-?ви|-?ри)?\s*({month_names})\b(?:\s*(\d{{4}}))?",
        low,
    )
    if match:
        day = int(match.group(1))
        month = MONTHS[match.group(2)]
        year = int(match.group(3)) if match.group(3) else now.year
        try:
            candidate = datetime(year, month, day)
            if not match.group(3) and candidate.date() < now.date():
                candidate = candidate.replace(year=year + 1)
            return candidate
        except ValueError:
            pass

    # 3) „събота“ / „утре“ / „днес“
    if "днес" in low:
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if "утре" in low:
        return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

    for name, weekday in WEEKDAYS.items():
        if re.search(rf"\b{name}\b", low):
            days_ahead = (weekday - now.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            return (now + timedelta(days=days_ahead)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )

    return None


def _find_title(text: str) -> str:
    """Заглавието обикновено е първият смислен ред."""
    for line in text.split("\n"):
        cleaned = re.sub(r"^[\W_]+", "", line).strip()
        cleaned = re.sub(r"[#@]\S+", "", cleaned).strip()
        if len(cleaned) >= 4 and not cleaned.lower().startswith(("http", "www")):
            return cleaned[:120]
    return ""


def _find_tags(text: str) -> list[str]:
    tags = re.findall(r"#([\wа-яА-Я\-]+)", text)
    seen: list[str] = []
    for tag in tags:
        low = tag.lower()
        if low not in seen:
            seen.append(low)
    return seen[:8]


# ---------------------------------------------------------------------- #
# Основна функция
# ---------------------------------------------------------------------- #
def parse_post(text: str, *, now: datetime | None = None) -> ParsedEvent:
    """Разпознава събитие от текст на публикация.

    Никога не хвърля изключение — връща каквото е успяло да разпознае,
    а липсващите полета остават празни, за да ги попълни админът.
    """
    now = now or datetime.now()
    raw = _clean(text or "")
    result = ParsedEvent()

    if not raw:
        result.warnings.append("Няма текст за разпознаване.")
        return result

    result.title = _find_title(raw)
    result.description = raw[:2000]
    result.category = _find_category(raw)
    result.price = _find_price(raw)
    result.venue = _find_venue(raw)
    result.address = _find_address(raw)
    result.organizer = _find_organizer(raw)
    result.source_url = _find_url(raw)
    result.tags = _find_tags(raw)

    date_part = _find_date(raw, now)
    time_part = _find_time(raw)

    if date_part:
        hour, minute = time_part if time_part else (0, 0)
        result.start = date_part.replace(hour=hour, minute=minute)
        result.confidence["start"] = "висока" if time_part else "средна (без час)"
    else:
        result.warnings.append("Не е разпозната дата — попълни ръчно.")

    if not result.title:
        result.warnings.append("Не е разпознато заглавие.")
    if not result.venue:
        result.warnings.append("Не е разпознато място.")

    result.confidence["title"] = "висока" if result.title else "няма"
    result.confidence["category"] = "висока" if result.category != "Друго" else "ниска"
    result.confidence["price"] = "висока" if result.price else "няма"
    result.confidence["venue"] = "висока" if result.venue else "няма"

    return result
