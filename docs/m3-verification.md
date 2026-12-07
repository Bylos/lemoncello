# M3 verification guide

M3 (notation player) is implemented and validated. This document describes what M3
delivers and how to verify it yourself: automated tests, the API (Swagger UI), and the
React UI in a browser.

## What M3 delivers

### Backend (`backend/lemoncello/`)

- **New table `playback_settings`** (Alembic migration `f8d2444dd313`, applies on the M2
  database via `alembic upgrade head`): composite PK `(score_id, user_id)`, JSONB
  `settings` — one row per user per score (mixer mute/solo/volume per track, tempo, zoom).
- **`GET /scores/{id}/player`** (any member): routing info for the player page —
  `playable` is true only when the score is `ready` **and** has a derived
  `musicxml` (`.mxl`) file; `source_format`, `musicxml_file_id`, `duration_seconds`.
  A PDF score can therefore never be routed to the notation player.
- **`GET /scores/{id}/playback-settings`** / **`PUT /scores/{id}/playback-settings`**
  (any member, incl. guest): read/upsert the caller's own settings. Validation:
  tempo 0.25–4, zoom 0.25–4, volume 0–2, mute/solo booleans (422 otherwise). Settings
  are isolated per user; rows are cascade-deleted with the score or the user.
- **`GET /soundfonts`** (authenticated): lists the detected soundfonts
  (`SOUNDFONTS_DIR` directory of `.sf2`/`.sf3`, or the single `SOUNDFONT_PATH` file),
  with `is_default` on the first one.
- **`GET /soundfont`** / **`GET /soundfonts/{name}`**: serve the default soundfont /
  a named one for alphaSynth in the browser. Names must match a detected file
  exactly, so path traversal is impossible (404 otherwise). 404 with a readable
  message when nothing is configured — soundfonts are deployment assets, not shipped.
- **`PATCH /auth/me`**: merges per-user preferences (`users.preferences` JSONB) —
  used to remember the selected soundfont (`{"preferences": {"soundfont": "…"}}`).
- **Settings** (`.env`): `SOUNDFONT_PATH` (single file) or `SOUNDFONTS_DIR`
  (directory), e.g. `~/.local/share/soundfonts` filled with a downloaded
  General User GS `.sf2` or the `MS Basic.sf3` extracted from the AppImage.

### Frontend (`frontend/`)

- New dependency `@coderline/alphatab` (MIT). Vite bundles the alphaSynth WASM worker
  natively (`new Worker(new URL(...))` pattern — visible as a separate chunk in
  `pnpm build` output).
- **Player page** at route `/scores/:id/play` (`src/pages/Player.tsx`):
  - fetches `/scores/{id}/player`; if the score is not playable (PDF, pending,
    failed, no `.mxl`) it shows an explicit message + link back — never a blank screen
  - fetches the `.mxl` and the soundfont **with the Bearer token** (blob URLs, same
    pattern as thumbnails) → `api.load(...)` + `api.loadSoundFont(...)`
  - alphaTab settings: player enabled, animated beat cursor, element highlighting,
    auto-scroll (`scrollMode: OffScreen`) inside the score container, lazy loading
  - **transport bar**: play/pause, stop, seek slider with time display, tempo slider
    (`api.playbackSpeed`), zoom slider
  - **mixer**: one row per alphaTab track — mute / solo / volume
  - **persistence**: settings are loaded on mount and saved (debounced 500 ms) via
    `PUT /scores/{id}/playback-settings`; a page reload restores them
  - **soundfont picker**: dropdown in the transport bar listing `GET /soundfonts`;
    the choice is persisted per user (`PATCH /auth/me`) and hot-swapped in alphaSynth
    without reloading the score
- Score cards (grid and list) link the title to `/scores/{id}/play` when the score is
  `ready` with a derived `musicxml` file.

### Tests

- `backend/tests/test_player.py`: 23 tests — player routing (ready `.mscz` playable,
  pending not, PDF never playable, 403 non-member, 404 unknown), playback-settings
  CRUD + per-user isolation + guest write + 403/401/404 + 422 parametrized invalid
  payloads + cascade on score delete, `/soundfont` 401/404/200 (file served via
  monkeypatched `SOUNDFONT_PATH`, guest allowed).
- `backend/tests/test_soundfonts.py`: 11 tests — `/soundfonts` listing (empty,
  `.sf2`/`.sf3` detection, sorted, default flag, single-file mode), `/soundfont`
  default from dir, `/soundfonts/{name}` serving, unknown name 404, path-traversal
  404, 401 unauthenticated, `PATCH /auth/me` preferences merge + per-user isolation.

## Environment prerequisites (dev machine)

Everything from `docs/m2-verification.md`, plus:

- One or more soundfont files for audio playback (no sudo required):
  ```bash
  mkdir -p ~/.local/share/soundfonts
  wget -O ~/.local/share/soundfonts/GeneralUserGS.sf2 \
    https://schristiancollins.com/soundfonts/GeneralUserGS.sf2
  # .env — a directory of .sf2/.sf3 (player offers a picker), or a single file:
  SOUNDFONTS_DIR=/home/<username>/.local/share/soundfonts
  # SOUNDFONT_PATH=/home/<username>/.local/share/soundfonts/GeneralUserGS.sf2
  ```
  Without any soundfont configured the player renders the score but stays silent
  (the page shows a warning banner). Note: alphaSynth only plays embedded mono
  samples — MuseScore SF3 files (MS Basic / MuseScore General) are silent with it
  (console: "sample type 18/20 is not supported"); use a mono SF2 like GeneralUser GS.

## Verification commands

Commands are labelled by terminal. **All terminals are WSL terminals** opened at the
repository root.

- **Terminal 1** — long-running API server
- **Terminal 2** — long-running Celery worker (needed so an uploaded `.mscz` becomes `ready`)
- **Terminal 3** — long-running frontend dev server
- **Terminal 4** — one-off commands (quality gate); the prompt returns after each command

### Step 0 — one-off checks (Terminal 4, repository root)

```bash
# Quality gate: lint, format, full test suite (117 tests + 1 slow deselected, ~2 min).
uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / 117 passed, 1 deselected

# Migration applies on the M2 database (not a recreation):
uv run alembic upgrade head

# Frontend production build (tsc typecheck + vite bundle; the alphaTab worker WASM
# appears as its own asset chunk):
cd frontend && pnpm install && pnpm build
# expect: "✓ built in …"
```

### Step 1 — start the API (Terminal 1, repository root)

```bash
uv run uvicorn lemoncello.api:app --reload --host 0.0.0.0 --port 8000
```

### Step 2 — start the Celery worker (Terminal 2, repository root)

```bash
uv run celery -A lemoncello.worker worker --loglevel=info --concurrency=1
```

Guided manual scenario in **Swagger UI** (http://localhost:8000/docs):

1. `POST /auth/register` + `POST /auth/login` → Bearer token; `POST /libraries` `{"name": "Piano"}`
2. Upload a real `.mscz` (Terminal 2 converts it to `ready` with `score.mxl`)
3. `GET /scores/{id}/player` → `playable: true`, `musicxml_file_id` set,
   `source_format: "mscz"`. Upload a PDF → `GET /scores/{id}/player` → `playable: false`
4. `GET /scores/{id}/playback-settings` → `{"tracks": {}, "tempo": 1.0, "zoom": 1.0}`;
   `PUT` with `{"tracks": {"0": {"mute": true, "solo": false, "volume": 0.5}}, "tempo": 1.25, "zoom": 1.5}`
   → 200; `GET` again returns the same; `PUT {"tempo": 99}` → 422
5. `GET /soundfonts` → the detected soundfonts (`[{"name": "GeneralUserGS.sf2", …, "is_default": true}]`);
   `GET /soundfont` → the default soundfont bytes; `GET /soundfonts/GeneralUserGS.sf2`
   → that file; `GET /soundfonts/..%2F..%2Fetc%2Fpasswd` → 404 (traversal impossible);
   any of them without a token → 401
6. `PATCH /auth/me` `{"preferences": {"soundfont": "GeneralUserGS.sf2"}}` → 200,
   `GET /auth/me` shows it (per-user)

### Step 3 — start the frontend (Terminal 3, repository root)

```bash
cd frontend && pnpm dev
```

In the **browser** (http://localhost:5173/): sign in, open the library, click the
title of a `ready` `.mscz` score → the notation player opens. Manual checks
(run in **both Chrome and Firefox**):

1. The score renders faithfully; press **Play** — audio plays and the animated
   cursor follows in sync over the whole piece, with automatic scrolling
2. In the mixer, **mute**/**solo** a track — audible immediately during playback;
   move a track **volume** slider — audible
3. Change the **tempo** slider — playback speed changes
4. **Reload the page** (F5) — tempo, zoom, mute/solo/volume are restored
5. With `SOUNDFONTS_DIR` set and 2+ soundfonts: switch the **Soundfont** dropdown —
   alphaSynth reloads the new soundfont without reloading the score; reload the page
   → the selected soundfont is still selected (per-user preference)
6. Open the URL `/scores/{id}/play` of a **PDF** score directly → explicit message
   ("PDF scores are played in the PDF player (M4)…"), no blank screen, no error
7. Without any soundfont configured: the score renders and the page shows the
   "soundfont not configured" warning instead of failing

### Step 4 — check the database (Terminal 4)

```bash
psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello \
  -c "SELECT score_id, user_id, settings FROM playback_settings;"
# expect one row per (user, score) whose settings were changed in the UI
```

## Cleanup after the manual tests (Terminal 4, repository root)

```bash
psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello \
  -c "TRUNCATE users, libraries, library_roles, scores, source_files, derived_files, audio_tracks, playback_settings CASCADE;"
rm -rf "$DATA_DIR/libraries"
redis-cli flushdb
```

Stop the servers with **Ctrl+C** in Terminals 1, 2 and 3.

## Notes

- The notation player reads only the derived `score.mxl` (regenerable cache of the
  original); the PDF player (M4) will read `score.pdf` / the original PDF.
- Playback settings are per user and per score: two users can keep different mixer
  states on the same score.
- alphaTab runs entirely in the browser (MIT); MuseScore remains a subprocess on the
  worker side (GPL containment unchanged).
