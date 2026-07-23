# Развёртывание AgroBovis в Docker

Универсальный Docker-конфиг: подходит для любого VPS/облака (Render, Railway, Fly.io,
собственный сервер). Локальная разработка на SQLite **не меняется** — Postgres
включается только когда заданы переменные окружения `POSTGRES_*`.

## Что добавлено
- `Dockerfile` — образ на `python:3.11-slim` + Gunicorn.
- `entrypoint.sh` — ждёт Postgres, делает `migrate`, `collectstatic`, опц. суперюзера, старт.
- `docker-compose.yml` — сервисы `web` (Django) + `db` (Postgres 16), volume для медиа.
- `.dockerignore`, `.env.example`, `requirements.txt` (gunicorn, psycopg2-binary, whitenoise).
- `config/settings.py` — условный Postgres, `ALLOWED_HOSTS` и `SECRET_KEY` из env,
  раздача статики через whitenoise.

## Локальная разработка (без Docker)
Как и раньше:
```
.\venv\Scripts\python.exe manage.py runserver
```
SQLite, `DEBUG=True`.

## Запуск в Docker (боевое тестирование)
1. Создайте `.env` из примера и задайте `DJANGO_SECRET_KEY` и пароли:
   ```
   cp .env.example .env
   ```
2. Поднимите стек:
   ```
   docker compose up -d --build
   ```
3. Откройте http://localhost:8000/ , админка — http://localhost:8000/admin/
   (войдите под суперюзера из `DJANGO_SUPERUSER_*` из `.env`).

Остановить: `docker compose down`. Удалить БД и медиа: `docker compose down -v`.

## Деплой на внешний хост
- Загрузите репозиторий на сервер / подключите к платформе.
- Пробросьте порт `8000` (или поставьте обратный прокси/nginx + SSL перед ним).
- Задайте переменные окружения (те же, что в `.env`).
- Важно: `DEBUG=False`, надёжный `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` со своим доменом.

## Примечания
- Медиа-файлы (`/media/`, фото/видео отчётов) хранятся в volume `media_data` — не теряются.
- Для внешнего облачного хранилища медиа замените `MEDIA_ROOT`/`DEFAULT_FILE_STORAGE`.
- Перед продом рекомендуется вынести `SECRET_KEY` в секреты платформы, а не в `.env` в репозитории.
