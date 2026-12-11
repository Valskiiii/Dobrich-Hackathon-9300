"""FastAPI приложение: API + статичен frontend за събития в Добрич."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .index import CATEGORY_ICONS, EventIndex
from .models import CategoryInfo, Event, EventListResponse, StatsResponse
from .placeholder_data import build_placeholder_events

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR.parent / "static"

app = FastAPI(
    title="Добрич Събития",
    description="Индекс на събития от Facebook групи за Добрич (плейсхолдър данни).",
    version="0.1.0",
)

# Глобалният индекс. По-късно тук ще се зареждат реално извлечените събития.
index = EventIndex(build_placeholder_events())


def _refresh_placeholder() -> None:
    """Презарежда плейсхолдър данните (датите се преизчисляват спрямо днес)."""
    index.reindex(build_placeholder_events())


# ---------------------------------------------------------------------- #
# API
# ---------------------------------------------------------------------- #
@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "source": "placeholder"}


@app.get("/api/events", response_model=EventListResponse)
def list_events(
    q: str | None = Query(None, description="Текст за търсене"),
    category: str | None = Query(None, description="Категория"),
    date_from: datetime | None = Query(None, description="Начална дата (ISO)"),
    date_to: datetime | None = Query(None, description="Крайна дата (ISO)"),
    free_only: bool = Query(False, description="Само безплатни събития"),
    include_past: bool = Query(False, description="Включи минали събития"),
    sort: str = Query("date", pattern="^(date|title|category|newest)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> EventListResponse:
    items, total = index.search(
        query=q,
        category=category,
        date_from=date_from,
        date_to=date_to,
        free_only=free_only,
        include_past=include_past,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return EventListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        generated_at=datetime.now(),
    )


@app.get("/api/events/{event_id}", response_model=Event)
def get_event(event_id: str) -> Event:
    event = index.get(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Събитието не е намерено")
    return event


@app.get("/api/categories", response_model=list[CategoryInfo])
def list_categories(include_past: bool = False) -> list[CategoryInfo]:
    return index.categories(include_past=include_past)


@app.get("/api/stats", response_model=StatsResponse)
def get_stats() -> StatsResponse:
    data = index.stats()
    return StatsResponse(source="placeholder", **data)


@app.post("/api/reindex")
def reindex() -> dict:
    """Преизчислява индекса. Засега презарежда плейсхолдър данните."""
    _refresh_placeholder()
    return {
        "status": "reindexed",
        "count": len(index.events),
        "last_indexed": index.last_indexed,
    }


# ---------------------------------------------------------------------- #
# Frontend
# ---------------------------------------------------------------------- #
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend не е намерен")
    return FileResponse(index_file)
