#!/usr/bin/env bash
# Entrypoint of the ghcr.io/bylos/lemoncello image (M9 channel 3).
#
# App commands (serve/worker/migrate/...) apply the Alembic migrations first —
# idempotent and fast when up to date, so `docker compose up` on a fresh volume
# migrates the database automatically. The web command (nginx) skips them.
# All operational logic lives in the `lemoncello` CLI from the wheel.

set -euo pipefail

LEMONCELLO=/opt/lemoncello/venv/bin/lemoncello

case "${1:-}" in
  # App commands are subcommands of the `lemoncello` CLI: migrate first, then exec
  # `lemoncello <command>`.
  serve|worker|migrate|init-db|rescan|doctor)
    # Compose starts the api/worker as root (user: "0:0") so this entrypoint can make
    # the bind-mounted /data writable by the app user, then drops privileges back to
    # `lemoncello` (the image's default USER) via setpriv (util-linux, in the base
    # image) and re-execs itself — the second pass runs as lemoncello.
    if [ "$(id -u)" = "0" ]; then
      chown -R lemoncello:lemoncello /data 2>/dev/null || true
      exec setpriv --reuid lemoncello --regid lemoncello --init-groups \
        /usr/local/bin/docker-entrypoint.sh "$@"
    fi
    "$LEMONCELLO" migrate
    exec "$LEMONCELLO" "$@"
    ;;
  # Anything else (e.g. the web service's `nginx -g "daemon off;"`, which needs root
  # for /var/log/nginx) is exec'd as-is.
  *)
    exec "$@"
    ;;
esac
