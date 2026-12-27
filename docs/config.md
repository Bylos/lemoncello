# Configurating Lemoncello environment variables

All runtime configuration lives in the env file: `/etc/lemoncello.env` for the
LXC/manual installs, `lemoncello.env` next to `compose.yaml` for Docker, `./.env`
in development (annotated template: [.env.example](.env.example)). After editing
it, restart the services (`systemctl restart lemoncello-api lemoncello-worker`,
or `docker compose up -d` again).

This page provides a detailed list of all configuration variables which can be 
set / adjusted in the .envf file.

## Basic server configuration

| Variable | Purpose | Example |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+psycopg://lemoncello:lemoncello@localhost:5432/lemoncello` |
| `REDIS_URL` | Redis broker of the Celery conversion worker | `redis://localhost:6379/0` |
| `DATA_DIR` | Score storage: original uploads + derived files (a regenerable cache) | `/data` |
| `BASE_URL` | Public origin of the instance as seen from the browser — builds the OIDC redirect URI (next section) | `https://scores.example.com` |
| `FRONTEND_URL` | SPA origin of the post-SSO-callback redirect; in production, same origin as `BASE_URL` | `https://scores.example.com` |
| `JWT_SECRET` | Secret signing the session JWTs — generate with `openssl rand -hex 32` | `change-me-in-production` |
| `JWT_EXPIRE_MINUTES` | Session JWT lifetime, in minutes | `1440` |
| `MAX_UPLOAD_BYTES` | Upload size limit, in bytes | `104857600` (100 MB) |
| `MSCORE_PATH` | MuseScore 4 executable, run as a subprocess by the conversion worker | `/usr/local/bin/mscore4.AppImage` |
| `CONVERSION_TIMEOUT_SECONDS` | Timeout of a MuseScore conversion run, in seconds | `600` |
| `PDFTOPPM_PATH` | `pdftoppm` (poppler-utils) — legacy: only checked by `lemoncello doctor` since automatic thumbnails were removed | `pdftoppm` |
| `MAX_THUMBNAIL_BYTES` | Size limit of custom score thumbnails (file upload or URL fetch), in bytes | `10485760` |
| `THUMBNAIL_URL_TIMEOUT_SECONDS` | Timeout when fetching a custom thumbnail from a URL, in seconds | `15` |
| `SOUNDFONTS_DIR` | Directory of `.sf2`/`.sf3` soundfonts served to the notation player (alphaSynth) | `/opt/lemoncello/soundfonts` |

## OIDC single sign-on (SSO)

| Variable | Purpose | Example |
|---|---|---|
| `OIDC_HOST` | Base URL of the OIDC server | https://auth.example.com |
| `OIDC_ISSUER` | Exact issuer advertised by the IdP | https://auth.example.com/application/o/lemoncello/ |
| `OIDC_CLIENT_ID` | Client ID as given by the issuer | |
| `OIDC_CLIENT_SECRET` | Client secret as given by the issuer | |
| `OIDC_REDIRECT_URI` | URI to enter in the issuer | defaults to {BASE_URL}/auth/oidc/callback |
| `OIDC_NAME` | SSO display name on the login page | defaults to SSO |
| `HIDE_LOCAL_LOGIN` | OIDC-only mode (login form hidden) | defaults to false |

## MusicBrainz metadata enrichment

| Variable | Purpose | Example |
|---|---|---|
| `MUSICBRAINZ_BASE_URL` | MusicBrainz WS/2 endpoint used by metadata enrichment | `https://musicbrainz.org/ws/2` |
| `MUSICBRAINZ_USER_AGENT` | Contactable User-Agent sent to MusicBrainz (default: app version + project URL) — set your own contact on a public instance | `Lemoncello/1.4.0 ( https://github.com/Bylos/lemoncello )` |
| `MUSICBRAINZ_CACHE_TTL_SECONDS` | In-memory cache TTL of MusicBrainz responses (repeat previews/applies don't re-hit the rate-limited API); 0 disables | `3600` |
| `MUSICBRAINZ_MAX_ATTEMPTS` | Total attempts (initial + retries) when MusicBrainz answers 503 (load shedding), with capped backoff honoring `Retry-After` | `5` |
| `COVERARTARCHIVE_BASE_URL` | Cover Art Archive endpoint for the canonical release-group cover proposed by metadata enrichment (recordings) | `https://coverartarchive.org` |