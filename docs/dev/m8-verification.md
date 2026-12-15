# M8 verification guide — download with format choice & PDF page sync

M8 is implemented in two steps, both covered here: the **download with format
choice** part and the **automatic PDF page turning** (`page_syncs`).

## What this part delivers

### API (backend)

- `GET /scores/{score_id}/download-options` (`backend/lemoncello/routers/scores.py`,
  any library member — guest included; 401 unauthenticated, 403 without access to the
  library, 404 unknown score). Response (`DownloadOptionsOut` in `schemas.py`):
  - `options[]`: every downloadable file of the score — each `source_files` row
    (`.mscz` / `.gp` / `.gpx` / `.gp5` / `.pdf` / `.midi` / `.mp3` / `.ogg`) and the
    derived `.mxl` (`musicxml`); a legacy `pdf_export` row (scores converted before
    the default PDF export was removed) is still listed when present. The thumbnail
    is not a score format and is excluded — with `file_id`, `kind`
    (`source`/`derived`), `format`, a human-readable `label` ("MuseScore (.mscz)",
    "Guitar Pro (.gp)", "PDF", "MusicXML (.mxl)", "PDF export", …), the download
    `filename` (original name for sources) and `size_bytes`.
- The download itself is unchanged: the authenticated
  `GET /scores/{score_id}/files/{file_id}/download` serves source and derived files.

### Frontend

- `ScoreMenu` (`frontend/src/pages/LibraryDetail.tsx`): the ⋮ context menu of every
  score card (grid) and list row is now visible to **all** members (guests included);
  *Edit metadata* / *Delete score* stay gated on the standard level. Its
  **Download ▸** entry fetches the options:
  - a single available format (e.g. a PDF source score) downloads **directly** —
    the PDF itself;
  - several formats open a submenu listing each option (label + size): the original
    source file, the derived `.mxl` (no `pdf_export` row).
- PDF cache upload (M8): `PUT /scores/{id}/pdf-export` (any member; multipart PDF,
  python-magic validated, size-limited) stores the uploaded file as the score's
  `pdf_export` derived file, **overwriting any previous cached PDF** — downloadable
  via `files/{file_id}/download` but deliberately NOT listed in the Download menu.
- Server-side fallback export: `POST /scores/{id}/export-pdf` (always 202 `queued`,
  409 for non-notation sources) enqueues Celery task `lemoncello.export_pdf`
  (MuseScore headless) which overwrites the `pdf_export` cache; errors land in
  `metadata.pdf_export_error`. Note it flattens Guitar Pro tablature.
- Print to PDF lives in the notation player (`frontend/src/pages/Player.tsx`,
  toolbar button) via the shared `frontend/src/printScore.ts`: the browser print
  dialog shows only a print clone of the current rendering (`@media print` rules in
  `styles.css`); choosing "Save as PDF" produces a file faithful to the preview
  (browser rendering, Bravura glyphs included, Layout / Notation / Instrument
  honored). A4 pagination is computed from alphaTab's per-system partials: page
  breaks only ever fall between two systems, so a staff is never split across two
  printed pages. The live preview is left untouched (only dashed `.a4-sep`
  boundary lines are drawn); the paginated clone is built only for printing. The
  web UI no longer generates or uploads a PDF itself; `PUT /scores/{id}/pdf-export`
  remains available as an API endpoint.
- Downloads go through `apiBlob` (Bearer token) → object URL → `<a download>`.

### Tests (download part)

- `backend/tests/test_download_options.py` (9 tests): option listing per score
  type (PDF-only score → single PDF option; converted `.mscz` → source + `.mxl` +
  legacy PDF export; `.gp` → source only), thumbnail excluded, 401/403 (restricted library
  without grant, admin unaffected, grant restores access)/404, guest and standard
  allowed, and a download round-trip of every option through
  `files/{file_id}/download`.

## Page sync part (automatic PDF page turning during audio playback)

### API (backend)

- New table `page_syncs` (model `PageSync` in `backend/lemoncello/models.py`,
  migration `d4e5f6a7b8c9`): composite PK `(score_id, page_number, audio_track_id)`
  — one marker per page per audio track — plus `time_seconds`, `set_by` (user,
  `SET NULL`) and timestamps. FKs cascade: deleting a score or an **audio track
  deletes its markers** (no orphans).
- `GET /scores/{score_id}/page-syncs[?audio_track_id=…]` (`routers/page_syncs.py`):
  all markers of a score, optionally filtered by track. Read access (any member,
  guest included): 401 unauthenticated, 403 without access to the library,
  404 unknown score.
- `PUT /scores/{score_id}/page-syncs` (standard+): body
  `{audio_track_id, page_number >= 1, time_seconds >= 0}` — **upsert**: an existing
  marker for the same (track, page) is moved to the new time (`set_by` updated).
  404 when the audio track does not belong to the score, 422 on invalid values.
- `DELETE /scores/{score_id}/page-syncs/{audio_track_id}/{page_number}`
  (standard+): 204, 404 when the marker does not exist.

### Frontend (PDF player, `frontend/src/pages/PdfPlayer.tsx`)

- The player loads the score's markers (`["page-syncs", id]` query) and keeps the
  ones of the active audio track.
- **This page starts here** button (bookmark icon, hint on hover) in the transport
  bar, next to the page indicator: pauses the audio, asks for confirmation, then
  upserts the marker at the current position. Distinct messages when creating
  ("Add a sync marker: page N starts at M:SS …?") vs replacing an existing marker
  ("Page N is already synced to M:SS …. Replace it with …?").
- A page with a marker is visually distinct: the bookmark is filled/accent-colored
  and a dot appears next to the page indicator (with the synced time on hover).
- **Automatic page turning**: while playing, the current page follows the markers
  of the active track (latest marker whose time ≤ audio position). Manual page
  turning (buttons, side zones, keyboard) overrides the automatic one until the
  audio reaches the next marker.

### Tests (page sync part)

- `backend/tests/test_page_syncs.py` (8 tests): upsert + list (+ track filter),
  replace semantics (one marker per (track, page)), delete (204 / 404), validation
  (422 on page 0 or negative time) and track of another score (404), permissions
  (guest reads but cannot write — 403; standard+ can write; restricted library
  without grant → 403; unauthenticated → 401), and the cascade: deleting an audio
  track removes its markers.

## How to verify

### Automated

```bash
uv sync
uv run ruff check && uv run ruff format --check
uv run pytest                                   # 252 passed, 1 deselected (slow)
uv run pytest backend/tests/test_download_options.py -q   # the 9 M8 download tests
uv run pytest backend/tests/test_page_syncs.py -q          # the 8 M8 page-sync tests
```

### API (Swagger UI)

```bash
uv run uvicorn lemoncello.api:app --host 127.0.0.1 --port 8000   # Swagger at /docs
```

1. Upload a PDF → `GET /scores/{id}/download-options` → one option
   (`format: "pdf"`, `label: "PDF"`, `filename` = original name, `file_id` = the
   source file id). `GET /scores/{id}/files/{file_id}/download` → 200 with the PDF
   bytes.
2. Upload a `.mscz` and let the worker convert it (or retry until `ready`) →
   options = `mscz` (source) + `musicxml` (derived `.mxl`); **no `pdf_export`**
   (the conversion no longer stores a default PDF — a temp PDF is only used to build
   the thumbnail). Each option downloads correctly.
3. Upload a `.gp`/`.gp5` → a single `gp` option.
4. Unauthenticated → 401. On a restricted library without a grant → 403
   (admin still 200); add a grant via `PUT /admin/libraries/{id}/grants/{user_id}`
   → 200 again. Unknown score id → 404.

### React UI

```bash
cd frontend && pnpm dev        # http://localhost:5173 (proxy to the API)
# or: pnpm build && serve dist/ behind the API origin
```

1. Library detail (grid and list): every score row/card has a ⋮ menu with a
   **Download ▸** entry — guests see it too (read-only includes downloads); only
   standard+ additionally see *Edit metadata* / *Delete score*.
2. PDF score: Download ▸ downloads the PDF directly (single available format).
3. Converted `.mscz` (ready): Download ▸ opens a wide submenu (no wrapped items)
   with "MuseScore (.mscz)", "MusicXML (.mxl)" — each downloads the right file.
   No "PDF export" entry (no default PDF is generated
   anymore; a legacy one, if present, would still appear).
4. Guitar Pro score: Download ▸ offers the original `.gp`/`.gpx`/`.gp5` file.
5. Download ▸ lists the downloadable files (a cached `pdf_export` is never proposed
   as a menu item):
   - PDF source → its own file item is labelled **Download PDF (size)**; one click
     downloads the source PDF directly;
   - MuseScore / Guitar Pro → only the source file and the derived `.mxl` are
     listed; PDF printing is done from the notation player: open the score, set
     Layout / Notation / Instrument, click the printer button → the browser print
     dialog shows only the configured rendering, paginated into A4 pages cut
     between staves → "Save as PDF". Change Layout / Notation / Instrument and
     the printed PDF follows the preview.
6. Clicking the ⋮ menu does not open the player (event propagation stopped).

### React UI — page sync (PDF player)

1. Open a **PDF score with an audio track** (MP3/OGG, or MIDI once converted):
   `GET /scores/{id}/pdf-player` → `audio_tracks[]`.
2. Play the audio, pause at the moment page 3 starts, click the **bookmark**
   ("This page starts here") → confirmation dialog → marker saved
   (`GET /scores/{id}/page-syncs` shows it, `set_by` = your user).
3. Reload the page: the marker persists; the dot next to the page indicator and
   the filled bookmark show which pages have a marker.
4. Click the bookmark again on the same page → the dialog warns the marker will
   be **replaced** ("Page N is already synced to M:SS. Replace it with …?").
5. Play from the start: the page turns **automatically** at each marker timecode.
   Turn a page manually (Next / side zone / arrow keys): the manual page stays
   until the audio reaches the next marker.
6. Delete the audio track (score edition dialog): its markers are gone from
   `GET /scores/{id}/page-syncs`.

### Expected results

- `uv run pytest`: all green (252 passed, 1 deselected slow).
- The API responses and UI behavior above match; no new endpoint requires more than
  library membership (guest read-only includes downloads, per M7).
