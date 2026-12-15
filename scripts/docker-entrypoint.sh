#!/usr/bin/env bash
# Entrypoint of the ghcr.io/bylos/lemoncello image (M9 channel 3).
#
# App commands (serve/worker/migrate/...) apply the Alembic migrations first —
# idempotent and fast when up to date, so `docker compose up` on a fresh volume
# migrates the database automatically. The web command (nginx) skips them.
# All operational logic lives in the `lemoncello` CLI from the wheel.

set -euo pipefail

LEMONCELLO=/opt/lemoncello/venv/bin/lemoncello

# Compose starts the api/worker as root (user: "0:0") so this entrypoint can make the
# bind-mounted /data writable by the app user, then drops privileges back to
# `lemoncello` (the image's default USER) via setpriv (util-linux, in the base image).
if [ "$(id -u)" = "0" ]; then
  chown -R lemoncello:lemoncello /data 2>/dev/null || true
  exec setpriv --reuid lemoncello --regid lemoncello --init-groups \
    /usr/local/bin/docker-entrypoint.sh "$@"
fi

case "${1:-}" in
  # App commands are subcommands of the `lemoncello` CLI: migrate first, then exec
  # `lemoncello <command>`. Anything else (e.g. the web service's `nginx -g ...`) is
  # exec'd as-is.
  serve|worker|migrate|init-db|rescan|doctor)
    "$LEMONCELLO" migrate
    exec "$LEMONCELLO" "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
