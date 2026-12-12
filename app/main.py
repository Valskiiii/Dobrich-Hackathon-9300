"""FastAPI приложение: API + статичен frontend за събития в Добрич."""

from __future__ import annotations

import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import auth, db
from .dobrich_source import DobrichSourceError, fetch_events
from .drama_source import DramaSourceError, fetch_events as fetch_drama_events
from .eventim_source import EventimSourceError, fetch_events as fetch_eventim_events
from .facebook_api import FacebookError, publish_post, verify_token
from .geocoder import DOBRICH_CENTER, geocode_event
from .index import EventIndex
from .kino_source import KinoSourceError, fetch_events as fetch_kino_events
from .llm import (
    DEFAULT_BASE_URL as LLM_DEFAULT_BASE_URL,
    DEFAULT_MODEL as LLM_DEFAULT_MODEL,
    LlmError,
    LlmNotConfigured,
    extract_event as llm_extract_event,
    verify as llm_verify,
)
from .ycd_source import YcdSourceError, fetch_events as fetch_ycd_events
from .models import (
    AttendanceOut,
    AuthResponse,
    CategoryInfo,
    Event,
    EventInput,
    EventListResponse,
    FacebookPublishResult,
    FacebookSettingsIn,
    FacebookSettingsOut,
    FacebookTestResult,
    LlmSettingsIn,
    LlmSettingsOut,
    LlmTestResult,
    LoginRequest,
    ParsedBatchItem,
    ParsedEventOut,
    ParseBatchRequest,
    ParseBatchResponse,
    ParsePostRequest,
    PublishBatchRequest,
    PublishBatchResponse,
    RegisterRequest,
    ScanResult,
    ScrapeRequest,
    ScrapeResult,
    StatsResponse,
    TicketInput,
    TicketOut,
    TicketReviewRequest,
    TicketStats,
    UserOut,
)
from .post_parser import parse_post

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR.parent / "static"

app = FastAPI(
    title="Dobrich Pulse",
    description="Индекс на събития от Facebook групи за Добрич.",
    version="0.2.0",
)

# Глобалният индекс — пълни се от базата при старт.
index = EventIndex()


def _load_index() -> None:
    """Зарежда събитията от базата в индекса в паметта."""
    index.reindex(db.list_events())


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    db.purge_expired_sessions()
    if db.count_events() == 0 and os.environ.get("AUTO_SCRAPE", "1") != "0":
        # Празна база — изтегляме реалните събития от външните източници.
        # Всяка грешка тук е некритична: приложението стартира и без данни,
        # а админът може да ги изтегли после от /admin → Импорт.
        # AUTO_SCRAPE=0 изключва това (ползва се в CI тестовете).
        try:
            for event in fetch_events(limit=100):
                db.save_event(event)
        except Exception as exc:  # noqa: BLE001 — стартирането не бива да пада
            print(f"[startup] visit.dobrich.bg се провали: {exc}")

        try:
            for event in fetch_eventim_events(limit=100):
                db.save_event(event)
        except Exception as exc:  # noqa: BLE001
            print(f"[startup] eventim.bg се провали: {exc}")

        try:
            for event in fetch_ycd_events(limit=100):
                db.save_event(event)
        except Exception as exc:  # noqa: BLE001
            print(f"[startup] ycd.bg се провали: {exc}")

        try:
            for event in fetch_drama_events(limit=100):
                db.save_event(event)
        except Exception as exc:  # noqa: BLE001
            print(f"[startup] dramadobrich.com се провали: {exc}")

        try:
            for event in fetch_kino_events(days=7):
                db.save_event(event)
        except Exception as exc:  # noqa: BLE001
            print(f"[startup] kinoarena.com се провали: {exc}")
    _bootstrap_admin()
    _ensure_default_admin()
    _load_index()


def _ensure_default_admin() -> None:
    """Гарантира, че винаги има работещ вход `admin` / `admin@123`.

    Паролата се **налага** при всяко стартиране, защото иначе акаунтът може
    да остане с друга (забравена) парола и админ таблото става недостъпно.
    Същото важи и за `admin@dobrich.bg`, ако съществува — така и двата
    входа работят с една и съща парола.

    Ако на хостинг е зададен `ADMIN_PASSWORD`, него не го пипаме — тогава
    `_bootstrap_admin()` отговаря за акаунта.
    """
    if os.getenv("ADMIN_PASSWORD"):
        return

    default_hash = auth.hash_password("admin@123")

    for identifier in ("admin", "admin@dobrich.bg"):
        existing = db.get_user_by_email(identifier)
        if existing:
            db.set_password(existing["id"], default_hash)
            if not existing["is_admin"]:
                db.set_admin(existing["id"], True)
            continue

        # Създаваме само краткия `admin` — имейлът се създава при нужда.
        if identifier != "admin":
            continue

        try:
            db.create_user(identifier, password_hash=default_hash, is_admin=True)
        except Exception:  # noqa: BLE001 — не бива да спира старта
            pass


def _bootstrap_admin() -> None:
    """Създава админ от `ADMIN_EMAIL`/`ADMIN_PASSWORD`, ако е зададено.

    Удобно за хостинг, където няма лесен достъп до CLI. Ако акаунтът вече
    съществува, само му се дават админ права.
    """
    import os

    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not email or not password:
        return

    existing = db.get_user_by_email(email)
    if existing:
        if not existing["is_admin"]:
            db.set_admin(existing["id"], True)
        return

    try:
        db.create_user(
            email, password_hash=auth.hash_password(password), is_admin=True
        )
    except Exception:  # noqa: BLE001 — не бива да спира старта
        pass


def _user_out(user: dict) -> UserOut:
    created = user.get("created_at")
    return UserOut(
        id=user["id"],
        email=user["email"],
        provider=user.get("provider", "password"),
        is_admin=bool(user.get("is_admin")),
        created_at=datetime.fromisoformat(created) if created else None,
    )


# ---------------------------------------------------------------------- #
# Публично API
# ---------------------------------------------------------------------- #
@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "source": "db"}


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
    return StatsResponse(source="db", **data)


@app.get("/api/map/events")
def map_events(
    include_past: bool = False,
    category: str | None = None,
    limit: int = Query(default=300, ge=1, le=1000),
) -> dict:
    """Събития с координати — за таба с картата.

    Всяко събитие получава `lat`/`lon` от геокодера (речник с известни
    места в Добрич + Nominatim за останалите). Ако мястото не може да се
    намери, събитието се слага в центъра на града с флаг `approx: true`,
    за да не изчезне от картата.
    """
    now = datetime.now()
    items: list[dict] = []

    for event in index.events:
        if not include_past and (event.end or event.start) < now:
            continue
        if category and event.category != category:
            continue

        lat, lon, label = geocode_event(event)
        approx = label == "Добрич" and not (event.venue or event.address)

        items.append(
            {
                "id": event.id,
                "title": event.title,
                "category": event.category,
                "start": event.start.isoformat(),
                "end": event.end.isoformat() if event.end else None,
                "venue": event.venue,
                "address": event.address,
                "price": event.price,
                "organizer": event.organizer,
                "image_url": event.image_url,
                "source_url": event.source_url,
                "tags": event.tags,
                "lat": lat,
                "lon": lon,
                "place_label": label,
                "approx": approx,
            }
        )

        if len(items) >= limit:
            break

    return {
        "items": items,
        "total": len(items),
        "center": {"lat": DOBRICH_CENTER[0], "lon": DOBRICH_CENTER[1]},
        "generated_at": now.isoformat(),
    }


# ---------------------------------------------------------------------- #
# Автентикация
# ---------------------------------------------------------------------- #
@app.get("/api/auth/me", response_model=AuthResponse)
def auth_me(request: Request) -> AuthResponse:
    user = auth.current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Няма активна сесия")
    return AuthResponse(user=_user_out(user))


@app.post("/api/auth/register", response_model=AuthResponse)
def auth_register(payload: RegisterRequest, response: Response) -> AuthResponse:
    email = auth.validate_email(payload.email)
    password = auth.validate_password(payload.password)

    if db.get_user_by_email(email):
        raise HTTPException(status_code=409, detail="Вече има акаунт с този имейл")

    user = db.create_user(email, password_hash=auth.hash_password(password))
    token = auth.start_session(user["id"])
    auth.set_session_cookie(response, token)
    return AuthResponse(user=_user_out(user))


@app.post("/api/auth/login", response_model=AuthResponse)
def auth_login(payload: LoginRequest, response: Response) -> AuthResponse:
    identifier = auth.validate_login_identifier(payload.email)
    user = db.get_user_by_email(identifier)
    if not user:
        raise HTTPException(status_code=401, detail="Грешно потребителско име или парола")

    stored = db.get_password_hash(user["id"])
    if not stored:
        raise HTTPException(
            status_code=400,
            detail="Този акаунт няма парола. Регистрирай се отново.",
        )
    if not auth.verify_password(payload.password, stored):
        raise HTTPException(status_code=401, detail="Грешно потребителско име или парола")

    token = auth.start_session(user["id"])
    auth.set_session_cookie(response, token)
    return AuthResponse(user=_user_out(user))


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(auth.SESSION_COOKIE)
    if token:
        db.delete_session(token)
    auth.clear_session_cookie(response)
    return {"status": "logged_out"}


# ---------------------------------------------------------------------- #
# „Ще дойда“ (присъствие)
# ---------------------------------------------------------------------- #
def _attendance_out(event_id: str, user: dict | None) -> AttendanceOut:
    """Състояние на бутона за едно събитие."""
    count = db.count_attendance(event_id)
    going = bool(user) and db.has_attendance(event_id, user["id"])

    # Показваме първите 3 имейла (само локалната част преди @).
    recent = [
        row["email"].split("@")[0]
        for row in db.list_attendance_users(event_id, limit=3)
    ]

    return AttendanceOut(
        event_id=event_id,
        count=count,
        going=going,
        requires_login=user is None,
        recent=recent,
    )


@app.get("/api/events/{event_id}/attendance", response_model=AttendanceOut)
def get_attendance(event_id: str, request: Request) -> AttendanceOut:
    """Колко акаунта са натиснали „Ще дойда“ и дали текущият го е натиснал.

    Не изисква вход — броят е публичен. `going` е False за анонимни,
    а `requires_login` подсказва на фронтенда да покани за вход.
    """
    if not db.get_event(event_id):
        raise HTTPException(status_code=404, detail="Събитието не е намерено")
    return _attendance_out(event_id, auth.current_user(request))


@app.post("/api/events/{event_id}/attendance", response_model=AttendanceOut)
def toggle_attendance(
    event_id: str, request: Request, user: dict = Depends(auth.require_user)
) -> AttendanceOut:
    """Превключва „Ще дойда“ за текущия потребител.

    Изисква вход — без сесия връща 401, за да покаже фронтендът
    прозореца за регистрация/вход.
    """
    if not db.get_event(event_id):
        raise HTTPException(status_code=404, detail="Събитието не е намерено")

    if db.has_attendance(event_id, user["id"]):
        db.remove_attendance(event_id, user["id"])
    else:
        db.add_attendance(event_id, user["id"])

    return _attendance_out(event_id, user)


@app.get("/api/attendance/mine")
def my_attendance(user: dict = Depends(auth.require_user)) -> dict:
    """ID-тата на събитията, за които текущият потребител е натиснал „Ще дойда“."""
    return {"event_ids": db.user_attendance(user["id"])}


@app.get("/api/attendance/counts")
def attendance_counts(ids: str = Query(default="", max_length=4000)) -> dict:
    """Брой „Ще дойда“ за няколко събития наведнъж (за списъка с карти).

    `ids` е списък, разделен със запетая.
    """
    event_ids = [i.strip() for i in ids.split(",") if i.strip()][:200]
    if not event_ids:
        return {"counts": {}}
    return {"counts": db.attendance_counts(event_ids)}


# ---------------------------------------------------------------------- #
# Тикети (заявки за събития)
# ---------------------------------------------------------------------- #
def _ticket_out(ticket: dict) -> TicketOut:
    user = db.get_user_by_id(ticket["user_id"])
    return TicketOut(
        **{k: v for k, v in ticket.items() if k != "user_id"},
        user_id=ticket["user_id"],
        user_email=user["email"] if user else None,
    )


@app.post("/api/tickets", response_model=TicketOut, status_code=201)
def create_ticket(payload: TicketInput, user: dict = Depends(auth.require_user)) -> TicketOut:
    """Потребител подава заявка за добавяне на събитие."""
    ticket = db.create_ticket(user["id"], payload.model_dump())
    return _ticket_out(ticket)


# ---------------------------------------------------------------------- #
# Качване на снимки
# ---------------------------------------------------------------------- #
UPLOAD_DIR = BASE_DIR.parent / "data" / "uploads"
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


@app.post("/api/uploads/image")
async def upload_image(
    file: UploadFile = File(...), user: dict = Depends(auth.require_user)
) -> dict:
    """Качва една снимка и връща URL, който може да се ползва в заявка.

    Ограничения: до 5 MB, само JPEG/PNG/WebP/GIF. Файловете се пазят в
    `data/uploads/` с случайно име, за да не се застъпват.
    """
    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Позволени формати: JPEG, PNG, WebP, GIF.",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Файлът е празен.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Файлът е твърде голям (макс. {MAX_IMAGE_BYTES // (1024 * 1024)} MB).",
        )

    # Проверяваме реалния тип по magic bytes, не само по разширение.
    if not _looks_like_image(data):
        raise HTTPException(status_code=415, detail="Файлът не е валидно изображение.")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ext = ALLOWED_IMAGE_TYPES[content_type]
    name = f"{secrets.token_hex(12)}{ext}"
    (UPLOAD_DIR / name).write_bytes(data)

    return {"url": f"/uploads/{name}", "size": len(data), "name": name}


def _looks_like_image(data: bytes) -> bool:
    """Проверява magic bytes за JPEG, PNG, GIF и WebP."""
    if data.startswith(b"\xff\xd8\xff"):  # JPEG
        return True
    if data.startswith(b"\x89PNG\r\n\x1a\n"):  # PNG
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):  # GIF
        return True
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":  # WebP
        return True
    return False


# ---------------------------------------------------------------------- #
# Разчитане на снимка на брошура чрез vision LLM
# ---------------------------------------------------------------------- #
LLM_KEY_BASE_URL = "llm_base_url"
LLM_KEY_MODEL = "llm_model"
LLM_KEY_API_KEY = "llm_api_key"
LLM_KEY_ENABLED = "llm_enabled"
LLM_KEY_LAST_ERROR = "llm_last_error"


def _llm_settings_out() -> LlmSettingsOut:
    key = db.get_setting(LLM_KEY_API_KEY)
    return LlmSettingsOut(
        base_url=db.get_setting(LLM_KEY_BASE_URL, LLM_DEFAULT_BASE_URL),
        model=db.get_setting(LLM_KEY_MODEL, LLM_DEFAULT_MODEL),
        has_key=bool(key),
        key_hint=(key[:6] + "…" + key[-4:]) if len(key) > 12 else "",
        enabled=db.get_setting(LLM_KEY_ENABLED) == "1",
        last_error=db.get_setting(LLM_KEY_LAST_ERROR) or None,
    )


def _llm_ready() -> bool:
    """Разчитането работи само с включен флаг и зададен ключ."""
    return db.get_setting(LLM_KEY_ENABLED) == "1" and bool(db.get_setting(LLM_KEY_API_KEY))


@app.get("/api/llm/status")
def llm_status() -> dict:
    """Публичен статус — дали бутонът „Снимай брошура“ има смисъл.

    Не връща ключа, само дали е конфигуриран.
    """
    return {"enabled": _llm_ready()}


@app.post("/api/scan", response_model=ScanResult)
async def scan_brochure(
    file: UploadFile = File(...), user: dict = Depends(auth.require_user)
) -> ScanResult:
    """Разчита снимка на брошура и връща попълнени данни за събитие.

    Снимката се качва в `data/uploads/` (за да може да се ползва после
    като снимка на заявката) и се праща към vision модела. Ако моделът
    не е конфигуриран или гръмне, връщаме `ok=false` с обяснение, но
    `image_url` пак е наличен — потребителят може да попълни ръчно.
    """
    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=415, detail="Позволени формати: JPEG, PNG, WebP, GIF."
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Файлът е празен.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Файлът е твърде голям (макс. {MAX_IMAGE_BYTES // (1024 * 1024)} MB).",
        )
    if not _looks_like_image(data):
        raise HTTPException(status_code=415, detail="Файлът не е валидно изображение.")

    # 1. Качваме снимката — тя остава, дори разчитането да се провали.
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ext = ALLOWED_IMAGE_TYPES[content_type]
    name = f"{secrets.token_hex(12)}{ext}"
    (UPLOAD_DIR / name).write_bytes(data)
    image_url = f"/uploads/{name}"

    # 2. Разчитаме с модела.
    if not _llm_ready():
        return ScanResult(
            ok=False,
            image_url=image_url,
            error=(
                "Разчитането на снимки не е включено. "
                "Администратор може да го включи от /admin → Настройки."
            ),
        )

    try:
        parsed = llm_extract_event(
            data,
            content_type,
            base_url=db.get_setting(LLM_KEY_BASE_URL, LLM_DEFAULT_BASE_URL),
            api_key=db.get_setting(LLM_KEY_API_KEY),
            model=db.get_setting(LLM_KEY_MODEL, LLM_DEFAULT_MODEL),
        )
    except LlmNotConfigured as exc:
        return ScanResult(ok=False, image_url=image_url, error=str(exc))
    except LlmError as exc:
        db.set_setting(LLM_KEY_LAST_ERROR, str(exc))
        return ScanResult(ok=False, image_url=image_url, error=str(exc))

    db.delete_setting(LLM_KEY_LAST_ERROR)

    return ScanResult(
        ok=True,
        image_url=image_url,
        parsed=ParsedEventOut(
            title=parsed["title"],
            description=parsed["description"],
            category=parsed["category"],
            start=parsed["start"],
            end=parsed["end"],
            venue=parsed["venue"],
            address=parsed["address"],
            price=parsed["price"],
            organizer=parsed["organizer"],
            source_url=parsed["source_url"],
            tags=parsed["tags"],
            confidence=parsed["confidence"],
            warnings=parsed["warnings"],
        ),
    )


# --- Админ: LLM настройки ---------------------------------------------- #
@app.get("/api/admin/llm/settings", response_model=LlmSettingsOut)
def admin_llm_get_settings(_: dict = Depends(auth.require_admin)) -> LlmSettingsOut:
    """Текущи LLM настройки (ключът не се връща)."""
    return _llm_settings_out()


@app.put("/api/admin/llm/settings", response_model=LlmSettingsOut)
def admin_llm_save_settings(
    payload: LlmSettingsIn, _: dict = Depends(auth.require_admin)
) -> LlmSettingsOut:
    """Записва base URL, модел, ключ и флага за включване."""
    db.set_setting(LLM_KEY_BASE_URL, payload.base_url.strip() or LLM_DEFAULT_BASE_URL)
    db.set_setting(LLM_KEY_MODEL, payload.model.strip() or LLM_DEFAULT_MODEL)
    db.set_setting(LLM_KEY_ENABLED, "1" if payload.enabled else "0")

    # Празен ключ означава „не променяй“.
    if payload.api_key.strip():
        db.set_setting(LLM_KEY_API_KEY, payload.api_key.strip())

    return _llm_settings_out()


@app.delete("/api/admin/llm/settings")
def admin_llm_clear_settings(_: dict = Depends(auth.require_admin)) -> dict:
    """Изтрива ключа и изключва разчитането."""
    for key in (
        LLM_KEY_BASE_URL,
        LLM_KEY_MODEL,
        LLM_KEY_API_KEY,
        LLM_KEY_ENABLED,
        LLM_KEY_LAST_ERROR,
    ):
        db.delete_setting(key)
    return {"status": "cleared"}


@app.post("/api/admin/llm/test", response_model=LlmTestResult)
def admin_llm_test(_: dict = Depends(auth.require_admin)) -> LlmTestResult:
    """Проверява дали ключът и моделът работят."""
    result = llm_verify(
        db.get_setting(LLM_KEY_BASE_URL, LLM_DEFAULT_BASE_URL),
        db.get_setting(LLM_KEY_API_KEY),
        db.get_setting(LLM_KEY_MODEL, LLM_DEFAULT_MODEL),
    )
    return LlmTestResult(
        ok=bool(result.get("ok")),
        error=result.get("error"),
        models=result.get("models", []),
    )


@app.get("/api/tickets/mine", response_model=list[TicketOut])
def my_tickets(user: dict = Depends(auth.require_user)) -> list[TicketOut]:
    """Собствените заявки на влезлия потребител."""
    return [_ticket_out(t) for t in db.list_tickets(user_id=user["id"])]


@app.get("/api/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: str, user: dict = Depends(auth.require_user)) -> TicketOut:
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Заявката не е намерена")
    if ticket["user_id"] != user["id"] and not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Няма достъп до тази заявка")
    return _ticket_out(ticket)


# --- Админ: преглед и одобрение ---------------------------------------- #
@app.get("/api/admin/tickets", response_model=list[TicketOut])
def admin_list_tickets(
    status: str | None = Query(None, pattern="^(pending|approved|rejected)$"),
    _: dict = Depends(auth.require_admin),
) -> list[TicketOut]:
    return [_ticket_out(t) for t in db.list_tickets(status=status)]


@app.get("/api/admin/tickets/stats", response_model=TicketStats)
def admin_ticket_stats(_: dict = Depends(auth.require_admin)) -> TicketStats:
    return TicketStats(
        pending=db.count_tickets("pending"),
        approved=db.count_tickets("approved"),
        rejected=db.count_tickets("rejected"),
        total=db.count_tickets(),
    )


@app.put("/api/admin/tickets/{ticket_id}", response_model=TicketOut)
def admin_update_ticket(
    ticket_id: str, payload: TicketInput, _: dict = Depends(auth.require_admin)
) -> TicketOut:
    """Админ редактира заявката, преди да я одобри."""
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Заявката не е намерена")
    if ticket["status"] != "pending":
        raise HTTPException(
            status_code=400, detail="Могат да се редактират само чакащи заявки"
        )
    updated = db.update_ticket(ticket_id, payload.model_dump())
    return _ticket_out(updated)  # type: ignore[arg-type]


@app.post("/api/admin/tickets/{ticket_id}/approve", response_model=TicketOut)
def admin_approve_ticket(
    ticket_id: str,
    request: Request,
    payload: TicketReviewRequest | None = None,
    user: dict = Depends(auth.require_admin),
) -> TicketOut:
    """Одобрява заявката и създава публично събитие от нея.

    Ако автоматичното публикуване във Facebook е включено, събитието се
    публикува на страницата веднага след одобрението.
    """
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Заявката не е намерена")
    if ticket["status"] == "approved":
        raise HTTPException(status_code=400, detail="Заявката вече е одобрена")

    event = Event(
        id=f"evt-{secrets.token_hex(6)}",
        title=ticket["title"],
        description=ticket["description"],
        category=ticket["category"],
        start=ticket["start"],
        end=ticket["end"],
        venue=ticket["venue"],
        address=ticket["address"],
        price=ticket["price"],
        organizer=ticket["organizer"],
        source_url=ticket["source_url"],
        image_url=ticket["image_url"],
        tags=ticket["tags"],
        posted_at=datetime.now(),
        is_placeholder=False,
    )
    db.save_event(event, created_by=ticket["user_id"])
    _load_index()

    # Автоматично публикуване — не блокира одобрението при грешка.
    if _fb_auto_enabled():
        try:
            _fb_publish_event(event, _public_base(request))
        except Exception:  # noqa: BLE001 — публикацията не бива да чупи одобрението
            pass

    updated = db.review_ticket(
        ticket_id,
        status="approved",
        reviewed_by=user["id"],
        note=payload.note if payload else None,
        event_id=event.id,
    )
    return _ticket_out(updated)  # type: ignore[arg-type]


@app.post("/api/admin/tickets/{ticket_id}/reject", response_model=TicketOut)
def admin_reject_ticket(
    ticket_id: str,
    payload: TicketReviewRequest | None = None,
    user: dict = Depends(auth.require_admin),
) -> TicketOut:
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Заявката не е намерена")
    if ticket["status"] == "approved":
        raise HTTPException(status_code=400, detail="Одобрена заявка не може да се откаже")

    updated = db.review_ticket(
        ticket_id,
        status="rejected",
        reviewed_by=user["id"],
        note=payload.note if payload else None,
    )
    return _ticket_out(updated)  # type: ignore[arg-type]


@app.delete("/api/admin/tickets/{ticket_id}")
def admin_delete_ticket(ticket_id: str, _: dict = Depends(auth.require_admin)) -> dict:
    if not db.delete_ticket(ticket_id):
        raise HTTPException(status_code=404, detail="Заявката не е намерена")
    return {"status": "deleted", "id": ticket_id}


# ---------------------------------------------------------------------- #
# Споделяне във Facebook
# ---------------------------------------------------------------------- #
def _public_base(request: Request) -> str:
    """Публичният адрес на приложението (за линкове във Facebook)."""
    env = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if env:
        return env
    return str(request.base_url).rstrip("/")


def _facebook_post_text(event: Event, base_url: str) -> str:
    """Сглобява готов текст за публикация във Facebook."""
    lines: list[str] = [f"🎉 {event.title}", ""]

    if event.description:
        # Първите 2–3 изречения са достатъчни за пост.
        short = " ".join(event.description.split())
        if len(short) > 320:
            short = short[:317].rsplit(" ", 1)[0] + "…"
        lines += [short, ""]

    when = event.start.strftime("%d.%m.%Y, %H:%M")
    if event.end:
        when += f" – {event.end.strftime('%H:%M')}"
    lines.append(f"🗓 {when}")

    if event.venue:
        place = event.venue
        if event.address:
            place += f", {event.address}"
        lines.append(f"📍 {place}")

    if event.price:
        lines.append(f"🎟 {event.price}")

    if event.organizer:
        lines.append(f"👤 {event.organizer}")

    lines += ["", f"👉 Повече: {base_url}/event/{event.id}", "", "#Добрич #DobrichPulse"]

    return "\n".join(lines)


@app.get("/api/admin/events/{event_id}/facebook-post")
def admin_facebook_post(
    event_id: str, request: Request, _: dict = Depends(auth.require_admin)
) -> dict:
    """Връща готов текст и линк за публикуване във Facebook.

    Ако е зададен Page Access Token, публикува автоматично. Иначе връща
    готовия текст, който админът поставя ръчно.
    """
    event = db.get_event(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Събитието не е намерено")

    base = _public_base(request)
    text = _facebook_post_text(event, base)
    page_url = f"{base}/event/{event.id}"

    return {
        "text": text,
        "url": page_url,
        "share_url": f"https://www.facebook.com/sharer/sharer.php?u={quote(page_url)}",
        "page": _fb_page_url(),
        "auto": _fb_auto_enabled(),
    }


# ---------------------------------------------------------------------- #
# Facebook настройки и автоматично публикуване
# ---------------------------------------------------------------------- #
FB_KEY_PAGE_ID = "fb_page_id"
FB_KEY_TOKEN = "fb_access_token"
FB_KEY_AUTO = "fb_auto_publish"
FB_KEY_PAGE_NAME = "fb_page_name"
FB_KEY_PAGE_LINK = "fb_page_link"
FB_KEY_LAST_ERROR = "fb_last_error"


def _fb_page_url() -> str:
    """Линк към Facebook страницата (от настройки или подразбиране)."""
    link = db.get_setting(FB_KEY_PAGE_LINK)
    if link:
        return link
    page_id = db.get_setting(FB_KEY_PAGE_ID)
    if page_id:
        return f"https://www.facebook.com/{page_id}"
    return "https://www.facebook.com/dobrichpulse"


def _fb_auto_enabled() -> bool:
    """Автоматичното публикуване работи само с валиден токен."""
    return (
        db.get_setting(FB_KEY_AUTO) == "1"
        and bool(db.get_setting(FB_KEY_PAGE_ID))
        and bool(db.get_setting(FB_KEY_TOKEN))
    )


def _fb_settings_out() -> FacebookSettingsOut:
    token = db.get_setting(FB_KEY_TOKEN)
    return FacebookSettingsOut(
        page_id=db.get_setting(FB_KEY_PAGE_ID),
        has_token=bool(token),
        token_hint=(token[:6] + "…" + token[-4:]) if len(token) > 12 else "",
        auto_publish=db.get_setting(FB_KEY_AUTO) == "1",
        page_name=db.get_setting(FB_KEY_PAGE_NAME),
        page_link=_fb_page_url(),
        verified=bool(db.get_setting(FB_KEY_PAGE_NAME)),
        last_error=db.get_setting(FB_KEY_LAST_ERROR),
    )


def _fb_publish_event(event: Event, base_url: str) -> FacebookPublishResult:
    """Публикува събитие на страницата през Graph API.

    Записва резултата в `fb_posts`, за да не се публикува два пъти.
    """
    page_id = db.get_setting(FB_KEY_PAGE_ID)
    token = db.get_setting(FB_KEY_TOKEN)
    if not page_id or not token:
        return FacebookPublishResult(ok=False, error="Липсва Page ID или токен.")

    existing = db.get_fb_post(event.id)
    if existing and existing["status"] == "published" and existing["post_id"]:
        return FacebookPublishResult(
            ok=True,
            post_id=existing["post_id"],
            post_url=f"https://www.facebook.com/{existing['post_id']}",
        )

    message = _facebook_post_text(event, base_url)
    page_url = f"{base_url}/event/{event.id}"

    # Facebook изисква абсолютен URL за снимка.
    image = event.image_url
    if image and not image.startswith("http"):
        image = f"{base_url}{image}"

    try:
        result = publish_post(page_id, token, message, link=page_url, image_url=image)
    except FacebookError as exc:
        db.save_fb_post(event.id, status="failed", message=message, error=str(exc))
        db.set_setting(FB_KEY_LAST_ERROR, str(exc))
        return FacebookPublishResult(ok=False, error=str(exc))

    db.save_fb_post(event.id, status="published", post_id=result["id"], message=message)
    db.delete_setting(FB_KEY_LAST_ERROR)
    return FacebookPublishResult(
        ok=True,
        post_id=result["id"],
        post_url=f"https://www.facebook.com/{result['id']}",
    )


@app.get("/api/admin/facebook/settings", response_model=FacebookSettingsOut)
def admin_fb_get_settings(_: dict = Depends(auth.require_admin)) -> FacebookSettingsOut:
    """Текущи настройки (токенът не се връща)."""
    return _fb_settings_out()


@app.put("/api/admin/facebook/settings", response_model=FacebookSettingsOut)
def admin_fb_save_settings(
    payload: FacebookSettingsIn, _: dict = Depends(auth.require_admin)
) -> FacebookSettingsOut:
    """Записва Page ID, токен и флага за автоматично публикуване."""
    db.set_setting(FB_KEY_PAGE_ID, payload.page_id.strip())
    db.set_setting(FB_KEY_AUTO, "1" if payload.auto_publish else "0")

    # Празен токен означава „не променяй“ — така не се губи при редакция.
    if payload.access_token.strip():
        db.set_setting(FB_KEY_TOKEN, payload.access_token.strip())

    return _fb_settings_out()


@app.delete("/api/admin/facebook/settings")
def admin_fb_clear_settings(_: dict = Depends(auth.require_admin)) -> dict:
    """Изтрива токена и изключва автоматичното публикуване."""
    for key in (
        FB_KEY_PAGE_ID,
        FB_KEY_TOKEN,
        FB_KEY_AUTO,
        FB_KEY_PAGE_NAME,
        FB_KEY_PAGE_LINK,
        FB_KEY_LAST_ERROR,
    ):
        db.delete_setting(key)
    return {"status": "cleared"}


@app.post("/api/admin/facebook/test", response_model=FacebookTestResult)
def admin_fb_test(_: dict = Depends(auth.require_admin)) -> FacebookTestResult:
    """Проверява дали токенът важи и има достъп до страницата."""
    page_id = db.get_setting(FB_KEY_PAGE_ID)
    token = db.get_setting(FB_KEY_TOKEN)

    try:
        info = verify_token(page_id, token)
    except FacebookError as exc:
        db.set_setting(FB_KEY_LAST_ERROR, str(exc))
        return FacebookTestResult(ok=False, error=str(exc))

    name = info.get("name", "")
    link = info.get("link") or f"https://www.facebook.com/{info.get('id', page_id)}"
    db.set_setting(FB_KEY_PAGE_NAME, name)
    db.set_setting(FB_KEY_PAGE_LINK, link)
    db.delete_setting(FB_KEY_LAST_ERROR)

    return FacebookTestResult(ok=True, page_name=name, page_link=link)


@app.post("/api/admin/events/{event_id}/facebook-publish", response_model=FacebookPublishResult)
def admin_fb_publish(
    event_id: str, request: Request, _: dict = Depends(auth.require_admin)
) -> FacebookPublishResult:
    """Публикува събитието на Facebook страницата веднага."""
    event = db.get_event(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Събитието не е намерено")
    return _fb_publish_event(event, _public_base(request))


@app.get("/api/admin/facebook/posts")
def admin_fb_posts(_: dict = Depends(auth.require_admin)) -> list[dict]:
    """История на публикациите (за да се вижда какво е публикувано)."""
    return db.list_fb_posts()


# ---------------------------------------------------------------------- #
# Импорт от Facebook пост (админ)
# ---------------------------------------------------------------------- #
@app.post("/api/admin/parse-post", response_model=ParsedEventOut)
def admin_parse_post(
    payload: ParsePostRequest, _: dict = Depends(auth.require_admin)
) -> ParsedEventOut:
    """Разпознава събитие от текст на Facebook публикация.

    Не публикува нищо — връща попълнени полета, които админът преглежда
    и коригира, преди да създаде събитие или заявка.
    """
    parsed = parse_post(payload.text)
    return ParsedEventOut(
        title=parsed.title,
        description=parsed.description,
        category=parsed.category,
        start=parsed.start,
        end=parsed.end,
        venue=parsed.venue,
        address=parsed.address,
        price=parsed.price,
        organizer=parsed.organizer,
        source_url=parsed.source_url,
        tags=parsed.tags,
        confidence=parsed.confidence,
        warnings=parsed.warnings,
    )


def _split_posts(text: str, separator: str) -> list[str]:
    """Разделя текста на отделни постове по разделител на собствен ред."""
    sep = (separator or "---").strip()
    if not sep:
        return [text.strip()] if text.strip() else []

    # Разделителят трябва да е на собствен ред (с произволен отстъп).
    pattern = rf"(?m)^\s*{re.escape(sep)}\s*$"
    parts = re.split(pattern, text)
    return [p.strip() for p in parts if p.strip()]


@app.post("/api/admin/parse-batch", response_model=ParseBatchResponse)
def admin_parse_batch(
    payload: ParseBatchRequest, _: dict = Depends(auth.require_admin)
) -> ParseBatchResponse:
    """Разпознава много постове наведнъж.

    Постовете се разделят с `---` на собствен ред. Нищо не се публикува —
    връща се списък с разпознатите полета, които админът преглежда.
    """
    posts = _split_posts(payload.text, payload.separator)
    items: list[ParsedBatchItem] = []

    for index, post in enumerate(posts):
        parsed = parse_post(post)
        preview = " ".join(post.split())[:120]
        items.append(
            ParsedBatchItem(
                index=index,
                raw_preview=preview,
                parsed=ParsedEventOut(
                    title=parsed.title,
                    description=parsed.description,
                    category=parsed.category,
                    start=parsed.start,
                    end=parsed.end,
                    venue=parsed.venue,
                    address=parsed.address,
                    price=parsed.price,
                    organizer=parsed.organizer,
                    source_url=parsed.source_url,
                    tags=parsed.tags,
                    confidence=parsed.confidence,
                    warnings=parsed.warnings,
                ),
            )
        )

    return ParseBatchResponse(total=len(items), items=items)


@app.post("/api/admin/publish-batch", response_model=PublishBatchResponse)
def admin_publish_batch(
    payload: PublishBatchRequest, user: dict = Depends(auth.require_admin)
) -> PublishBatchResponse:
    """Публикува избраните разпознати събития наведнъж.

    Дубликатите се пропускат: събитие със същото заглавие и начален час
    вече в базата не се създава повторно.
    """
    existing = {(e.title.strip().lower(), e.start) for e in db.list_events()}
    created_ids: list[str] = []
    skipped = 0

    for item in payload.events:
        key = (item.title.strip().lower(), item.start)
        if key in existing:
            skipped += 1
            continue

        event = Event(
            id=f"evt-{secrets.token_hex(6)}",
            is_placeholder=False,
            posted_at=datetime.now(),
            **item.model_dump(),
        )
        db.save_event(event, created_by=user["id"])
        existing.add(key)
        created_ids.append(event.id)

    _load_index()
    return PublishBatchResponse(
        created=len(created_ids),
        skipped=skipped,
        total_events=len(index.events),
        ids=created_ids,
    )


# ---------------------------------------------------------------------- #
# Админ API (само за is_admin)
# ---------------------------------------------------------------------- #
@app.get("/api/admin/events", response_model=list[Event])
def admin_list_events(_: dict = Depends(auth.require_admin)) -> list[Event]:
    return index.events


@app.post("/api/admin/events", response_model=Event, status_code=201)
def admin_create_event(
    payload: EventInput, request: Request, user: dict = Depends(auth.require_admin)
) -> Event:
    event = Event(
        id=f"evt-{secrets.token_hex(6)}",
        is_placeholder=False,
        posted_at=datetime.now(),
        **payload.model_dump(),
    )
    db.save_event(event, created_by=user["id"])
    _load_index()

    if _fb_auto_enabled():
        try:
            _fb_publish_event(event, _public_base(request))
        except Exception:  # noqa: BLE001
            pass

    return event


@app.put("/api/admin/events/{event_id}", response_model=Event)
def admin_update_event(
    event_id: str, payload: EventInput, _: dict = Depends(auth.require_admin)
) -> Event:
    existing = db.get_event(event_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Събитието не е намерено")
    event = Event(
        id=event_id,
        is_placeholder=False,
        posted_at=existing.posted_at or datetime.now(),
        **payload.model_dump(),
    )
    db.save_event(event)
    _load_index()
    return event


@app.delete("/api/admin/events/{event_id}")
def admin_delete_event(event_id: str, _: dict = Depends(auth.require_admin)) -> dict:
    if not db.delete_event(event_id):
        raise HTTPException(status_code=404, detail="Събитието не е намерено")
    db.delete_attendance_for_event(event_id)
    _load_index()
    return {"status": "deleted", "id": event_id}


@app.post("/api/admin/reindex")
def admin_reindex(_: dict = Depends(auth.require_admin)) -> dict:
    _load_index()
    return {
        "status": "reindexed",
        "count": len(index.events),
        "last_indexed": index.last_indexed,
    }


# ---------------------------------------------------------------------- #
# Скрейп от външни източници (админ)
# ---------------------------------------------------------------------- #
@app.post("/api/admin/scrape", response_model=ScrapeResult)
def admin_scrape(
    payload: ScrapeRequest | None = None,
    _: dict = Depends(auth.require_admin),
) -> ScrapeResult:
    """Изтегля предстоящите събития от всички източници и ги запазва.

    Източници:
    - **visit.dobrich.bg** — WordPress + The Events Calendar REST API
      (структурирани данни, без HTML парсване).
    - **eventim.bg** — официален билетен портал; парсва се HTML-ът на
      градската страница за Добрич.
    - **ycd.bg** — Младежки център – Добрич; WordPress REST API, датите се
      извличат от заглавието/текста на публикациите.
    - **dramadobrich.com** — Драматичен театър „Йордан Йовков“; програмата
      е HTML таблица, взимат се само спектаклите в Добрич (без турнетата).
    - **kinoarena.com** — Кино Арена DS Park Добрич; по едно събитие на
      прожекция за следващите 7 дни.

    Събитията се разпознават по стабилен id, така че повторното изтегляне
    обновява съществуващите вместо да създава дубликати. Ако един източник
    се провали, другите пак се обработват.
    """
    options = payload or ScrapeRequest()

    fetched: list[Event] = []
    errors: list[str] = []

    try:
        fetched.extend(fetch_events(limit=options.limit))
    except DobrichSourceError as exc:
        errors.append(f"visit.dobrich.bg: {exc}")

    try:
        fetched.extend(fetch_eventim_events(limit=options.limit))
    except EventimSourceError as exc:
        errors.append(f"eventim.bg: {exc}")

    try:
        fetched.extend(fetch_ycd_events(limit=options.limit))
    except YcdSourceError as exc:
        errors.append(f"ycd.bg: {exc}")

    try:
        fetched.extend(fetch_drama_events(limit=options.limit))
    except DramaSourceError as exc:
        errors.append(f"dramadobrich.com: {exc}")

    try:
        fetched.extend(fetch_kino_events(days=7))
    except KinoSourceError as exc:
        errors.append(f"kinoarena.com: {exc}")

    if not fetched and errors:
        raise HTTPException(status_code=502, detail="; ".join(errors))

    created = updated = 0
    for event in fetched:
        if db.get_event(event.id):
            updated += 1
        else:
            created += 1
        db.save_event(event)

    _load_index()
    return ScrapeResult(
        fetched=len(fetched),
        created=created,
        updated=updated,
        total_events=len(index.events),
        events=fetched,
    )


@app.get("/api/admin/users", response_model=list[UserOut])
def admin_list_users(_: dict = Depends(auth.require_admin)) -> list[UserOut]:
    return [_user_out(u) for u in db.list_users()]


@app.post("/api/admin/users/{user_id}/admin")
def admin_grant(user_id: str, _: dict = Depends(auth.require_admin)) -> dict:
    if not db.set_admin(user_id, True):
        raise HTTPException(status_code=404, detail="Потребителят не е намерен")
    return {"status": "granted", "user_id": user_id}


@app.delete("/api/admin/users/{user_id}/admin")
def admin_revoke(user_id: str, user: dict = Depends(auth.require_admin)) -> dict:
    if user_id == user["id"]:
        raise HTTPException(status_code=400, detail="Не можеш да си отнемеш собствените права")
    if not db.set_admin(user_id, False):
        raise HTTPException(status_code=404, detail="Потребителят не е намерен")
    return {"status": "revoked", "user_id": user_id}


# ---------------------------------------------------------------------- #
# Frontend
# ---------------------------------------------------------------------- #
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Качените снимки се сервират от /uploads/<име>.
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


def _page(filename: str) -> FileResponse:
    path = STATIC_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Страницата не е намерена")
    return FileResponse(path)


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return _page("index.html")


@app.get("/login", include_in_schema=False)
def serve_login() -> FileResponse:
    return _page("login.html")


@app.get("/admin", include_in_schema=False)
def serve_admin() -> FileResponse:
    return _page("admin.html")


@app.get("/submit", include_in_schema=False)
def serve_submit() -> FileResponse:
    return _page("submit.html")


@app.get("/map", include_in_schema=False)
def serve_map() -> FileResponse:
    """Таб с карта на всички събития."""
    return _page("map.html")


@app.get("/cinema", include_in_schema=False)
def serve_cinema() -> FileResponse:
    """Таб с кино програмата на Кино Арена Добрич."""
    return _page("cinema.html")


@app.get("/event/{event_id}", include_in_schema=False)
def serve_event(event_id: str) -> FileResponse:
    """Страница за едно събитие — ползва се при споделяне във Facebook.

    Facebook чете Open Graph таговете от тук, за да покаже заглавие,
    описание и снимка в поста.
    """
    return _page("event.html")
