"""Извличане на събитие от снимка на брошура чрез vision LLM.

Потребителят снима плакат/брошура на телефона си, снимката отива при
vision модел, а той връща структурирани данни за събитието. Резултатът
се показва във формата на `/submit`, потребителят го коригира и го
изпраща като обикновена заявка (тикет).

Защо OpenAI-съвместим API
-------------------------
Почти всички доставчици днес предлагат `/chat/completions` с
`image_url` content part: OpenAI, OpenRouter, Groq, Together, Ollama,
LM Studio, а Gemini има съвместим endpoint. Затова тук има **един**
клиент, а доставчикът се сменя само с `base_url` + `model` + ключ.

Настройка (в `/admin` → Настройки):

    base_url: https://api.openai.com/v1        (или друг съвместим)
    model:    gpt-4o-mini                      (или друг vision модел)
    api_key:  sk-…

Ако ключът липсва, `extract_event()` хвърля `LlmNotConfigured`, а
endpoint-ът връща ясно съобщение — снимката пак се качва, за да може
потребителят да попълни формата ръчно.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from typing import Any

import httpx

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"

# Колко дълго чакаме модела. Vision заявките понякога отнемат 20-40 сек.
DEFAULT_TIMEOUT = 75.0

# Категориите, които приложението разбира. Моделът трябва да избере
# точно една от тях — така не се налага после да мапваме свободен текст.
CATEGORIES = (
    "Музика",
    "Театър",
    "Изложба",
    "Спорт",
    "Храна",
    "Образование",
    "Кино",
    "Детски",
    "Общност",
    "Друго",
)

SYSTEM_PROMPT = """Ти си асистент, който извлича данни за събитие от снимка на \
плакат, брошура, флаер или афиш. Отговаряш САМО с валиден JSON без обяснения.

Върни точно този обект:

{
  "title": "кратко заглавие на събитието",
  "description": "1-3 изречения какво ще се случи",
  "category": "една от: Музика, Театър, Изложба, Спорт, Храна, Образование, Кино, Детски, Общност, Друго",
  "start": "YYYY-MM-DDTHH:MM:SS",
  "end": "YYYY-MM-DDTHH:MM:SS или null",
  "venue": "име на мястото (зала, театър, парк)",
  "address": "адрес с град",
  "price": "напр. '15 лв' или 'Безплатно', или null",
  "organizer": "кой организира",
  "source_url": "линк или сайт, ако е изписан на снимката, иначе празен низ",
  "tags": ["до", "пет", "кратки", "тага"],
  "confidence": {"title": "high", "start": "high", "venue": "medium"},
  "warnings": ["какво не е ясно от снимката"]
}

Правила:
- Всички текстове са на български, както са на снимката.
- Ако на снимката няма година, приеми {year}.
- Ако има само дата без час, сложи 19:00 за концерт/театър и 10:00 за
  изложба, спорт, конференция или базар.
- Ако има диапазон от дати (напр. „5-19 декември“), сложи първата дата в
  "start", а последната в "end".
- "confidence" съдържа само полетата, които си извлякъл, със стойност
  "high" (ясно изписано), "medium" (предположено) или "low" (почти не се чете).
- "warnings" е списък с това, което липсва или е нечетливо. Ако всичко е
  ясно, върни празен списък.
- Не измисляй данни. Ако поле липсва, върни празен низ (или null за
  "price"/"end").
- Ако снимката НЕ е за събитие, върни {"error": "кратко описание какво е на снимката"}.
"""


class LlmError(RuntimeError):
    """Проблем при връзката с LLM доставчика."""


class LlmNotConfigured(LlmError):
    """Липсва API ключ или модел в настройките."""


def _strip_fences(text: str) -> str:
    """Маха ```json … ``` обвивка, ако моделът я е добавил."""
    text = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        return fence.group(1).strip()
    return text


def _extract_json(text: str) -> dict[str, Any]:
    """Намира JSON обекта в отговора на модела."""
    cleaned = _strip_fences(text)

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    # Моделът понякога слага текст преди/след JSON-а — взимаме първия обект.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(cleaned[start : end + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    raise LlmError("Моделът не върна валиден JSON.")


def _parse_dt(value: Any) -> datetime | None:
    """Парсва дата от модела (ISO или `YYYY-MM-DD HH:MM`)."""
    if not value or not isinstance(value, str):
        return None

    text = value.strip().replace("Z", "").replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[: len(fmt) + 2], fmt)
        except ValueError:
            continue

    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _clean_str(value: Any, limit: int = 500) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:limit]


def _clean_tags(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        tag = _clean_str(item, 40).lstrip("#").strip()
        if tag and tag.lower() not in {t.lower() for t in out}:
            out.append(tag)
    return out[:8]


def _clean_confidence(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    allowed = {"high", "medium", "low"}
    out: dict[str, str] = {}
    for key, level in value.items():
        if isinstance(level, str) and level.lower() in allowed:
            out[_clean_str(key, 30)] = level.lower()
    return out


def normalize(data: dict[str, Any]) -> dict[str, Any]:
    """Привежда отговора на модела към очаквания формат.

    Изнася се отделно, за да може да се тества офлайн без мрежа.
    """
    category = _clean_str(data.get("category"), 40)
    if category not in CATEGORIES:
        category = "Друго"

    start = _parse_dt(data.get("start"))
    end = _parse_dt(data.get("end"))
    if end and start and end < start:
        end = None

    price = data.get("price")
    price_text = _clean_str(price, 60) if isinstance(price, str) else None
    if price_text and price_text.lower() in {"null", "none", "-", "няма"}:
        price_text = None

    warnings = data.get("warnings")
    warning_list = (
        [_clean_str(w, 200) for w in warnings if _clean_str(w, 200)]
        if isinstance(warnings, list)
        else []
    )

    return {
        "title": _clean_str(data.get("title"), 200),
        "description": _clean_str(data.get("description"), 2000),
        "category": category,
        "start": start,
        "end": end,
        "venue": _clean_str(data.get("venue"), 200),
        "address": _clean_str(data.get("address"), 300),
        "price": price_text,
        "organizer": _clean_str(data.get("organizer"), 200),
        "source_url": _clean_str(data.get("source_url"), 500),
        "tags": _clean_tags(data.get("tags")),
        "confidence": _clean_confidence(data.get("confidence")),
        "warnings": warning_list,
    }


def extract_event(
    image_bytes: bytes,
    mime: str,
    *,
    base_url: str,
    api_key: str,
    model: str,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Праща снимката към vision модела и връща нормализирани данни.

    Хвърля `LlmNotConfigured` без ключ и `LlmError` при проблем с мрежата
    или невалиден отговор.
    """
    if not api_key:
        raise LlmNotConfigured("Липсва API ключ за LLM. Добави го в /admin → Настройки.")
    if not model:
        raise LlmNotConfigured("Липсва модел за LLM. Добави го в /admin → Настройки.")

    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    encoded = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime};base64,{encoded}"

    payload = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 1200,
        "messages": [
            {
                "role": "system",
                "content": SYSTEM_PROMPT.replace("{year}", str(datetime.now().year)),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Извлечи данните за събитието от тази снимка.",
                    },
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
    }

    try:
        response = httpx.post(
            f"{base}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise LlmError(f"Мрежова грешка към LLM: {exc}") from exc

    if response.status_code == 401:
        raise LlmError("LLM отказа заявката: невалиден API ключ (401).")
    if response.status_code == 429:
        raise LlmError("LLM достигна лимита за заявки (429). Опитай пак след малко.")
    if response.status_code >= 400:
        detail = ""
        try:
            body = response.json()
            detail = body.get("error", {}).get("message", "") or str(body)[:200]
        except Exception:  # noqa: BLE001
            detail = response.text[:200]
        raise LlmError(f"LLM върна HTTP {response.status_code}: {detail}")

    try:
        body = response.json()
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError) as exc:
        raise LlmError("Неочакван отговор от LLM.") from exc

    # Някои доставчици връщат content като списък от части.
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )

    data = _extract_json(str(content))

    if "error" in data and not data.get("title"):
        raise LlmError(_clean_str(data["error"], 300) or "На снимката няма събитие.")

    return normalize(data)


def verify(base_url: str, api_key: str, model: str, *, timeout: float = 30.0) -> dict:
    """Проверява дали ключът и моделът работят (без снимка).

    Ползва `/models`, защото е евтино и не харчи токени. Ако доставчикът
    не поддържа `/models`, връщаме `ok=True` при 200 и обяснение иначе.
    """
    if not api_key:
        return {"ok": False, "error": "Липсва API ключ."}

    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    try:
        response = httpx.get(
            f"{base}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        return {"ok": False, "error": f"Мрежова грешка: {exc}"}

    if response.status_code == 401:
        return {"ok": False, "error": "Невалиден API ключ (401)."}
    if response.status_code >= 400:
        return {"ok": False, "error": f"HTTP {response.status_code}"}

    available: list[str] = []
    try:
        body = response.json()
        for item in body.get("data", []):
            if isinstance(item, dict) and item.get("id"):
                available.append(str(item["id"]))
    except Exception:  # noqa: BLE001
        pass

    if model and available and model not in available:
        return {
            "ok": False,
            "error": f"Моделът „{model}“ не е в списъка на доставчика.",
            "models": available[:40],
        }

    return {"ok": True, "models": available[:40]}
