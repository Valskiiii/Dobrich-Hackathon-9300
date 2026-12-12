"""Pydantic модели за събитията."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Event(BaseModel):
    """Едно събитие, извлечено от Facebook група."""

    id: str
    title: str
    description: str = ""
    category: str = "Друго"
    start: datetime
    end: datetime | None = None
    venue: str = ""
    address: str = ""
    price: str | None = None
    organizer: str = ""
    source_url: str = ""
    image_url: str | None = None
    tags: list[str] = Field(default_factory=list)
    posted_at: datetime | None = None
    # True само за стари примерни записи; реалните са False.
    is_placeholder: bool = False


class EventListResponse(BaseModel):
    items: list[Event]
    total: int
    limit: int
    offset: int
    generated_at: datetime


class CategoryInfo(BaseModel):
    name: str
    count: int
    icon: str = "•"


class StatsResponse(BaseModel):
    total: int
    upcoming: int
    this_week: int
    categories: int
    next_event: Event | None = None
    last_indexed: datetime | None = None
    source: str = "placeholder"


# ---------------------------------------------------------------------- #
# Автентикация
# ---------------------------------------------------------------------- #
class RegisterRequest(BaseModel):
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: str
    email: str
    provider: str = "password"
    is_admin: bool = False
    created_at: datetime | None = None


class AuthResponse(BaseModel):
    user: UserOut


class EventInput(BaseModel):
    """Данни за създаване/редакция на събитие от админ таблото."""

    title: str = Field(min_length=2, max_length=200)
    description: str = ""
    category: str = "Друго"
    start: datetime
    end: datetime | None = None
    venue: str = ""
    address: str = ""
    price: str | None = None
    organizer: str = ""
    source_url: str = ""
    image_url: str | None = None
    tags: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------- #
# Тикети (заявки за събития от потребители)
# ---------------------------------------------------------------------- #
class TicketInput(BaseModel):
    """Заявка от потребител за добавяне на събитие."""

    title: str = Field(min_length=2, max_length=200)
    description: str = ""
    category: str = "Друго"
    start: datetime
    end: datetime | None = None
    venue: str = ""
    address: str = ""
    price: str | None = None
    organizer: str = ""
    source_url: str = ""
    image_url: str | None = None
    tags: list[str] = Field(default_factory=list)


class TicketOut(BaseModel):
    id: str
    user_id: str
    user_email: str | None = None
    status: str = "pending"
    title: str
    description: str = ""
    category: str = "Друго"
    start: datetime
    end: datetime | None = None
    venue: str = ""
    address: str = ""
    price: str | None = None
    organizer: str = ""
    source_url: str = ""
    image_url: str | None = None
    tags: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    review_note: str | None = None
    event_id: str | None = None


class TicketReviewRequest(BaseModel):
    """Одобрение или отказ на тикет."""

    note: str | None = None


class TicketStats(BaseModel):
    pending: int = 0
    approved: int = 0
    rejected: int = 0
    total: int = 0


# ---------------------------------------------------------------------- #
# Facebook автоматично публикуване
# ---------------------------------------------------------------------- #
class FacebookSettingsIn(BaseModel):
    """Настройки за автоматично публикуване във Facebook."""

    page_id: str = ""
    access_token: str = ""
    # Публикувай автоматично при одобрение на заявка.
    auto_publish: bool = False


class FacebookSettingsOut(BaseModel):
    page_id: str = ""
    # Токенът никога не се връща към браузъра — само индикатор, че е зададен.
    has_token: bool = False
    token_hint: str = ""
    auto_publish: bool = False
    page_name: str = ""
    page_link: str = ""
    verified: bool = False
    last_error: str = ""


class FacebookTestResult(BaseModel):
    ok: bool
    page_name: str = ""
    page_link: str = ""
    error: str = ""


class FacebookPublishResult(BaseModel):
    ok: bool
    post_id: str = ""
    post_url: str = ""
    error: str = ""


# ---------------------------------------------------------------------- #
# „Ще дойда“ (присъствие)
# ---------------------------------------------------------------------- #
class AttendanceOut(BaseModel):
    """Състояние на бутона „Ще дойда“ за едно събитие."""

    event_id: str
    count: int = 0
    going: bool = False
    # Изисква ли се вход, за да се натисне (True, когато няма сесия).
    requires_login: bool = False
    # Първите няколко имейла — за показване „Иван, Мария и още 3-ма“.
    recent: list[str] = Field(default_factory=list)


class AttendanceListOut(BaseModel):
    items: list[AttendanceOut] = Field(default_factory=list)


# ---------------------------------------------------------------------- #
# Импорт от Facebook пост
# ---------------------------------------------------------------------- #
class ParsePostRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class ParsedEventOut(BaseModel):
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
    tags: list[str] = Field(default_factory=list)
    confidence: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------- #
# Пакетен импорт (няколко поста наведнъж)
# ---------------------------------------------------------------------- #
class ParseBatchRequest(BaseModel):
    """Няколко поста, разделени с `---` на отделен ред."""

    text: str = Field(min_length=1, max_length=200000)
    separator: str = Field(default="---", max_length=20)


class ParsedBatchItem(BaseModel):
    index: int
    raw_preview: str = ""
    parsed: ParsedEventOut


class ParseBatchResponse(BaseModel):
    total: int = 0
    items: list[ParsedBatchItem] = Field(default_factory=list)


class PublishBatchRequest(BaseModel):
    """Публикува избраните разпознати събития."""

    events: list[EventInput] = Field(min_length=1, max_length=100)


class PublishBatchResponse(BaseModel):
    created: int = 0
    skipped: int = 0
    total_events: int = 0
    ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------- #
# Извличане на събитие от снимка (vision LLM)
# ---------------------------------------------------------------------- #
class ScanResult(BaseModel):
    """Резултат от разчитане на снимка на брошура/плакат."""

    ok: bool = True
    image_url: str = ""
    parsed: ParsedEventOut = Field(default_factory=ParsedEventOut)
    error: str | None = None


class LlmSettingsIn(BaseModel):
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    enabled: bool = False


class LlmSettingsOut(BaseModel):
    base_url: str = ""
    model: str = ""
    has_key: bool = False
    key_hint: str = ""
    enabled: bool = False
    last_error: str | None = None


class LlmTestResult(BaseModel):
    ok: bool = False
    error: str | None = None
    models: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------- #
# Скрейп от visit.dobrich.bg
# ---------------------------------------------------------------------- #
class ScrapeRequest(BaseModel):
    limit: int = Field(default=100, ge=1, le=100)


class ScrapeResult(BaseModel):
    fetched: int = 0
    created: int = 0
    updated: int = 0
    total_events: int = 0
    source: str = "visit.dobrich.bg"
    events: list[Event] = Field(default_factory=list)
