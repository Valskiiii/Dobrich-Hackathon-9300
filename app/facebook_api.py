"""Публикуване във Facebook през официалния Graph API.

Използва **Page Access Token** — това е единственият легален и надежден
начин за автоматична публикация на страница. Не се използват имейл и
парола: Meta блокира автоматични влизания (2FA, datacenter IP, проверки
за необичайна активност) и такова влизане нарушава условията за ползване.

Как се взима токен (еднократно, ~5 минути):

1. Отвори https://developers.facebook.com/apps → **Create App** →
   тип **Business**.
2. В app-а: **Add Product** → **Facebook Login for Business** (или само
   Graph API Explorer).
3. Отвори https://developers.facebook.com/tools/explorer/
4. Горе вдясно избери своето приложение.
5. **Permissions**: добави
   - `pages_show_list`
   - `pages_manage_posts`
   - `pages_read_engagement`
6. Натисни **Generate Access Token** и се логни с акаунта, който
   администрира страницата Dobrich Pulse.
7. Върни се в Explorer → **Get Page Access Token** (или `GET /me/accounts`).
   Копирай токена на страницата (не потребителския!).
8. Постави го в `/admin` → таб **Настройки** → **Facebook**.

Токенът от Explorer е краткотраен (~1 час). За дълготраен:
`GET /oauth/access_token?grant_type=fb_exchange_token&client_id=...&client_secret=...&fb_exchange_token=...`
след което page token-ът става практически безсроков.

Токенът се пази в базата (таблица `settings`), не в кода и не в git.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

GRAPH_VERSION = "v21.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"


class FacebookError(Exception):
    """Грешка при работа с Facebook Graph API."""


def _request(
    path: str,
    *,
    method: str = "GET",
    params: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> dict:
    """Прави заявка към Graph API и връща JSON."""
    url = f"{GRAPH}/{path.lstrip('/')}"
    data = None

    if method == "GET":
        if params:
            url += "?" + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params or {}).encode()

    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(body)
            err = payload.get("error", {})
            msg = err.get("message") or body
            code = err.get("code")
            subcode = err.get("error_subcode")
            detail = f"{msg}"
            if code:
                detail += f" (code {code}"
                if subcode:
                    detail += f"/{subcode}"
                detail += ")"
        except (ValueError, AttributeError):
            detail = body or f"HTTP {exc.code}"
        raise FacebookError(detail) from exc
    except urllib.error.URLError as exc:
        raise FacebookError(f"Мрежова грешка: {exc.reason}") from exc


def verify_token(page_id: str, token: str) -> dict:
    """Проверява дали токенът важи и има ли достъп до страницата.

    Връща `{"id", "name", "username"}` на страницата.
    """
    if not page_id or not token:
        raise FacebookError("Липсва Page ID или токен.")

    info = _request(
        page_id,
        params={"fields": "id,name,username,link", "access_token": token},
    )
    if "error" in info:
        raise FacebookError(str(info["error"]))
    return info


def publish_post(
    page_id: str,
    token: str,
    message: str,
    *,
    link: str | None = None,
    image_url: str | None = None,
) -> dict:
    """Публикува пост на страницата.

    Ако има `image_url`, ползва `/photos` (снимка + текст), иначе `/feed`.
    Връща `{"id": "<post-id>"}`.
    """
    if not page_id or not token:
        raise FacebookError("Липсва Page ID или токен.")

    if image_url:
        params = {
            "url": image_url,
            "caption": message,
            "access_token": token,
        }
        result = _request(f"{page_id}/photos", method="POST", params=params)
    else:
        params = {"message": message, "access_token": token}
        if link:
            params["link"] = link
        result = _request(f"{page_id}/feed", method="POST", params=params)

    post_id = result.get("id") or result.get("post_id")
    if not post_id:
        raise FacebookError(f"Facebook не върна ID на публикацията: {result}")
    return {"id": post_id}


def delete_post(post_id: str, token: str) -> bool:
    """Изтрива публикация (по избор — при грешно публикуване)."""
    try:
        _request(post_id, method="DELETE", params={"access_token": token})
        return True
    except FacebookError:
        return False
