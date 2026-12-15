#!/usr/bin/env bash
# End-to-end test of the Docker Compose channel (M9): compose up -> green /health ->
# register -> create a library -> upload a real .mscz -> conversion OK (worker) ->
# the derived MusicXML is downloadable.
#
# Usage (repository root, docker + docker compose available):
#   scripts/test-compose.sh [image]     # default: ghcr.io/bylos/lemoncello:latest
#
# Used by .github/workflows/docker.yml on every push/PR/tag; also runnable by hand.

set -euo pipefail

IMAGE="${1:-${LEMONCELLO_IMAGE:-ghcr.io/bylos/lemoncello:latest}}"
PORT="${WEB_PORT:-8080}"
BASE="${BASE:-http://127.0.0.1:$PORT}"
PROJECT="lemoncello-e2e-$$"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FIXTURE="$REPO_ROOT/backend/tests/fixtures/real.mscz"
EMAIL="e2e-$PROJECT@example.com"
PASSWORD="e2e-password-123"

log() { printf '[compose-e2e] %s\n' "$*" >&2; }
die() { printf '[compose-e2e] ERROR: %s\n' "$*" >&2; exit 1; }

cd "$REPO_ROOT"
[ -f "$FIXTURE" ] || die "fixture not found: $FIXTURE"
command -v docker >/dev/null || die "docker not found"

CREATED_ENV=0
cleanup() {
  rc=$?
  if [ "$rc" -ne 0 ]; then
    # Surface the container logs in the CI step log on failure (the step name is
    # otherwise the only signal — job logs need admin rights to download).
    log "--- docker compose ps ---"
    docker compose -p "$PROJECT" ps -a >&2 || true
    log "--- docker compose logs (tail 80) ---"
    docker compose -p "$PROJECT" logs --tail 80 >&2 || true
  fi
  [ "$CREATED_ENV" -eq 1 ] && rm -f lemoncello.env
  docker compose -p "$PROJECT" down --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

json() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }

log "image: $IMAGE — docker compose up (project $PROJECT)"
# lemoncello.env is required by compose.yaml: generate a throwaway one for the test
# (the mounted file replaces the image's baked /etc/lemoncello.env entirely, so it
# must carry the full configuration — start from the example and set a fresh secret).
if [ ! -f lemoncello.env ]; then
  secret="$(openssl rand -hex 32 2>/dev/null || python3 -c 'import secrets; print(secrets.token_hex(32))')"
  sed "s/^JWT_SECRET=.*/JWT_SECRET=$secret/" lemoncello.env.example > lemoncello.env
  CREATED_ENV=1
fi
# The postgres service uses the companion image (stock postgres:16 + contrib/citext),
# derived from the main image name: ghcr.io/bylos/lemoncello:TAG -> ghcr.io/bylos/lemoncello-postgres:TAG.
PG_IMAGE="${LEMONCELLO_POSTGRES_IMAGE:-${IMAGE/lemoncello:/lemoncello-postgres:}}"
LEMONCELLO_IMAGE="$IMAGE" LEMONCELLO_POSTGRES_IMAGE="$PG_IMAGE" WEB_PORT="$PORT" \
  docker compose -p "$PROJECT" up -d --wait \
  || die "docker compose up --wait failed (services did not become healthy)"

log "waiting for a green /health on $BASE/health"
for i in $(seq 1 30); do
  if curl -fsS --max-time 3 "$BASE/health" 2>/dev/null; then
    printf '\n'; break
  fi
  [ "$i" -eq 30 ] && die "/health did not answer on $BASE/health"
  sleep 2
done

log "register the first (admin) account"
curl -fsS -X POST "$BASE/auth/register" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\",\"display_name\":\"E2E\"}" >/dev/null
TOKEN="$(curl -fsS -X POST "$BASE/auth/login" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" | json "['access_token']")"
AUTH="Authorization: Bearer $TOKEN"

log "create a library"
LIB="$(curl -fsS -X POST "$BASE/libraries" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"name":"e2e"}' | json "['id']")"

log "upload $FIXTURE (.mscz — goes through the conversion worker)"
SCORE="$(curl -fsS -X POST "$BASE/libraries/$LIB/scores/upload" -H "$AUTH" \
  -F "file=@$FIXTURE" -F 'title=e2e score' | json "['id']")"

log "waiting for the conversion to reach 'ready' (score $SCORE)"
STATUS=""
for i in $(seq 1 120); do
  STATUS="$(curl -fsS "$BASE/libraries/$LIB/scores" -H "$AUTH" \
    | json "['items'][0]['status']")"
  [ "$STATUS" = ready ] && break
  [ "$STATUS" = failed ] && die "conversion failed — see: docker compose -p $PROJECT logs worker"
  sleep 2
done
[ "$STATUS" = ready ] || die "score did not reach 'ready' within 240s (status: $STATUS)"

log "checking the derived MusicXML is downloadable"
curl -fsS "$BASE/scores/$SCORE/download-options" -H "$AUTH" | grep -q musicxml \
  || die "no musicxml in the download options"

log "PASS — $BASE/health green, .mscz uploaded and converted to ready, .mxl downloadable"
