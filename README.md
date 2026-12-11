# Добрич Събития

Приложение, което събира събития от местните Facebook групи за Добрич,
индексира ги и ги показва подредени — по дата, категория, място и цена.

> **Статус:** работи с **плейсхолдър данни** в SQLite. Реалното извличане от
> Facebook ще бъде добавено по-късно (виж `app/facebook_source.py`).

## Стартиране

```powershell
# 1. Инсталирай зависимостите (веднъж)
& '.venv\Scripts\python.exe' -m pip install -r requirements.txt

# 2. Създай първи администратор (веднъж)
& '.venv\Scripts\python.exe' -m app.admin_cli create-admin admin@dobrich.bg моятапарола

# 3. Пусни сървъра
& '.venv\Scripts\python.exe' main.py
```

Отвори <http://127.0.0.1:8000>. Вход: <http://127.0.0.1:8000/login>.
Админ табло: <http://127.0.0.1:8000/admin>.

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
| `app/db.py` | SQLite: потребители, сесии, събития, тикети. |
| `app/auth.py` | Пароли (scrypt), сесийни бисквитки, Google OAuth. |
| `app/admin_cli.py` | CLI за даване/отнемане на админ права. |
| `app/placeholder_data.py` | Примерните 15 събития (датите се смятат спрямо днес). |
| `app/facebook_source.py` | Stub за бъдещото извличане от Facebook. |
| `static/` | Frontend: HTML + CSS + vanilla JS (без build стъпка). |
| `static/submit.html` | Страница „Предложи събитие“ (заявки от потребители). |
| `Dockerfile`, `Procfile`, `render.yaml`, `fly.toml` | Готови конфигурации за хостинг. |

## Акаунти и права

- **Всеки** може да се регистрира само с **имейл и парола** (без име).
- Регистрираният акаунт **не може** да публикува събития директно — но може да
  **подаде заявка** (тикет) на `/submit`.
- **Само администратори** имат достъп до `/admin`, могат да създават, редактират
  и трият събития, да одобряват заявки и да дават админ права.

### Тикет система (заявки за събития)

1. Потребител влиза и отваря **`/submit`** (или „Предложи събитие“ в хедъра).
2. Попълва данните и изпраща заявката → статус **чака преглед**.
3. Админ отваря `/admin` → таб **Заявки** (с брояч на чакащите).
4. Избира едно от:
   - **Одобри и публикувай** — заявката става публично събитие веднага;
   - **Редактирай** — коригира данните и запазва; запазването **одобрява и
     публикува** събитието с редакциите;
   - **Откажи** — с незадължителна причина, която потребителят вижда.
5. Потребителят вижда статуса и бележката в „Моите заявки“ на `/submit`.

### Първи администратор

```powershell
& '.venv\Scripts\python.exe' -m app.admin_cli create-admin admin@dobrich.bg моятапарола
```

Други команди:

```powershell
& '.venv\Scripts\python.exe' -m app.admin_cli list
& '.venv\Scripts\python.exe' -m app.admin_cli grant  ime@primer.bg
& '.venv\Scripts\python.exe' -m app.admin_cli revoke ime@primer.bg
```

След това влез на <http://127.0.0.1:8000/login> и отвори `/admin`.

### Вход с Google (по избор)

1. Копирай `.env.example` като `.env` (файлът се зарежда автоматично при старт).
2. В <https://console.cloud.google.com/apis/credentials> създай **OAuth client ID**
   (Web application) и добави **Authorized redirect URIs**:
   - локално: `http://127.0.0.1:8000/auth/google/callback`
   - на хостинг: `https://ТВОЯ-ДОМЕЙН/auth/google/callback`
3. Попълни в `.env`:
   ```
   GOOGLE_CLIENT_ID=....apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-...
   ```
4. Рестартирай сървъра.

Redirect URI-ът се взима **автоматично** от заявката, така че не е нужно да
задаваш `GOOGLE_REDIRECT_URI` — освен ако си зад прокси и имаш проблеми.

Без тези стойности бутонът „Продължи с Google“ остава видим, но показва
съобщение, че входът още не е конфигуриран.

> Google акаунтите се създават автоматично при първи вход и **също не са
> администратори** — права се дават през `/admin` или през CLI-я.

> **На Render:** добави `GOOGLE_CLIENT_ID` и `GOOGLE_CLIENT_SECRET` в
> Dashboard → Environment. Не е нужно да пипаш `GOOGLE_REDIRECT_URI`.

## API

| Метод | Път | Описание |
| --- | --- | --- |
| `GET` | `/api/events` | Списък събития с търсене и филтри. |
| `GET` | `/api/events/{id}` | Детайли за едно събитие. |
| `GET` | `/api/categories` | Категории с брой събития. |
| `GET` | `/api/stats` | Обобщение (предстоящи, тази седмица, следващо). |
| `GET` | `/api/health` | Проверка на състоянието. |
| `GET` | `/api/auth/me` | Текущ потребител (401 ако няма сесия). |
| `POST` | `/api/auth/register` | Регистрация с имейл + парола. |
| `POST` | `/api/auth/login` | Вход с имейл/потребителско име + парола. |
| `POST` | `/api/auth/logout` | Изход. |
| `GET` | `/auth/google` | Стартира Google OAuth. |
| `GET` | `/auth/google/callback` | Връщане от Google. |
| `POST` | `/api/tickets` | **Потребител:** подава заявка за събитие. |
| `GET` | `/api/tickets/mine` | **Потребител:** собствени заявки. |
| `GET` | `/api/tickets/{id}` | Детайли (собственик или админ). |
| `GET` | `/api/admin/tickets` | **Админ:** заявки (`?status=pending`). |
| `GET` | `/api/admin/tickets/stats` | **Админ:** брой по статус. |
| `PUT` | `/api/admin/tickets/{id}` | **Админ:** редакция преди одобрение. |
| `POST` | `/api/admin/tickets/{id}/approve` | **Админ:** одобри → публикува. |
| `POST` | `/api/admin/tickets/{id}/reject` | **Админ:** откажи (с бележка). |
| `DELETE` | `/api/admin/tickets/{id}` | **Админ:** изтрий заявка. |
| `GET` | `/api/admin/events` | **Админ:** всички събития. |
| `POST` | `/api/admin/events` | **Админ:** ново събитие. |
| `PUT` | `/api/admin/events/{id}` | **Админ:** редакция. |
| `DELETE` | `/api/admin/events/{id}` | **Админ:** изтриване. |
| `GET` | `/api/admin/users` | **Админ:** списък потребители. |
| `POST` | `/api/admin/users/{id}/admin` | **Админ:** дай права. |
| `DELETE` | `/api/admin/users/{id}/admin` | **Админ:** отнеми права. |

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

> **Важно за хостинг:** SQLite файлът (`data/app.db`) не се запазва при
> рестарт на безплатния план. За трайни данни добави Render Disk (или
> премини към Postgres). За демо е достатъчно — при старт се seed-ват
> плейсхолдър събитията.

> **Първи админ на хостинг:** след deploy отвори Render Shell и пусни
> `python -m app.admin_cli create-admin твоя@имейл парола`. Или задай
> `ADMIN_EMAIL` / `ADMIN_PASSWORD` като env променливи (виж по-долу).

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

