# M4 verification guide

M4 (PDF player + release mechanics) is implemented and validated. This document describes
what M4 delivers and how to verify it yourself: automated tests, the API (Swagger UI), the
React UI in a browser, and the release mechanics.

## What M4 delivers

### Backend (`backend/lemoncello/`)

- **Single version source**: `lemoncello.__version__` reads
  `importlib.metadata.version("lemoncello")` (i.e. `[project].version` in
  `pyproject.toml`); the duplicated `0.1.0` was removed from `api.py` — the FastAPI app
  version, `GET /` and `GET /health` all report it.
- **`GET /health` extended** (`lemoncello/health.py`): reports the version plus a
  PostgreSQL (`SELECT 1`) and a Redis (`PING`) check —
  `{"status": "ok"|"degraded", "version": …, "checks": {"database": …, "redis": …}}`,
  HTTP 200 when ok, 503 when degraded. Consumed by `install.sh`, the Proxmox script and
  the compose healthchecks (M6/V2).
- **Audio tracks API** (`routers/audio_tracks.py`, M4 PDF player): attach several audio
  tracks to a score (MP3/OGG played by the native `<audio>` element, MIDI played by
  alphaTab for mute/solo):
  - `POST /scores/{id}/audio-tracks` (manager+, multipart: `file`, `label`,
    `is_default`, optional `midi_channel_map` JSON — MIDI tracks only), MIME-validated
    with python-magic (415), files stored under `{score folder}/audio/`
  - `GET /scores/{id}/audio-tracks` (any member); `audio_tracks` is also embedded in
    every `ScoreOut`
  - `PATCH /scores/{id}/audio-tracks/{track_id}` (manager+): label / `is_default`
    (exclusive — setting one unsets the others) / `midi_channel_map`
  - `DELETE /scores/{id}/audio-tracks/{track_id}` (manager+): removes the row **and**
    the file; score deletion removes the whole folder (no orphans)
  - `GET /scores/{id}/audio-tracks/{track_id}/download` (any member): serves the audio
    file (fetched with the Bearer token by the player)
- **`GET /scores/{id}/pdf-player`** (any member): routing info for the PDF page — the
  displayed file is the source PDF when present, otherwise the derived `pdf_export`
  (`has_pdf`/`pdf_file_id`), plus the score's audio tracks.

### Frontend (`frontend/`)

- New dependencies `react-pdf` + `pdfjs-dist` (PDF.js, Apache-2.0); the worker is wired
  via `pdfjs-dist/build/pdf.worker.min.mjs?url` (its own asset chunk in `pnpm build`).
- **PDF player page** at route `/scores/:id/pdf` (`src/pages/PdfPlayer.tsx`):
  - the PDF is fetched with the Bearer token (blob) and rendered page by page with
    PDF.js; zoom slider
  - **manual page turning**: keyboard (← / → / Space / PgUp / PgDn / Home / End), Prev /
    Next buttons, and click / tap zones on the left / right edges of the page (touch taps
    fire click)
  - **audio transport** when the score has audio tracks: track selector (default =
    `is_default`), MP3/OGG via a native `<audio>` element (play/pause, seek, time),
    switching tracks swaps the source **without reloading the page**; a MIDI track is
    played by a hidden alphaTab instance (`src/components/MidiAudioPlayer.tsx`) with a
    per-track mute/solo mixer, track names taken from `midi_channel_map`
  - a score without any PDF (`has_pdf` false, e.g. a pending `.mscz`) shows an explicit
    message, never a blank screen
- **Routing by type**: score cards and titles link to `/scores/:id/pdf` for PDF sources
  (or PDF-export-only scores) and to `/scores/:id/play` for playable notation scores;
  the notation player's "not playable" page links PDF scores to the PDF player.
- **Audio track management** (manager+): the score's ⋮ → **Edit metadata** dialog now has
  an "Audio tracks" section (upload MP3/OGG/MIDI, set default, delete).

### Release mechanics

- `.github/workflows/release.yml`: on a `v*` tag — checks the tag equals the package
  version, builds wheel + sdist (`uv build`), smoke-tests the wheel in a throwaway venv
  **outside the repository tree**, then creates the GitHub Release with `dist/*.whl` +
  `dist/*.tar.gz`.
- `docs/dev/release.md`: the tag → artifacts procedure, the settled decisions (wheel via
  GitHub Releases only, default port 8000, dedicated venv, support matrix Debian 12+ /
  Ubuntu 24.04 LTS+), CHANGELOG versioned section at each tag.

### Tests

- `backend/tests/test_health.py` (4 tests): version single source (`lemoncello.__version__`
  == `importlib.metadata` == app version == `GET /`), `/health` 200 with version +
  database ok + redis ok (real test DB; Redis stubbed — CI has no Redis service),
  503 degraded when Redis or the database check fails.
- `backend/tests/test_audio_tracks.py` (11 tests): MP3/OGG/MIDI upload (201, stored
  under `audio/`, exposed in `ScoreOut`), 415 on non-audio, 422 on bad
  `midi_channel_map` (invalid JSON, or set on a non-MIDI track), 403 guest / 401
  anonymous / 403 non-member, default-track exclusivity on create and PATCH, PATCH
  label, DELETE removes row + file, download 200 (member incl. guest) / 401 / 403 /
  404, `pdf-player` routing (source PDF, fallback to derived `pdf_export`, audio
  tracks included, permissions).

## Environment prerequisites (dev machine)

Everything from `m3-verification.md` (PostgreSQL + Redis + MuseScore 4 headless +
soundfont). No new system dependency: PDF.js runs in the browser, the API needs nothing
new.

## Verification commands

Commands are labelled by terminal. **All terminals are WSL terminals** opened at the
repository root.

- **Terminal 1** — long-running API server
- **Terminal 2** — long-running Celery worker (so an uploaded `.mscz` becomes `ready`)
- **Terminal 3** — long-running frontend dev server
- **Terminal 4** — one-off commands (quality gate)

### Step 0 — one-off checks (Terminal 4, repository root)

```bash
# Quality gate: lint, format, full test suite (~160 tests + 1 slow deselected).
uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / N passed, 1 deselected

# Migration applies on the M3 database (no new table in M4 — audio_tracks shipped in M1):
uv run alembic upgrade head

# Frontend production build (tsc + vite; pdf.worker appears as its own asset chunk):
cd frontend && pnpm install && pnpm build
# expect: "✓ built in …"

# Wheel + sdist build (the release artifacts):
uv build
# expect: dist/lemoncello-0.1.0-py3-none-any.whl + dist/lemoncello-0.1.0.tar.gz
```

### Step 1 — start the API (Terminal 1, repository root)

```bash
uv run uvicorn lemoncello.api:app --reload --host 0.0.0.0 --port 8000
```

### Step 2 — start the Celery worker (Terminal 2, repository root)

```bash
uv run celery -A lemoncello.worker worker --loglevel=info
```

### Step 3 — start the frontend (Terminal 3)

```bash
cd frontend && pnpm dev    # http://localhost:5173
```

### Step 4 — manual API verification (Swagger UI at http://localhost:8000/docs)

1. Register + log in (Authorize with the Bearer token), create a library.
2. `GET /health` → 200 `{"status": "ok", "version": "0.1.0", "checks": {"database":
   {"status": "ok"}, "redis": {"status": "ok"}}}`. Stop Redis to see 503 `degraded`
   with `checks.redis.status == "error"`, then restart it.
3. Upload a PDF (`POST /libraries/{id}/scores/upload`) → status `ready` immediately.
4. `GET /scores/{id}/pdf-player` → `has_pdf: true`, `pdf_file_id` = the source file id.
5. `POST /scores/{id}/audio-tracks` (multipart: `file` = an MP3, `label` = "Play-along",
   `is_default` = true) → 201; repeat with a second MP3 → `GET /scores/{id}/audio-tracks`
   lists both, only the second is default if set so; `PATCH` the first back to default →
   exclusivity flips. `GET .../download` returns the audio bytes. A guest gets 403 on
   POST/PATCH/DELETE, 200 on GET/download.
6. Upload a `.mscz`, wait for `ready` (worker running), then `GET /scores/{id}/pdf-player`
   → `pdf_file_id` = the derived `pdf_export` id.

### Step 5 — manual UI verification (http://localhost:5173)

1. Log in, open the library, upload a PDF → the card links to the **PDF player**
   (`/scores/:id/pdf`): the first page renders; turn pages with → / Space / clicking the
   right page edge; ← / clicking the left edge goes back; on a touch screen (or Chrome
   devtools device emulation) **tap** the edges to turn.
2. Without audio track: silent reading — no audio transport shown.
3. Via ⋮ → Edit metadata → Audio tracks (manager+): attach an MP3 → the PDF player shows
   the audio transport; play / pause / resume, seek with the slider.
4. Attach a **second** MP3 ("Full mix") → switch tracks in the dropdown **without
   reloading the page**; the default track is preselected.
5. Attach a MIDI track → it plays through alphaTab with the per-track mute/solo mixer
   (needs a soundfont configured, as in M3).
6. Open a converted `.mscz` → card links to the **notation player** as in M3; opening a
   PDF score at `/scores/:id/play` shows the explicit message with a link to the PDF
   player (routing by type, never a blank screen).

### Step 6 — release mechanics verification (Terminal 4)

```bash
# Wheel installs and runs outside the repository tree:
SCRATCH=$(mktemp -d) && cd "$SCRATCH" && python3 -m venv venv \
  && ./venv/bin/pip install /path/to/repo/dist/lemoncello-0.1.0-py3-none-any.whl \
  && ./venv/bin/python -c "import lemoncello; from lemoncello.api import app; \
     print(lemoncello.__version__, app.version)"
# expect: 0.1.0 0.1.0   (and GET /health reports version + database/redis status)

# Tag -> CI release (needs explicit approval to push):
git tag v0.1.0 && git push origin v0.1.0
# then check https://github.com/Bylos/lemoncello/actions/workflows/release.yml
# and https://github.com/Bylos/lemoncello/releases — the release v0.1.0 contains
# lemoncello-0.1.0-py3-none-any.whl and lemoncello-0.1.0.tar.gz.
```

## Validation criteria mapping

- [x] PDF without audio: silent reading, manual page turning via keyboard and click
      (steps 4-5; tap zones fire click on touch) — manual UI test.
- [x] With an MP3: playback, pause/resume, track switching; with 2 tracks, switching
      without reloading the page — manual UI test (step 5) + API tests.
- [x] Mobile/tablet tap to turn — manual (touch screen or device emulation), step 5.
- [x] `git tag v0.x` triggers CI and produces a GitHub Release with wheel + sdist; the
      wheel installs and runs outside the repository tree and `/health` reports the
      tagged version and the DB/Redis status — `release.yml` + step 6 + `test_health.py`.
