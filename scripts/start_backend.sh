#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")/.."
export PYTHONUNBUFFERED=1

python backend/manage.py migrate --noinput
# Django's database cache backs login throttling; this is safe to repeat.
python backend/manage.py createcachetable
python backend/manage.py collectstatic --noinput
python backend/manage.py ensure_owner

exec gunicorn --chdir backend --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-1}" --threads "${GUNICORN_THREADS:-2}" \
  --timeout "${GUNICORN_TIMEOUT:-120}" --access-logfile - --error-logfile - config.wsgi:application
