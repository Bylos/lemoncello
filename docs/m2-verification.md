# M2 verification guide

M2 (conversion pipeline) is implemented and validated. This document describes what M2
delivers and how to verify it yourself: automated tests, the API (Swagger UI), the Celery
worker, and the React UI.

## What M2 delivers

### Backend (`backend/lemoncello/`)

- **Celery worker** `worker.py` — run with `uv run celery -A lemoncello.worker worker --loglevel=info`.
  Broker/result backend from `REDIS_URL`; `worker_prefetch_multiplier=1` (one `xvfb-run`
  at a time per worker); task time limits derived from `CONVERSION_TIMEOUT_SECONDS`.
- **Conversion core** `conversion.py`:
  - `xvfb-run -a $MSCORE_PATH -o score.mxl original.{mscz,gpx,gp,gp5}` as a **subprocess**
    (GPL containment, never linked). The MuseScore 4 CLI fails silently on unreadable
    input, so the **output file existence** is checked, not the exit code.
  - Derived **PDF export** (`score.pdf`) and **first-page PNG thumbnail** (`thumb.png`
    via `pdftoppm`, poppler-utils), both recorded in `derived_files` with
    `generator_version` = MuseScore version string.
  - **Metadata extraction** from the `.mxl` (ZIP → `score.xml`): title (`work-title`),
    composer (`creator type="composer"`), duration (sum of note durations / divisions ×
    60/tempo, first part). Title/composer/duration land on the `scores` row; the raw
    extraction is kept in `metadata.extracted`.
  - States `pending → processing → ready/failed`; failures store a readable message in
    `metadata.error` (full stderr is logged worker-side).
- **Upload integration**: notation formats (`.mscz`, `.gpx`, `.gp`, `.gp5`) are enqueued
  on the broker at upload; PDF/MIDI/MP3/OGG are `ready` immediately.
- **Endpoints**: `POST /scores/{id}/retry` (manager+; works from `failed` **and** from a
  stuck `processing` — the kill-the-worker case), `POST /libraries/{id}/rescan`
  (manager+; deletes derived files, re-queues the whole library, custom thumbnails and
  tags preserved), `GET /scores/{id}/files/{file_id}/download` (source **and** derived
  files), `GET /scores/{id}/thumbnail`, `PUT /scores/{id}/thumbnail` (manager+; multipart
  image upload or `url` form field fetched and validated server-side with python-magic).
- **Settings** (`.env`): `MSCORE_PATH`, `PDFTOPPM_PATH`, `CONVERSION_TIMEOUT_SECONDS`,
  `MAX_THUMBNAIL_BYTES`, `THUMBNAIL_URL_TIMEOUT_SECONDS`.

### Frontend (`frontend/`)

Status badges (pending/processing/ready/failed) with automatic polling every 3 s while a
conversion runs, error message on `failed` cards, **Retry conversion** and **Rescan
library** buttons (manager+), thumbnail on each card, **Set thumbnail** upload.

### Tests

- `backend/tests/test_conversion.py`: 24 tests with fake `mscore`/`pdftoppm` binaries —
  successful conversion (derived rows + files + `generator_version` + metadata),
  silent-failure → `failed` with readable error, missing source file, retry (incl. from
  `processing`), retry 409 on `ready`, rescan (regeneration, tags intact, custom
  thumbnail preserved), thumbnail upload/URL/rejections, role matrix, derived download.
  Celery is never contacted: `conftest.py` autouse-fixture replaces
  `worker.enqueue_conversion` with a recorder.
- `backend/tests/test_conversion_slow.py`: **one real conversion** through the real
  AppImage, marked `slow`, using `backend/tests/fixtures/real.mscz`. Run with
  `uv run pytest -m slow`; deselected by default (`addopts = "-m 'not slow'"`) and
  skipped on runners without the AppImage.

## Environment prerequisites (dev machine)

Everything from `docs/m1-verification.md`, plus:

- Redis on localhost:6379 (`redis-cli ping` → `PONG`) — now required by the worker
- the MuseScore AppImage at `MSCORE_PATH` — default `/usr/local/bin/mscore4.AppImage`
  (production), or e.g. `~/.local/bin/mscore4.AppImage` in dev, no sudo
  (see README "MuseScore 4 headless")
- `poppler-utils` (`pdftoppm -v`) for thumbnails
- the worker needs the same env as the API (`.env` / env vars: `DATABASE_URL`,
  `REDIS_URL`, `DATA_DIR`, `MSCORE_PATH`)

## Verification commands

Commands are labelled by terminal. **All terminals are WSL terminals** opened at the
repository root.

- **Terminal 1** — long-running API server:
- **Terminal 2** — long-running Celery worker:
- **Terminal 3** — long-running frontend dev server:
- **Terminal 4** — one-off commands (quality gate, disk checks); the prompt returns after
  each command.

### Step 0 — one-off checks (Terminal 4, repository root)

```bash
# Quality gate: lint, format, full test suite (90 tests + 1 slow deselected, ~1 min 30).
uv sync && uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / already formatted / 90 passed, 1 deselected

# Real-conversion integration test (uses the real AppImage + fixture, ~15 s):
uv run pytest -m slow
# expect: 1 passed

# Migrations still apply on the M1 database (no new tables in M2):
uv run alembic upgrade head
```

### Step 1 — start the API (Terminal 1, repository root)

```bash
# --reload: pick up code changes without restarting (your running instance was started
# without it, which is why it still served the pre-fix 422 behavior).
uv run uvicorn lemoncello.api:app --reload --host 0.0.0.0 --port 8000
```

### Step 2 — start the Celery worker (Terminal 2, repository root)

```bash
uv run celery -A lemoncello.worker worker --loglevel=info --concurrency=1
# watch it register the task: [tasks] . lemoncello.convert_score ... ready.
```

Guided manual scenario in **Swagger UI** (http://localhost:8000/docs):

1. `POST /auth/register` + `POST /auth/login` → Bearer token; `POST /libraries` `{"name": "Piano"}`
2. `POST /libraries/{id}/scores/upload` with a real `.mscz` → 201, `status: "pending"`.
   The endpoint also accepts optional metadata form fields (title, composer, …); fields
   left empty are pre-filled from the file itself (`.mscz` metaTags, `.gpx` gpif, PDF
   `/Info`), and the conversion worker never overwrites user-provided fields.
   Terminal 2 then shows `Task lemoncello.convert_score[...] received` then `succeeded`
3. `GET /scores/{id}` → `status: "ready"`, `title`/`composer` extracted, `duration_seconds`
   set, `derived_files` = musicxml + pdf_export + thumbnail with `generator_version`
4. Upload a `.gpx`/`.gp` → same result
5. Upload a corrupted `.mscz` (valid ZIP, unreadable content) → becomes `failed` with a
   readable `metadata.error`; `POST /scores/{id}/retry` → back to `pending`, then `ready`
6. `POST /libraries/{id}/rescan` → `{"scores": N, "enqueued": N}`; derived files are
   regenerated, tags intact
7. `PUT /scores/{id}/thumbnail` with a PNG/JPEG file (or an image `url`) → 200;
   `GET /scores/{id}/thumbnail` → the image. In Swagger UI: use **Try it out**, attach the
   image with **Choose File** on `file`, leave `url` on "send empty value" (a blank `url`
   is treated as absent, and vice versa). The endpoint is `multipart/form-data`, so the
   generated curl uses `-F`. Equivalent raw curl:
   ```bash
   curl -X PUT "http://localhost:8000/scores/{id}/thumbnail" \
     -H "Authorization: Bearer $TOKEN" \
     -F "file=@cover.jpg;type=image/jpeg" -F "url="
   ```
8. `GET /scores/{id}/files/{derived_file_id}/download` → the `.mxl`/PDF/thumbnail

### Step 3 — start the frontend (Terminal 3, repository root)

```bash
cd frontend && pnpm install && pnpm dev
# in Terminal 4: cd frontend && pnpm build   → "✓ built in …"
```

In the **browser** (http://localhost:5173/): sign in, open the library, **Upload score**
opens a dialog with the file picker and editable metadata fields — upload a `.mscz` —
the card shows the `pending`/`processing` badge and flips to `ready` by itself (polling)
with the generated thumbnail (thumbnails are fetched with the session token; opening the
`/scores/{id}/thumbnail` URL directly in a browser tab without a token correctly answers
401); a failed score shows its error and a **Retry conversion** button; **Rescan library**
works for manager+; each card has a **⋮ context menu** with **Edit metadata** (dialog: all
metadata fields + thumbnail upload, saved via `PATCH /scores/{id}` and
`PUT /scores/{id}/thumbnail`) and **Delete score** (manager+, with confirmation)

### Step 4 — check the on-disk layout (Terminal 4)

```bash
find $DATA_DIR/libraries -type f | sort
# expect per converted score:
#   .../scores/{score_id}/original.mscz
#   .../scores/{score_id}/score.mxl      (ZIP / MusicXML)
#   .../scores/{score_id}/score.pdf
#   .../scores/{score_id}/thumb.png

# Kill the worker mid-conversion (Terminal 2: Ctrl+C or kill -9), then in Swagger:
# POST /scores/{id}/retry on the stuck score → 200, status pending, reconverted.
```

## Cleanup after the manual tests (Terminal 4, repository root)

```bash
psql postgresql://lemoncello:lemoncello@localhost:5432/lemoncello \
  -c "TRUNCATE users, libraries, library_roles, scores, source_files, derived_files, audio_tracks CASCADE;"
rm -rf "$DATA_DIR/libraries"
redis-cli flushdb   # empty the Celery broker
```

Stop the servers with **Ctrl+C** in Terminals 1, 2 and 3.

## Notes

- Derived files are a regenerable cache: `rescan` (or deleting `score.*`/`thumb.png` and
  re-running the worker) rebuilds them from the original; originals are never touched.
- `generator_version` lets a future MuseScore upgrade invalidate the cache library-wide.
- The notation player (M3) will read `score.mxl`; the PDF player (M4) reads `score.pdf` /
  the original PDF.

## Notes for the agent implementing M3

- Serve `score.mxl` via `GET /scores/{id}/files/{derived_file_id}/download` (guest+) —
  alphaTab needs the file bytes; `GET /scores/{id}/thumbnail` for cards.
- `scores.status` drives routing: only `ready` scores have playable derived files.
- Celery/Redis are already wired; M3 needs no new infrastructure.
