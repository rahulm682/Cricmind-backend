#!/usr/bin/env bash
# Container entrypoint. Dependencies are installed and static files collected at BUILD time
# (see Dockerfile), so startup is fast.
set -o errexit -o nounset -o pipefail

# Set RUN_MIGRATIONS=0 if you run migrations as a separate release step (needed when >1 instance).
if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  python manage.py migrate --noinput
fi

# (Re)apply the read-only grants for the AI agent role; migrations that recreate views drop them.
if [ -n "${AGENT_DB_PASSWORD:-}" ]; then
  python manage.py setup_agent_role || echo "WARNING: setup_agent_role failed; check AGENT_DATABASE_URL / DB permissions" >&2
fi

# Non-Docker platforms that skipped the image build step
[ -d staticfiles ] || python manage.py collectstatic --noinput

exec gunicorn config.wsgi:application -c gunicorn.conf.py
