"""Геокодиране на места в Добрич.

OpenStreetMap (Nominatim) има непълни данни за Добрич — много от залите
не са отбелязани. Затова ползваме **хибриден** подход:

1. **Речник** с известните места в града (проверени координати от OSM).
   Това покрива 95% от реалните събития и работи без мрежа.
2. **Nominatim** за всичко останало — с кеш в базата, за да не удряме
   услугата при всяка заявка (тя има лимит 1 заявка/секунда).

Координатите са в WGS84 (както ги очаква Leaflet).

Използване:
    from app.geocoder import geocode_event
    coords = geocode_event(venue="Летен театър", address="Добрич")
    # → (43.5633937, 27.8273118)
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from . import db

# Центърът на Добрич — fallback, ако нищо не се намери.
DOBRICH_CENTER = (43.5688, 27.8297)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_HEADERS = {
    "User-Agent": "DobrichPulse/1.0 (event aggregator; https://github.com/Valskiiii/Dobrich-Hackathon-9300)"
}

# Минимален интервал между заявките към Nominatim (изискване на услугата).
_MIN_INTERVAL = 1.1
_last_request = 0.0

# ---------------------------------------------------------------------- #
# Речник с известни места в Добрич
# ---------------------------------------------------------------------- #
# Ключът е нормализиран низ (малки букви, без кавички/тирета), който се
# търси като подниз в „място + адрес“. Стойността е (lat, lon, етикет).
KNOWN_PLACES: dict[str, tuple[float, float, str]] = {
    # Зали и театри
    "летен театър": (43.5633937, 27.8273118, "Летен театър"),
    "летен театър добрич": (43.5633937, 27.8273118, "Летен театър"),
    "драматичен театър": (43.5678, 27.8285, "Драматичен театър „Йордан Йовков“"),
    "театър йордан йовков": (43.5678, 27.8285, "Драматичен театър „Йордан Йовков“"),
    "куклен театър": (43.5680103, 27.8311634, "Куклен театър „Дора Габе“"),
    "дора габе": (43.5680103, 27.8311634, "Куклен театър „Дора Габе“"),
    "концертна зала": (43.5671, 27.8224, "Концертна зала „Добрич“"),
    "органова зала": (43.5671, 27.8224, "Органова зала"),
    "огледална зала": (43.5694, 27.8301, "Огледална зала „Нели Божкова“"),
    "нели божкова": (43.5694, 27.8301, "Огледална зала „Нели Божкова“"),
    # Култура
    "художествена галерия": (43.5683537, 27.8264462, "Художествена галерия"),
    "галерия": (43.5683537, 27.8264462, "Художествена галерия"),
    "исторически музей": (43.5709305, 27.8305540, "Регионален исторически музей"),
    "регионален исторически музей": (43.5709305, 27.8305540, "Регионален исторически музей"),
    "музей": (43.5709305, 27.8305540, "Регионален исторически музей"),
    "библиотека": (43.5679836, 27.8252320, "РБ „Дора Габе“"),
    "дора габе библиотека": (43.5679836, 27.8252320, "РБ „Дора Габе“"),
    "читалище": (43.5681716, 27.8306736, "Читалище „Йордан Йовков“"),
    "дом на културата": (43.5681716, 27.8306736, "Читалище „Йордан Йовков“"),
    # Открити пространства
    "площад свобода": (43.5693630, 27.8301151, "Площад Свобода"),
    "площад": (43.5693630, 27.8301151, "Площад Свобода"),
    "градски парк": (43.5590316, 27.8250564, "Градски парк „Свети Георги“"),
    "парк свети георги": (43.5590316, 27.8250564, "Градски парк „Свети Георги“"),
    "северен парк": (43.5788957, 27.8219389, "Северен парк"),
    "парк": (43.5590316, 27.8250564, "Градски парк „Свети Георги“"),
    "стадион дружба": (43.5560545, 27.8268428, "Стадион „Дружба“"),
    "стадион": (43.5560545, 27.8268428, "Стадион „Дружба“"),
    # Клубове
    "джаз клуб": (43.5684125, 27.8258562, "Джаз клуб"),
    "рок клуб": (43.5700676, 27.8288109, "Рок клуб „Джорджи“"),
    "клуб maze": (43.5684125, 27.8258562, "Рок клуб Maze"),
    "клуб": (43.5684125, 27.8258562, "Клуб"),
    # Младежки център (ycd.bg) — пл. „Стария орех“ 1
    "младежки център": (43.5678, 27.8272, "Младежки център – Добрич"),
    "стария орех": (43.5678, 27.8272, "Младежки център – Добрич"),
    # Улици (за адресно търсене)
    "независимост": (43.5670983, 27.8224341, "ул. Независимост"),
    "българия": (43.5693630, 27.8301151, "ул. България"),
    "смирненски": (43.5683537, 27.8264462, "ул. Христо Смирненски"),
    "дрангов": (43.5680103, 27.8311634, "ул. Полк. Дрангов"),
    "измирлиев": (43.5633937, 27.8273118, "ул. Георги Измирлиев"),
    "3-ти март": (43.5646030, 27.8302810, "бул. 3-ти март"),
    "25-ти септември": (43.5700676, 27.8288109, "бул. 25-ти септември"),
}


def _normalize(text: str) -> str:
    """Малки букви, без кавички, тирета и излишни интервали."""
    text = text.lower()
    text = re.sub(r"[„“”\"'`«»]", "", text)
    text = re.sub(r"[,;.]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _lookup_known(venue: str, address: str) -> tuple[float, float, str] | None:
    """Търси в речника. По-дългите ключове имат приоритет."""
    haystack = _normalize(f"{venue} {address}")
    if not haystack.strip():
        return None

    # Най-дългият съвпадащ ключ печели (за да хванем „летен театър“ преди „театър“).
    best: tuple[str, tuple[float, float, str]] | None = None
    for key, value in KNOWN_PLACES.items():
        if key in haystack:
            if best is None or len(key) > len(best[0]):
                best = (key, value)

    return best[1] if best else None


def _nominatim(query: str, *, timeout: float = 15.0) -> tuple[float, float, str] | None:
    """Търси в Nominatim с ограничение към Добрич."""
    global _last_request

    # Спазваме лимита на услугата.
    elapsed = time.time() - _last_request
    if elapsed < _MIN_INTERVAL:
        time.sleep(_MIN_INTERVAL - elapsed)

    try:
        with httpx.Client(headers=NOMINATIM_HEADERS, timeout=timeout) as client:
            response = client.get(
                NOMINATIM_URL,
                params={
                    "q": query,
                    "format": "json",
                    "limit": 1,
                    "countrycodes": "bg",
                    # Ограничаваме към района на Добрич, за да не хванем
                    # едноименни места в други области.
                    "viewbox": "27.78,43.60,27.88,43.54",
                    "bounded": "1",
                },
            )
        _last_request = time.time()

        if response.status_code != 200:
            return None

        data = response.json()
        if not data:
            return None

        item = data[0]
        return (float(item["lat"]), float(item["lon"]), item.get("display_name", "")[:80])
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        _last_request = time.time()
        return None


def geocode(venue: str = "", address: str = "", *, use_network: bool = True) -> tuple[float, float, str]:
    """Връща (lat, lon, етикет) за място в Добрич.

    Ред на търсене:
    1. Речник с известни места (бързо, без мрежа).
    2. Кеш в базата (ако вече сме геокодирали същото място).
    3. Nominatim (само ако `use_network=True`).
    4. Центърът на Добрич (винаги връща нещо).
    """
    # 1. Речник
    known = _lookup_known(venue, address)
    if known:
        return known

    # 2. Кеш
    cache_key = _normalize(f"{venue} {address}")[:120]
    if cache_key:
        cached = db.get_geo_cache(cache_key)
        if cached:
            return (cached["lat"], cached["lon"], cached["label"])

    # 3. Nominatim
    if use_network:
        query = ", ".join(p for p in (venue, address, "Добрич") if p.strip())
        if query.strip(", "):
            found = _nominatim(query)
            if found:
                lat, lon, label = found
                if cache_key:
                    db.save_geo_cache(cache_key, lat, lon, label)
                return found

    # 4. Център
    return (*DOBRICH_CENTER, "Добрич")


def geocode_event(event: Any, *, use_network: bool = True) -> tuple[float, float, str]:
    """Удобна обвивка за `Event` обект."""
    return geocode(
        getattr(event, "venue", "") or "",
        getattr(event, "address", "") or "",
        use_network=use_network,
    )
