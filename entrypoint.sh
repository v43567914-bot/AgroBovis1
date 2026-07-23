#!/usr/bin/env sh
set -e

# Ждём готовности PostgreSQL (если используется), затем миграции и старт.
if [ -n "$POSTGRES_DB" ]; then
  echo "Waiting for PostgreSQL at $POSTGRES_HOST:$POSTGRES_PORT ..."
  until python - <<'PY'
import socket, os, sys
host, port = os.environ.get('POSTGRES_HOST','db'), int(os.environ.get('POSTGRES_PORT','5432'))
try:
    with socket.create_connection((host, port), timeout=2):
        sys.exit(0)
except OSError:
    sys.exit(1)
PY
  do
    echo "Postgres ещё не готов — ждём..."
    sleep 1
  done
  echo "Postgres доступен."
fi

python manage.py migrate --noinput

# Очищаем просроченные сессии и старые данные,
# чтобы БД (особенно SQLite в локальном режиме) не раздувалась.
python manage.py clearsessions || true
python manage.py cleanup || true

# Собираем статику (повторно, на случай если при сборке не хватило env)
python manage.py collectstatic --noinput || true

# Опционально: создать суперпользователя из env (только если заданы логин/пароль)
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py createsuperuser --noinput || true
fi

exec gunicorn config.wsgi:application \
  --bind 0.0.0.0:8000 \
  --workers "${GUNICORN_WORKERS:-3}" \
  --timeout 120 \
  --access-logfile - \
  --error-logfile -
