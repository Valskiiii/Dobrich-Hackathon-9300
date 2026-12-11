# Добрич Събития

Приложение, което събира събития от местните Facebook групи за Добрич,
индексира ги и ги показва подредени — по дата, категория, място и цена.

> **Статус:** работи с **плейсхолдър данни**. Реалното извличане от Facebook
> ще бъде добавено по-късно (виж `app/facebook_source.py`).

## Стартиране

```powershell
# 1. Инсталирай зависимостите (веднъж)
& '.venv\Scripts\python.exe' -m pip install -r requirements.txt

# 2. Пусни сървъра
& '.venv\Scripts\python.exe' main.py
```

Отвори <http://127.0.0.1:8000>.

Алтернативно:

```powershell
& '.venv\Scripts\python.exe' -m uvicorn app.main:app --reload
```

## Какво има вътре

| Път | Описание |
| --- | --- |
| `main.py` | Точка за стартиране (uvicorn). |
| `app/main.py` | FastAPI приложение: API + сервиране на frontend-а. |
| `app/models.py` | Pydantic модели (`Event`, отговори, статистики). |
| `app/index.py` | Индекс в паметта: търсене, филтри, сортиране, агрегати. |
| `app/placeholder_data.py` | Примерните 14 събития (датите се смятат спрямо днес). |
| `app/facebook_source.py` | Stub за бъдещото извличане от Facebook. |
| `static/` | Frontend: HTML + CSS + vanilla JS (без build стъпка). |
| `Dockerfile`, `Procfile`, `render.yaml`, `fly.toml` | Готови конфигурации за хостинг. |

## API

| Метод | Път | Описание |
| --- | --- | --- |
| `GET` | `/api/events` | Списък събития с търсене и филтри. |
| `GET` | `/api/events/{id}` | Детайли за едно събитие. |
| `GET` | `/api/categories` | Категории с брой събития. |
| `GET` | `/api/stats` | Обобщение (предстоящи, тази седмица, следващо). |
| `POST` | `/api/reindex` | Преизчислява индекса. |
| `GET` | `/api/health` | Проверка на състоянието. |

### Параметри на `/api/events`

- `q` — текст за търсене (заглавие, описание, място, тагове, организатор)
- `category` — категория (напр. `Музика`)
- `date_from`, `date_to` — ISO дати
- `free_only` — само безплатни
- `include_past` — включи минали събития
- `sort` — `date` \| `title` \| `category` \| `newest`
- `limit`, `offset` — пагинация

Пример:

```
/api/events?q=джаз&sort=date&limit=12
```

## Следващи стъпки

1. Имплементирай `fetch_events()` в `app/facebook_source.py` с разрешен достъп
   (Graph API / официален експорт).
2. Замени `build_placeholder_events()` в `app/main.py` с реалния източник.
3. Добави периодично обновяване (напр. фонова задача на всеки N минути).
4. При нужда — премини от индекс в паметта към SQLite/Postgres.

## Хостинг

**GitHub Pages не става** — той сервира само статични файлове, а тук има Python
backend. GitHub служи като хранилище на кода, а самото приложение се пуска на
безплатен Python хостинг, който се свързва с repo-то.

### Render (най-лесно, безплатно)

1. Качи кода в GitHub:
   ```powershell
   git init
   git add .
   git commit -m "Добрич Събития — първа версия"
   git branch -M main
   git remote add origin https://github.com/<потребител>/<repo>.git
   git push -u origin main
   ```
2. Влез в <https://render.com> → **New** → **Blueprint** → избери repo-то.
   Render сам разчита `render.yaml` и пуска приложението.
3. След deploy получаваш адрес от вида `https://dobrich-events.onrender.com`.

> Безплатният план на Render заспива след ~15 мин неактивност; първото
> отваряне след това отнема ~30 сек.

### Railway

1. <https://railway.app> → **New Project** → **Deploy from GitHub repo**.
2. Railway разпознава Python-а и ползва `Procfile`-а автоматично.

### Fly.io

```powershell
fly launch      # първи път (създава app по fly.toml)
fly deploy      # следващи пускания
```

### Docker (локално или където и да е)

```powershell
docker build -t dobrich-events .
docker run -p 8000:8000 dobrich-events
```

Отвори <http://127.0.0.1:8000>.

### CI

`.github/workflows/ci.yml` пуска smoke тест на API-а при всеки push/PR в GitHub
Actions — безплатно за публични repo-та.

### Ако все пак искаш само GitHub Pages

Възможно е, но само ако frontend-ът се отдели от backend-а и данните се
генерират предварително в статичен JSON (напр. GitHub Action, който пише
`static/events.json`). Тогава Pages сервира само `static/`. Кажи, ако искаш и
този вариант — ще го направя.

