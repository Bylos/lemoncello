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
