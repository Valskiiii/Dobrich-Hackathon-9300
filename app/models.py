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
    # True, докато данните са плейсхолдър, а не реално извлечени от Facebook.
    is_placeholder: bool = True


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
    google_enabled: bool = False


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
