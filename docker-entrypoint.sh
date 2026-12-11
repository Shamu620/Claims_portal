#!/bin/sh
# Prepares the shared database cache table (idempotent), then runs the command
# (gunicorn by default; `python manage.py db_worker` for the worker, etc.).
set -e
cd /app/EBIL_CLAIMS
if [ -z "$REDIS_URL" ] && [ "${SKIP_CACHE_TABLE:-0}" != "1" ]; then
  python manage.py createcachetable || echo "createcachetable failed (is the database reachable?)" >&2
fi
if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  python manage.py migrate --noinput
fi
exec "$@"
