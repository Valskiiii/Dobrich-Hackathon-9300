"""Автентикация: пароли, сесийни бисквитки и Google OAuth.

Паролите се хешират със `scrypt` от стандартната библиотека (без външни
зависимости). Сесията е подписана бисквитка, която съдържа само токена —
самите данни живеят в SQLite.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from . import db

SESSION_COOKIE = "dobrich_session"
SESSION_DAYS = 30

# --- Google OAuth настройки (по избор) --------------------------------- #
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
# Ако не е зададен изрично, се изчислява от заявката (виж `redirect_uri_for`).
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "")
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"


def google_enabled() -> bool:
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


def redirect_uri_for(request: Request) -> str:
    """Връща redirect URI-а за OAuth.

    Приоритет:
      1. `GOOGLE_REDIRECT_URI` от env (ако е зададен);
      2. автоматично от текущата заявка — работи и локално, и на Render,
         без да е нужно да пипаш нищо при deploy.
    """
    if GOOGLE_REDIRECT_URI:
        return GOOGLE_REDIRECT_URI
    return str(request.url_for("google_callback"))


# ---------------------------------------------------------------------- #
# Пароли
# ---------------------------------------------------------------------- #
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(bytes.fromhex(digest_hex)),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def validate_email(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 254:
        raise HTTPException(status_code=400, detail="Невалиден имейл адрес")
    return email


def validate_login_identifier(value: str) -> str:
    """Приема имейл ИЛИ просто потребителско име (напр. `admin`)."""
    value = (value or "").strip().lower()
    if not value:
        raise HTTPException(status_code=400, detail="Въведи имейл или потребителско име")
    if len(value) > 254:
        raise HTTPException(status_code=400, detail="Твърде дълго потребителско име")
    if "@" in value:
        return validate_email(value)
    # Потребителско име: букви, цифри, точка, тире, долна черта.
    import re

    if not re.fullmatch(r"[a-z0-9._-]{2,64}", value):
        raise HTTPException(status_code=400, detail="Невалидно потребителско име")
    return value


def validate_password(password: str) -> str:
    if not password or len(password) < 8:
        raise HTTPException(status_code=400, detail="Паролата трябва да е поне 8 символа")
    if len(password) > 200:
        raise HTTPException(status_code=400, detail="Паролата е твърде дълга")
    return password


# ---------------------------------------------------------------------- #
# Сесии
# ---------------------------------------------------------------------- #
def start_session(user_id: str) -> str:
    return db.create_session(user_id, days=SESSION_DAYS)


def set_session_cookie(response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=os.getenv("COOKIE_SECURE", "0") == "1",
        path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def current_user(request: Request) -> dict[str, Any] | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return db.get_session_user(token)


def require_user(request: Request) -> dict[str, Any]:
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Изисква се вход")
    return user


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if not user.get("is_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Няма достъп")
    return user


# ---------------------------------------------------------------------- #
# Google OAuth
# ---------------------------------------------------------------------- #
def google_authorize_url(state: str, redirect_uri: str) -> str:
    from urllib.parse import urlencode

    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def google_exchange_code(code: str, redirect_uri: str) -> dict[str, Any]:
    """Разменя authorization code за профил (email) от Google."""
    import httpx

    with httpx.Client(timeout=15) as client:
        token_resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Google входът се провали")
        access_token = token_resp.json().get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="Google не върна токен")

        info_resp = client.get(
            GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
        )
        if info_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Google профилът не е достъпен")
        info = info_resp.json()

    email = (info.get("email") or "").strip().lower()
    if not email or not info.get("email_verified", True):
        raise HTTPException(status_code=400, detail="Google акаунтът няма потвърден имейл")
    return {"email": email}
