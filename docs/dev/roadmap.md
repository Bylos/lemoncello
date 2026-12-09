# Lemoncello — Development Roadmap

> Milestone-based implementation plan, derived from the technical report (§5, development phases). Each milestone is a **vertical slice**: it delivers a feature testable end to end (upload → storage → API → UI), never an isolated brick. The validation criteria are authoritative for considering a milestone complete.

## Cross-cutting principles

- **Continuous testability**: at any point, the application starts, the API is documented (auto Swagger), migrations apply. A milestone that cannot be tested as a whole is not validated.
- **Three levels of testing per milestone**:
  1. **Automated tests** (pytest on the backend): unit tests on business logic, integration tests on endpoints (dedicated test database), no tests on things that do not exist yet.
  2. **Guided manual tests**: step-by-step scenario via Swagger UI then the React UI, written into the milestone.
  3. **Deployment smoke test**: the install procedure stays valid (the freshly reinstalled phase-0 environment is the proof).
- **Derived files are a cache**: every feature must survive the deletion of a derived file (on-demand regeneration).
- **No license debt**: MuseScore always runs as a subprocess, never linked.

## Implementation order and dependencies

```mermaid
flowchart LR
  M0["M0 Project foundation"] --> M1["M1 App core: auth + libraries + scores"]
  M1 --> M2["M2 Conversion pipeline"]
  M2 --> M3["M3 Notation player"]
  M1 --> M4["M4 PDF player + release mechanics"]
  M1 --> M5["M5 OIDC"]
  M5 --> M6["M6 Deployment: manual install channel"]
  M5 --> M7["M7 Admin page + permission levels"]
  M4 --> V2["V2: download, auto page-turn, scraping, ascii-tab import, channels 2-3"]
  M6 --> V2
  M7 --> V2
```

Rationale for the order:
- **M1 before everything**: without authentication or a data model, nothing can be tested realistically; it is the foundation for everything else.
- **M2 before M3**: alphaTab reads the `.mxl` produced by the pipeline; the notation player is empty without conversion.
- **M4 (PDF) only depends on M1**: it can run in parallel with M2/M3 if needed (solo development: sequential recommended).
- **M5 (OIDC) before M6**: local authentication is enough to develop; OIDC is a perfectly isolated brick, with no dependencies. The manual-install channel (M6) needs a stable app and a near-frozen env format, so it comes after M5.
- **M7 (admin page + global permission levels) depends only on M5**: it can run in parallel with M6 (solo development: sequential recommended).
- **M4 carries the release mechanics**: M4 completes the end-to-end reading experience (notation + PDF players) — the first genuinely releasable alpha. From M4 on, every `git tag` must produce the artifacts of the active publication channels (see "Releases & publication channels" below).
- **V2 deliberately reopens the v1 "no Docker" decision** to add the Docker publication channel (channel 3); channels are developed in the mandatory order foundation → channel 1 → channel 2 → channel 3.

---

## M0: Project foundation (1-2 days)

**Scope**
- Scaffolding: `git init`, `uv init`, repository structure (`backend/`, `frontend/`, `docs/`, `scripts/`), linters (ruff), formatting, pytest configured.
- Minimalist CI if remote repository: lint + tests on every push.
- `.env.example`, Pydantic settings, PostgreSQL + Redis connections, `alembic init`.

**Validation criteria**
- [ ] `uv sync` then `uv run pytest` passes (even with no test, the command must run).
- [ ] `uv run uvicorn lemoncello.api:app` starts and `/docs` displays Swagger.
- [ ] `uv run alembic upgrade head` creates the empty tables.
- [ ] `pnpm install && pnpm dev` shows a blank React page.
- [ ] `pnpm build` produces a bundle without errors.

## M1: Application core — auth, libraries, scores (1-2 weeks)

**Scope**
- Complete v1 schema: `users`, `libraries`, `library_roles`, `scores`, `source_files`, `derived_files`, `audio_tracks` (+ indexes), Alembic migrations.
- Local auth: registration, login, JWT sessions (or httpOnly cookies), argon2id hashing, `is_admin`.
- Libraries CRUD + roles (guest/manager/owner; only `manager` and above may upload), scores CRUD (metadata), `source_files` upload with SHA-256 checksum and duplicate detection, MIME validation (python-magic).
- Paginated listing endpoints (`GET /scores?view=&sort=&filters=`).
- Frontend: login, list/grid views of libraries and scores, upload, filters/sorting.

**Validation criteria**
- [ ] Create an account, log in, log out; a user sees only the libraries they are authorized for (automated + manual test).
- [ ] Upload a PDF and a `.mscz`: rows in the database, files on disk at the expected tree (`/data/libraries/...`), status `pending`.
- [ ] Upload the same file twice: duplicate detected via checksum.
- [ ] A file with a fake extension is rejected (python-magic).
- [ ] Grid pagination and sorting work; pytest tests on sensitive endpoints (permissions above all).
- [ ] Deleting a score = deleting the file folder, with no orphans.

## M2: Conversion pipeline (1-2 weeks)

**Scope**
- Celery + Redis configured, background worker, states `pending → processing → ready/failed` with manual retry.
- Conversion task: `xvfb-run -a /usr/local/bin/mscore4.AppImage -o score.mxl original.mscz` subprocess, metadata extraction (title, composer, duration), PNG/webp first-page thumbnail, derived PDF export (universal fallback).
- Thumbnail: the generated first-page thumbnail (`scores.thumbnail_file_id`) can be replaced by the user with a custom one — online image URL or PNG/JPEG file upload (manager+).
- `generator_version` recorded on every derived file; library-wide regeneration command/script ("rescan").

**Validation criteria**
- [ ] Upload a `.mscz`: it moves to `ready` on its own, the derived files (`.mxl`, thumbnail, PDF) exist in the score folder, duration stored in the database.
- [ ] Upload a `.gp`/`.gpx`: same result.
- [ ] Upload a corrupted file: status `failed`, readable error message, manual retry works.
- [ ] Kill the worker mid-conversion: the score is left in an exploitable error state, no indefinite zombie.
- [ ] Delete a score's derived files then run the rescan: everything is regenerated, playlists/tags intact.
- [ ] An integration test runs a real conversion (marked slow, optional in CI).

## M3: Notation player (1-2 weeks)

**Scope**
- Player page: alphaTab loaded with the `.mxl`, alphaSynth + soundfont (General User GS / MuseScore General) served by the API.
- Transport bar (play/pause, position, tempo), playback cursor, automatic scrolling.
- Mixer: per-track mute/solo/volume.
- Per-user and per-score `playback_settings`.

**Validation criteria**
- [ ] Open a converted score: faithful rendering, audio playback synced with the cursor (no perceptible drift over a full piece).
- [ ] Per-track mute/solo effective during playback.
- [ ] Reload the page: playback settings restored for the user.
- [ ] A PDF score opened in the notation player is impossible (routing by type, no blank screen).
- [ ] Cross-browser manual test on Chrome and Firefox.

## M4: PDF player + release mechanics (1-2 weeks)

**Scope**
- PDF mode: PDF.js (react-pdf), native `<audio>` for MP3/OGG, manual page turning (keyboard, click, tap).
- `audio_tracks` table: associate several audio tracks with a PDF score, default track.
- MIDI associated with a PDF: read by alphaTab for mute/solo (`midi_channel_map` mapping).
- **Release mechanics** (channel-agnostic foundation, first slice — closes the gaps between `publication_channels.md` and the current code):
  - single source of truth for the version via `importlib.metadata` (the `0.1.0` is currently duplicated in `pyproject.toml` and `backend/lemoncello/api.py`);
  - `GET /health` extended to report version + PostgreSQL/Redis status (currently only `{"status": "ok"}`) — required by `install.sh`, the Proxmox script and the compose healthchecks;
  - SemVer tags driving a CI release workflow `.github/workflows/release.yml`: build wheel + sdist (the hatchling wheel target already exists in `pyproject.toml`) and attach them to a GitHub Release;
  - `docs/release.md`: the tag → artifacts procedure, CHANGELOG versioned section at each tag;
  - declared support matrix: **Debian 12+ and Ubuntu 24.04 LTS+** (align the README, which currently says Ubuntu 22.04+);
  - open decisions from `publication_channels.md` §7 settled here: wheel distributed via GitHub Releases only (public PyPI optional later), default local port 8000, dedicated venv (uv/pipx) for installs.

**Validation criteria**
- [ ] Open a PDF score without audio: silent reading, manual page turning via keyboard and click.
- [ ] With an associated MP3: audio playback, pause/resume, audio track switching.
- [ ] The same PDF with 2 audio tracks (play-back + full): switching without reloading the page.
- [ ] Mobile/tablet: tap to turn (test on touch screen or emulation).
- [ ] `git tag v0.x` triggers CI and produces a GitHub Release with wheel + sdist; the wheel installs and runs outside the repository tree, and `/health` reports the tagged version and the DB/Redis status.

## M5: OIDC compatibility (1 week)

**Scope**
- Generic OIDC client via authlib: discovery, Authorization Code + PKCE, token exchange, `sub` → user mapping.
- Auto-provisioning on first login, linking a local/OIDC account on the same `users` row.
- Server settings: `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`; OIDC disabled when unset; conditional SSO button; local account creation mandatory when OIDC is off. OIDC configuration is **env-only** — no runtime toggle in the admin UI (single configuration source, see M6 `/etc/lemoncello.env`).
- Registration gate: `ALLOW_LOCAL_REGISTRATION` setting (default `true`); when `false`, `POST /auth/register` returns 403 and the login page hides the create-account button. Local registration stays available whenever OIDC is off.
- Bootstrap rule: the first **local** account becomes the server admin; OIDC auto-provisioned accounts are always created as normal users (promotion to admin happens from the admin page, M7).

**Validation criteria**
- [ ] With a test IdP (Pocket-ID or Keycloak locally, disposable): SSO button visible, full flow, user auto-created on first login.
- [ ] Second login: account reused, no duplicate.
- [ ] Same user with local + OIDC account: both accesses lead to the same profile.
- [ ] OIDC not configured: no SSO button, local login works.
- [ ] IdP unavailable: clean error message, local login still functional.
- [ ] `ALLOW_LOCAL_REGISTRATION=false`: `POST /auth/register` → 403, no create-account button on the login page, local login still works (pytest + manual).
- [ ] First OIDC login creates a **non-admin** account; only the first local account is the bootstrap admin (pytest).

## M6: Deployment foundation + channel 1 — manual install (1 week)

Detailed directives in `publication_channels.md` (working reference for this milestone). The Python package never performs system administration; shell scripts contain no application logic.

**Scope**
- Operations CLI as a `[project.scripts]` entry point — `lemoncello serve | migrate | init-db | rescan | doctor` (the app is currently started with raw `uvicorn` / `alembic` / `celery` commands; the CLI wraps them, all operational logic lives in the package).
- `scripts/install.sh`: non-interactive, idempotent, flag-driven (`--env-file`, `--data-dir`, `--version`); `--upgrade` = DB backup → code update → Alembic migration → restart. Installs system packages (PostgreSQL, Redis, xvfb, fonts), MuseScore 4 through the official channel with the version tracked (linked to `generator_version`), the service user, and the systemd units `scripts/lemoncello-api.service` / `lemoncello-worker.service` (`EnvironmentFile=/etc/lemoncello.env`).
- `lemoncello doctor`: checks DB, Redis, MuseScore, fonts, `/data` permissions and config, with actionable error messages.
- Single configuration via `/etc/lemoncello.env`; symmetric layout (`/data` + env file) shared unchanged with the future channels.
- `docs/install-manual.md`; `publication_channels.md` promoted from working draft to reference doc.

**Validation criteria**
- [ ] Fresh unattended install on a throwaway **Debian 12** LXC and **Ubuntu 24.04** LXC: `install.sh` runs to a green `/health` (version + DB + Redis status).
- [ ] `--upgrade` tested across two consecutive tags (backup → migration → restart).
- [ ] Re-running `install.sh` is a no-op (idempotent).
- [ ] The wheel installs outside the repository tree; `lemoncello doctor` diagnoses a broken prerequisite with an actionable message.
- [ ] `docs/install-manual.md` followed by hand on a clean system.

## M7: Admin page & global permission levels (1 week)

Depends only on M5 (not on M6) — can run in parallel with M6. **Supersedes the per-library `guest/manager/owner` role model of M1**: a global user level replaces per-library write roles, and library visibility becomes an explicit grant list (default: every library visible to every user).

**Scope**
- Global user level on `users` (`guest` / `standard` / `admin`), migrated from the `is_admin` boolean (Alembic migration: `is_admin=true` → `admin`, others → `standard`).
  - **guest**: read-only on the site, including PDF download.
  - **standard**: guest + create libraries, upload scores, edit library/score metadata.
  - **admin**: standard + access to the admin page; always sees all libraries.
- Library visibility: by default every user sees every library; the admin page can restrict a library to an explicit list of users (admins always see all). Replaces the M1 rule "visibility = has a role on the library".
- Admin API + page (`/admin`, admin only): list users, promote/demote level (including admin — the M5 rule that only the first local account bootstraps as admin stays), delete a user (cascades: visibility grants, playback settings, syncs — no orphans), and the library × user visibility matrix.
- Frontend: `/admin` page with the user table (level editor, delete) and the visibility editor.

**Validation criteria**
- [ ] Role × endpoint matrix re-run on the 3 levels (pytest): guest read-only + download, 403 on create/upload/edit; standard creates libraries, uploads scores, edits metadata; admin-only endpoints 403 for guest/standard.
- [ ] Visibility: a user without a grant does not see the library in `GET /libraries` and gets 403 on its scores; no grant = visible by default; admin sees all libraries regardless.
- [ ] Admin page: promote a user to admin, demote, delete a user — rows and cascaded data gone, no orphans.
- [ ] Manual UI test of `/admin`; non-admin gets 403 on the page and on the admin API.

## Releases & publication channels (from M4 on)

Three publication channels, developed in the mandatory order **foundation → channel 1 → channel 2 → channel 3** (no installation logic ever duplicated between channels — everything goes through the foundation: `install.sh`, wheel, ops CLI, `/health`). Reference: `publication_channels.md`.

| Channel | Content | Milestone |
|---|---|---|
| Release mechanics | SemVer, single version source, `git tag` → GitHub Release + wheel/sdist (CI), `docs/release.md` | **M4** |
| 1 — manual install | `install.sh` + systemd units + ops CLI + `/health` + `doctor` + `docs/install-manual.md` | **M6** (after M5) |
| 2 — Proxmox community script | wrapper over channel 1 calling `install.sh` unattended; catalog submission only once the `lemoncello.env` format is frozen | **V2.5** |
| 3 — Docker Compose | `Dockerfile` + `compose.yaml` + GHCR publishing + CI image test — **deliberately reopens the v1 "no Docker" decision** | **V2+** |

Rules:
- One tag = all artifacts of the active channels (source release + wheel from M4; + Docker image from V2). A release never updates one channel without the others.
- The alpha (0.x) may break the config format; freeze it before the channel 2 catalog submission and the channel 3 `latest` image.
- Support matrix: Debian 12+ and Ubuntu 24.04 LTS+ (bare metal, VM or LXC).
- Concrete gaps vs. the current code, closed in M4 (release mechanics) and M6 (channel 1): `/health` lacks version and DB/Redis status; the version is duplicated in `pyproject.toml` and `api.py`; there is no `[project.scripts]` ops CLI; the wheel is buildable (hatchling) but no release workflow exists.

## V2 (after personal production rollout)

V2 is a **phase, not a version**: its milestones ship as 1.x SemVer tags. The `lemoncello.env` format is frozen before the publication channels 2/3 (see "Releases & publication channels"). Each V2 milestone is a vertical slice with the same three test levels as V1 (pytest + Swagger/UI scenario + deployment smoke test).

Note on tablature: no V2 milestone needed — alphaTab renders each staff in its **original mode** by default (tab staves as tab, standard staves as standard, a tab-only staff can still be shown as standard), and the derived `.mxl` already carries the tablature (`<tab>` elements). Just verify on a real converted `.gp` that tab staves render as tab.

### V2.1 — Download with format choice (depends on M1/M2) (a few days)

**Scope**
- `GET /scores/{id}/download-options` (any member): lists the files available for the score — the source file (`.mscz`/`.gpx`/`.gp`/`.gp5`/`.pdf`/`.midi`/`.mp3`/`.ogg`) and the derived files (`.mxl`, PDF export) — with a human-readable format label for each.
- Download itself reuses the existing authenticated `GET /scores/{id}/files/{file_id}/download`.
- Frontend: a **Download** button on the score card/detail; when several formats exist for the score, a menu lets the user pick (original MuseScore / Guitar Pro / MIDI, PDF export, MusicXML); a single available format downloads directly.
- Frontend: a dedicated one-click **Download PDF** button — the source PDF when the score is a PDF, otherwise the derived `pdf_export` — in addition to the format menu.

**Validation criteria**
- [ ] PDF-only score: one click downloads the PDF.
- [ ] Converted `.mscz`: the menu offers the original `.mscz`, the `.mxl`, and the PDF export; each downloads correctly.
- [ ] Non-member gets 403 on both endpoints; pytest coverage on the options listing and permissions.

### V2.2 — Automatic page turning during PDF audio playback (depends on M4) (1 week)

**Scope**
- `page_syncs` table (composite PK `score_id` + `audio_track_id` + `page_number`, `time_seconds`, `set_by`) + Alembic migration.
- API to read/write the syncs of a score; UI in the PDF player: a "this page starts here" button during audio playback, list/edit of the syncs.
- Automatic page turning follows the audio position during playback; manual page turning still possible (override). Syncs are set by pausing the audio at the right moment and clicking "this page starts here" — no waveform display (deliberately dropped: overkill for that workflow).

**Validation criteria**
- [ ] Set syncs during playback → reload → syncs persist and the correct page turns automatically at each timecode.
- [ ] Manual page turning overrides the automatic one without breaking the syncs.
- [ ] pytest on the syncs CRUD + permissions; manual scenario in the PDF player.

### V2.3 — Metadata scraping (depends on M1) (1-2 weeks)

**Scope**
- **IMSLP first** (score-level metadata: composer, work title, opus…), then MusicBrainz (recording-level metadata).
- Triggered by a manager+ from the score edition UI; results shown as a **preview before applying**; never overwrites a non-empty field without explicit confirmation.

**Validation criteria**
- [ ] Search IMSLP by title/composer → preview → apply fills the empty metadata fields; existing fields untouched without confirmation.
- [ ] MusicBrainz lookup works on a known recording; pytest with mocked HTTP responses; manual scenario in the UI.

### V2.4 — ASCII tab import with optional MIDI duration sync (depends on M2) (1-2 weeks)

**Scope**
- New source format `ascii_tab` (`.txt`) accepted at upload, stored as the source file, converted by the worker like other notation formats.
- The worker parses the ASCII tab and generates **MusicXML with `<tab>` notation**, then the existing MuseScore subprocess produces the `.mxl` — the notation player (M3) is unchanged. A MIDI parsing library (e.g. `mido`) is added to the backend dependencies.
- Durations: ASCII tabs rarely carry reliable durations. Alone, the tab converts with default durations. **If a MIDI file of the same piece is provided** (uploaded alongside), the MIDI supplies exact pitches and durations:
  - per-measure alignment: tab measure *i* ↔ MIDI measure *i* (measures assumed to have equal duration; start-measure offset configurable, default 1) — temporal realignment at every bar line;
  - per-measure equivalence check: tab notes are matched to MIDI notes by pitch (`tuning[string] + fret == midi_note_number`). Note the asymmetry is deliberate: MIDI→tab is not unique (same pitch on several strings/frets), so the tab is the reference for string/fret and the MIDI only for timing;
  - **fallback on partial match, no hard fail**: if a majority of the notes of a measure match (minor differences — e.g. a duplicated note — tolerated), the measure is accepted and the divergence is recorded as a warning in the score metadata (which measures, which notes); durations still come from the MIDI, aligned in order. Only a systematic mismatch (majority of notes diverging) sends the score to `failed` with a readable per-measure error (manual retry after correction). The tab can also be imported alone with default durations.

**Validation criteria**
- [ ] Upload a real ASCII tab alone: converts to `ready`, renders in the notation player with default durations.
- [ ] Upload an ASCII tab + the MIDI of the same piece: per-measure pitch equivalence passes, durations come from the MIDI, the playback cursor stays in sync.
- [ ] ASCII tab + MIDI with a few minor divergences (e.g. one duplicated note in one measure): conversion succeeds, the divergence appears as a warning in the score metadata.
- [ ] Deliberate massive mismatch (wrong MIDI): `failed` with a readable per-measure error.
- [ ] pytest with small fixtures (a tiny ASCII tab + a tiny MIDI generated in the test, including the partial-match fallback case).

### V2.5 — Publication channels 2 & 3 (depends on M6)

**Scope**
- Channel 2 (Proxmox community script); channel 3: Docker Compose (`Dockerfile` + `compose.yaml` + GHCR publishing + CI image test) — **deliberately reopens the v1 "no Docker" decision**; MuseScore stays a subprocess inside the image (GPL containment unchanged).
- Deliverables and Definition of Done per `publication_channels.md` §4-§5.

**Validation criteria**
- [ ] Proxmox: one command creates the CT and installs Lemoncello unattended via `install.sh`.
- [ ] Docker: `compose up` → green `/health` → score upload → conversion OK; image published to GHCR on tag.

---

## Identified risks and mitigations

| Risk | Milestone | Mitigation |
|---|---|---|
| MuseScore CLI fails silently on some files | M2 | Always check the output file exists, not the exit code; log full stderr into `failed` |
| alphaSynth audio fidelity insufficient to the ear | M3 | Test early with a real piece; MuseScore General soundfont as first choice |
| Conversion performance on large volumes | M2 | Bounded Celery concurrency, a single `xvfb-run -a` at a time initially |
| `library_roles` permissions complex to test | M1 | Parametrized tests by role × endpoint from M1, no late catch-up |

## Global validation criteria (every milestone)

1. `uv run pytest` green; lint green.
2. `alembic upgrade head` applies on the previous milestone's database (migration, not recreation).
3. The milestone's manual scenario executed successfully on the WSL environment.
4. Documentation: each milestone adds its section to `docs/` (install, API, procedures).
5. From M4 on: a `git tag` produces all artifacts of the active publication channels (source release + wheel; + Docker image from V2) and CI stays green.
