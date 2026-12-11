"""Точка за стартиране: `python main.py` (или `uvicorn app.main:app --reload`).

За хостинг (Render, Railway, Fly.io, Docker) портът се взима от `$PORT`,
а адресът е `0.0.0.0`, за да е достъпно приложението отвън.
"""

from __future__ import annotations

import os

import uvicorn

from app.main import app

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    # Локално ползваме 127.0.0.1 + reload; на хостинг — 0.0.0.0 без reload.
    is_local = "PORT" not in os.environ
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1" if is_local else "0.0.0.0",
        port=port,
        reload=is_local,
    )
