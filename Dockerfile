# syntax=docker/dockerfile:1
# Lemoncello — Docker Compose channel (M9, channel 3). ONE image for every service:
# api / worker / web differ only by their command (compose.yaml).
#
# Multi-stage: the wheel and the SPA are built in builder stages; the runtime stage
# installs only system packages + the built artifacts. MuseScore 4, the Leland fonts
# and the soundfont are downloaded at BUILD time (pinned) — nothing is downloaded at
# container startup. MuseScore always runs as a subprocess, never linked (GPL).
#
# Build:  docker build -t ghcr.io/bylos/lemoncello:latest .
# Run:    see compose.yaml / docs/install-docker.md

ARG MSCORE_VERSION=4.7.7

# ------------------------------------------------------------------ stage: wheel
FROM python:3.14-slim-trixie AS wheel
WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY backend/lemoncello backend/lemoncello
COPY migrations migrations
# pip's own PEP 517 builder (installs hatchling in an isolated env) — no extra tool.
RUN pip wheel --no-deps --no-cache-dir -w /wheels .

# ------------------------------------------------------------------ stage: SPA
FROM node:22-trixie-slim AS spa
WORKDIR /build
# The SPA build context contains only frontend/ (no pyproject.toml): the app
# version is passed as a build arg (workflows read it from pyproject.toml, the
# single source of truth) and read by vite.config.ts as VITE_APP_VERSION.
ARG LEMONCELLO_VERSION=0.0.0
ENV LEMONCELLO_VERSION=${LEMONCELLO_VERSION}
COPY frontend/ ./
RUN npm install --global pnpm@10 \
 && pnpm install --frozen-lockfile \
 && pnpm build

# ------------------------------------------------------------------ stage: postgres
# The stock postgres image ships NO contrib modules, but the M1 migration runs
# CREATE EXTENSION citext (the same reason install.sh installs postgresql-contrib
# on the LXC channel) — without it `lemoncello migrate` fails and the api container
# never becomes healthy. Published as ghcr.io/bylos/lemoncello-postgres.
# The -trixie variant is pinned (Debian 13 = the reference distribution of this
# channel). Package name: the PGDG repo calls it postgresql-contrib-16
# (postgresql-16-contrib is the distro naming and does not exist there —
# "Unable to locate package"), same as install.sh's postgresql-contrib-16.
# NOTE: this stage must NOT be last — the default build target is the app image.
FROM postgres:16-trixie AS postgres
RUN apt-get update \
 && { apt-get install -y --no-install-recommends postgresql-contrib-16 \
      || apt-get install -y --no-install-recommends postgresql-16-contrib \
      || apt-get install -y --no-install-recommends postgresql-contrib; } \
 && rm -rf /var/lib/apt/lists/*

# ------------------------------------------------------------------ stage: runtime
# LAST stage on purpose: `docker build` without --target must produce the app image.
FROM python:3.14-slim-trixie AS runtime
ARG MSCORE_VERSION=4.7.7
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/lemoncello/venv/bin:$PATH

# System packages: runtime libs of the app (libmagic, poppler's pdftoppm), xvfb +
# xauth (xvfb-run needs it), the MuseScore AppImage runtime libraries (same list as
# scripts/install.sh, with the trixie t64 renames as first choice), fontconfig +
# nginx for the web service. No FUSE package on purpose: containers have no
# /dev/fuse, so the AppImage runs --appimage-extract-and-run (no libfuse needed).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl poppler-utils xvfb xauth fontconfig nginx \
      libgl1 libegl1 libopengl0 libnss3 libatomic1 libxkbcommon0 libdbus-1-3 \
 && { apt-get install -y --no-install-recommends libmagic1t64 \
      || apt-get install -y --no-install-recommends libmagic1; } \
 && { apt-get install -y --no-install-recommends libasound2t64 \
      || apt-get install -y --no-install-recommends libasound2; } \
 && { apt-get install -y --no-install-recommends libglib2.0-0t64 \
      || apt-get install -y --no-install-recommends libglib2.0-0; } \
 && { apt-get install -y --no-install-recommends libpipewire-0.3-0t64 \
      || apt-get install -y --no-install-recommends libpipewire-0.3-0; } \
 && rm -rf /var/lib/apt/lists/*

# MuseScore Studio 4, official AppImage, version pinned (same URL as install.sh).
# Its version is recorded as generator_version on every derived file. Without
# /dev/fuse (the default in containers) the app runs it with
# --appimage-extract-and-run, so no FUSE device is needed.
RUN curl -fL --retry 3 -o /usr/local/bin/mscore4.AppImage \
      "https://github.com/musescore/MuseScore/releases/download/v${MSCORE_VERSION}/MuseScore-Studio-${MSCORE_VERSION}.261109195-x86_64.AppImage" \
 && chmod 755 /usr/local/bin/mscore4.AppImage

# Leland engraving fonts (OFL, official MuseScore repo, pinned to MSCORE_VERSION).
RUN mkdir -p /usr/share/fonts/opentype/leland \
 && curl -fL --retry 3 -o /usr/share/fonts/opentype/leland/Leland.otf \
      "https://raw.githubusercontent.com/musescore/MuseScore/v${MSCORE_VERSION}/fonts/leland/Leland.otf" \
 && curl -fL --retry 3 -o /usr/share/fonts/opentype/leland/LelandText.otf \
      "https://raw.githubusercontent.com/musescore/MuseScore/v${MSCORE_VERSION}/fonts/leland/LelandText.otf" \
 && fc-cache -f

# GeneralUser GS soundfont (License v2.0, official repo) — a deployment asset baked
# at build time; the player stays silent without it.
RUN mkdir -p /opt/lemoncello/soundfonts \
 && curl -fL --retry 3 -o /opt/lemoncello/soundfonts/GeneralUser-GS.sf2 \
      "https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/main/GeneralUser-GS.sf2"

# The application itself: dedicated venv + the wheel (migrations ship inside it).
RUN python -m venv /opt/lemoncello/venv
COPY --from=wheel /wheels/*.whl /tmp/
RUN /opt/lemoncello/venv/bin/pip install --quiet /tmp/lemoncello-*.whl \
 && rm -f /tmp/lemoncello-*.whl

# The web UI (SPA build from the release pipeline).
COPY --from=spa /build/dist /opt/lemoncello/frontend

# Service user + data dir (bind-mounted from ./data by compose).
RUN useradd --system --home /opt/lemoncello --shell /usr/sbin/nologin lemoncello \
 && mkdir -p /data \
 && chown lemoncello:lemoncello /data /opt/lemoncello/soundfonts

COPY scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 755 /usr/local/bin/docker-entrypoint.sh

# nginx site: SPA on :8080, REST API proxied to the `api` service on the same origin
# (same rules as the LXC install: browser navigations get the SPA shell, XHR the API).
COPY scripts/docker-nginx-site.conf /etc/nginx/sites-available/lemoncello
RUN ln -sf /etc/nginx/sites-available/lemoncello /etc/nginx/sites-enabled/lemoncello \
 && rm -f /etc/nginx/sites-enabled/default \
 && nginx -t

# Default config baked in — mount ./lemoncello.env at /etc/lemoncello.env to override
# it (config.py reads /etc/lemoncello.env when no ./.env exists; real env vars win).
# JWT_SECRET must be changed: lemoncello doctor flags the default.
RUN printf '%s\n' \
      'DATABASE_URL=postgresql+psycopg://lemoncello:lemoncello@postgres:5432/lemoncello' \
      'REDIS_URL=redis://redis:6379/0' \
      'DATA_DIR=/data' \
      'BASE_URL=http://localhost:8080' \
      'FRONTEND_URL=http://localhost:8080' \
      'JWT_SECRET=change-me-generate-a-long-random-secret' \
      'MSCORE_PATH=/usr/local/bin/mscore4.AppImage' \
      'SOUNDFONTS_DIR=/opt/lemoncello/soundfonts' \
      > /etc/lemoncello.env \
 && chown root:lemoncello /etc/lemoncello.env \
 && chmod 640 /etc/lemoncello.env

WORKDIR /opt/lemoncello
EXPOSE 8000 8080
USER lemoncello
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
# The API serves plain HTTP; compose only exposes the web (nginx) port. No TLS, no
# embedded reverse proxy — the public edge stays with the user's own proxy.
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
