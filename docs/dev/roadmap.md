# Lemoncello — Development Roadmap

> Milestone-based implementation plan, derived from the technical report (§5, development phases). Each milestone is a **vertical slice**: it delivers a feature testable end to end (upload → storage → API → UI), never an isolated brick.

> **Current status (2026-12-29)**: M0 through M12 are delivered; M13 and M14 are planned. The checkboxes below preserve the original acceptance criteria and are not, by themselves, the delivery status. Delivered deviations and current scopes are stated in the milestone notes and in each `mX-verification.md` guide.

| Milestone | Current status | Reference |
|---|---|---|
| M0 | Delivered | `m0-verification.md` |
| M1 | Delivered; later permission decisions superseded by M5/M7 | `m1-verification.md`, `m7-verification.md` |
| M2 | Delivered with the current native-format pipeline | `m2-verification.md` |
| M3 | Delivered | `m3-verification.md` |
| M4 | Delivered | `m4-verification.md` |
| M5 | Delivered with bootstrap-only local registration | `m5-verification.md` |
| M6 | Delivered; manual installs tested on Debian 12/13 and Ubuntu 24.04/26.04 | `m6-verification.md` |
| M7 | Delivered | `m7-verification.md` |
| M8 | Delivered | `m8-verification.md` |
| M9 | Delivered; static, manual and real-Proxmox evidence remain distinct in the guide | `m9-verification.md` |
| M10 | Delivered with the documented user-approved deviations | `m10-verification.md` |
| M11 | Delivered | `m11-verification.md` |
| M12 | Delivered with persistent per-user offline packages | `m12-verification.md` |
| M13 | Planned | Scope below |
| M14 | Planned | Scope below |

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
  M4 --> M8["M8 download with format choice, automatic PDF page turning"]
  M6 --> M8
  M7 --> M8
  M8 --> M9["M9 Proxmox community script and Docker publication channels"]
  M9 --> M10["M10 Metadata enrichment"]
  M9 --> M11["M11 Installable PWA shell"]
  M11 --> M12["M12 Read-only offline downloads"]
  M9 --> M13["M13 Online annotations"]
  M12 --> M14["M14 Offline annotations and synchronization"]
  M13 --> M14
```

---

## M0: Project foundation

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

> **Current delivered scope**: M5 and M7 supersede the initial registration and per-library role rules. Local registration is bootstrap-only, global user levels are `guest`/`standard`/`admin`, and restricted-library visibility uses explicit user grants. See `m5-verification.md` and `m7-verification.md`.

**Validation criteria**
- [ ] Create an account, log in, log out; a user sees only the libraries they are authorized for (automated + manual test).
- [ ] Upload a PDF and a `.mscz`: rows in the database, files on disk at the expected tree (`/data/libraries/...`), status `pending`.
- [ ] Upload the same file twice: duplicate detected via checksum.
- [ ] A file with a fake extension is rejected (python-magic).
- [ ] Grid pagination and sorting work; pytest tests on sensitive endpoints (permissions above all).
- [ ] Deleting a score = deleting the file folder, with no orphans.

## M2: Conversion pipeline

**Scope**
- Celery + Redis configured, background worker, states `pending → processing → ready/failed` with manual retry.
- Conversion task: `xvfb-run -a /usr/local/bin/mscore4.AppImage -o score.mxl original.mscz` subprocess, metadata extraction (title, composer, duration), PNG/webp first-page thumbnail, derived PDF export (universal fallback).
- Thumbnail: the generated first-page thumbnail (`scores.thumbnail_file_id`) can be replaced by the user with a custom one — online image URL or PNG/JPEG file upload (manager+).
- `generator_version` recorded on every derived file; library-wide regeneration command/script ("rescan").

> **Current delivered scope**: only `.mscz` files are converted to derived MusicXML (`.mxl`). Guitar Pro, MusicXML and alphaTex files are read directly by alphaTab; Capella files are read directly by alphaTab. MIDI audio is rendered to MP3 where required. No PDF or first-page thumbnail is generated automatically; custom covers come from user upload or the confirmed M10 enrichment flow. The original criteria that require Guitar Pro conversion, automatic PDF exports or automatic thumbnails are obsolete.

**Validation criteria**
- [ ] Upload a `.mscz`: it moves to `ready` on its own, the derived files (`.mxl`, thumbnail, PDF) exist in the score folder, duration stored in the database.
- [ ] Upload a `.gp`/`.gpx`: same result.
- [ ] Upload a corrupted file: status `failed`, readable error message, manual retry works.
- [ ] Kill the worker mid-conversion: the score is left in an exploitable error state, no indefinite zombie.
- [ ] Delete a score's derived files then run the rescan: everything is regenerated, playlists/tags intact.
- [ ] An integration test runs a real conversion (marked slow, optional in CI).

## M3: Notation player

**Scope**
- Player page: alphaTab loaded with the `.mxl`, alphaSynth + soundfont (General User GS / MuseScore General) served by the API.
- Transport bar (play/pause, position, tempo), playback cursor, automatic scrolling.
- Mixer: per-track mute/solo/volume.
- Per-user and per-score `playback_settings`.

> **Current delivered scope**: alphaTab reads derived `.mxl` files and supported native notation formats directly. The player is not limited to files converted during M2.

**Validation criteria**
- [ ] Open a converted score: faithful rendering, audio playback synced with the cursor (no perceptible drift over a full piece).
- [ ] Per-track mute/solo effective during playback.
- [ ] Reload the page: playback settings restored for the user.
- [ ] A PDF score opened in the notation player is impossible (routing by type, no blank screen).
- [ ] Cross-browser manual test on Chrome and Firefox.

## M4: PDF player + release mechanics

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

> **Current delivered scope**: MIDI audio associated with a PDF is rendered to MP3 by the worker, then played through the native audio element; it is not read by alphaTab for mute/solo. The release mechanics in this milestone are delivered. The application venv uses Python 3.14, auto-managed and isolated by `uv`. Users do not need to install Python 3.14; the manual bootstrap only needs an available Python interpreter, regardless of version.

**Validation criteria**
- [ ] Open a PDF score without audio: silent reading, manual page turning via keyboard and click.
- [ ] With an associated MP3: audio playback, pause/resume, audio track switching.
- [ ] The same PDF with 2 audio tracks (play-back + full): switching without reloading the page.
- [ ] Mobile/tablet: tap to turn (test on touch screen or emulation).
- [ ] `git tag v0.x` triggers CI and produces a GitHub Release with wheel + sdist; the wheel installs and runs outside the repository tree, and `/health` reports the tagged version and the DB/Redis status.

## M5: OIDC compatibility

**Scope**
- Generic OIDC client via authlib: discovery, Authorization Code + PKCE, token exchange, `sub` → user mapping.
- Auto-provisioning on first login, linking a local/OIDC account on the same `users` row.
- Server settings: `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`; OIDC disabled when unset; conditional SSO button; local account creation mandatory when OIDC is off. OIDC configuration is **env-only** — no runtime toggle in the admin UI (single configuration source, see M6 `/etc/lemoncello.env`).
- Registration gate: `ALLOW_LOCAL_REGISTRATION` setting (default `true`); when `false`, `POST /auth/register` returns 403 and the login page hides the create-account button. Local registration stays available whenever OIDC is off.
- Bootstrap rule: the first **local** account becomes the server admin; OIDC auto-provisioned accounts are always created as normal users (promotion to admin happens from the admin page, M7).

> **Current delivered scope**: local self-registration is bootstrap-only. After the first local administrator exists, accounts are created by an admin; `HIDE_LOCAL_LOGIN=true` can hide the local form when OIDC is configured. The earlier `ALLOW_LOCAL_REGISTRATION` gate and always-available registration criteria are obsolete.

**Validation criteria**
- [ ] With a test IdP (Pocket-ID or Keycloak locally, disposable): SSO button visible, full flow, user auto-created on first login.
- [ ] Second login: account reused, no duplicate.
- [ ] Same user with local + OIDC account: both accesses lead to the same profile.
- [ ] OIDC not configured: no SSO button, local login works.
- [ ] IdP unavailable: clean error message, local login still functional.
- [ ] `ALLOW_LOCAL_REGISTRATION=false`: `POST /auth/register` → 403, no create-account button on the login page, local login still works (pytest + manual).
- [ ] First OIDC login creates a **non-admin** account; only the first local account is the bootstrap admin (pytest).

## M6: Deployment foundation + channel 1 — manual install

Detailed directives in `publication_channels.md` (reference doc). The Python package never performs system administration; shell scripts contain no application logic.

**Scope**
- Operations CLI as a `[project.scripts]` entry point — `lemoncello serve | migrate | init-db | rescan | doctor` (the app is currently started with raw `uvicorn` / `alembic` / `celery` commands; the CLI wraps them, all operational logic lives in the package).
- `scripts/install.sh`: non-interactive, idempotent, flag-driven (`--env-file`, `--data-dir`, `--version`); `--upgrade` = DB backup → code update → Alembic migration → restart. Installs system packages (PostgreSQL, Redis, xvfb, fonts), MuseScore 4 through the official channel with the version tracked (linked to `generator_version`), the service user, and the systemd units `scripts/lemoncello-api.service` / `lemoncello-worker.service` (`EnvironmentFile=/etc/lemoncello.env`).
- `lemoncello doctor`: checks DB, Redis, MuseScore, fonts, `/data` permissions and config, with actionable error messages.
- Single configuration via `/etc/lemoncello.env`; symmetric layout (`/data` + env file) shared unchanged with the future channels.
- `docs/install-manual.md`; `publication_channels.md` promoted from working draft to reference doc.

> **Current delivered scope**: the manual installation tests have been completed on **Debian 12 and 13** and **Ubuntu 24.04 and 26.04**. Application environments use **Python 3.14**, auto-managed and isolated by `uv` or included in the Docker image; no host Python 3.14 is required.

**Validation criteria**
- [ ] Fresh unattended install on a throwaway **Debian 12** LXC and **Ubuntu 24.04** LXC: `install.sh` runs to a green `/health` (version + DB + Redis status).
- [ ] `--upgrade` tested across two consecutive tags (backup → migration → restart).
- [ ] Re-running `install.sh` is a no-op (idempotent).
- [ ] The wheel installs outside the repository tree; `lemoncello doctor` diagnoses a broken prerequisite with an actionable message.
- [ ] `docs/install-manual.md` followed by hand on a clean system.

## M7: Admin page, global permission levels & user profile

Depends only on M5 (not on M6) — can run in parallel with M6. **Supersedes the per-library `guest/manager/owner` role model of M1**: a global user level replaces per-library write roles, and library visibility becomes an explicit grant list (default: every library visible to every user).

**Scope**
- Global user level on `users` (`guest` / `standard` / `admin`), migrated from the `is_admin` boolean (Alembic migration: `is_admin=true` → `admin`, others → `standard`).
  - **guest**: read-only on the site, including PDF download.
  - **standard**: guest + create libraries, upload scores, edit library/score metadata.
  - **admin**: standard + access to the admin page; always sees all libraries.
- Library visibility: first local user is admin and sees all librarires. By default, every newly created user after that is a guest and sees every library at first; the admin page can restrict a library to an explicit list of users (admins always see all), and can promote users to standard or admin level. Replaces the M1 rule "visibility = has a role on the library".
- Admin API + page (`/admin`, admin only): list users, promote/demote level (including admin — the M5 rule that only the first local account bootstraps as admin stays), delete a user (cascades: visibility grants, playback settings, syncs — no orphans), create a local user, and the library × user visibility matrix.
- Profile API + page (`/profile`, all users): see user level, can change visible user name and preferences (list to be defined).
- Frontend: `/admin` page with the user table (level editor, delete) and the visibility editor, `/profile` page with the user profile to change name and preferences.
- Name of user at the top right of the page becomes a button which open a contextual menu. "Profile" and "Sign out" entries in this menu for guest / standard users. Additional entry "Administration" between "Profile" and "Sign out" only visible for admin to access admin page.

**Validation criteria**
- [ ] Role × endpoint matrix re-run on the 3 levels (pytest): guest read-only + download, 403 on create/upload/edit; standard creates libraries, uploads scores, edits metadata; admin-only endpoints 403 for guest/standard.
- [ ] Visibility: a user without a grant does not see the library in `GET /libraries` and gets 403 on its scores; no grant = visible by default; admin sees all libraries regardless.
- [ ] Admin page: promote a user to standard / admin, demote, delete a user — rows and cascaded data gone, no orphans, create a local user.
- [ ] Profile page: change user name, change preferences.
- [ ] Manual UI test of `/admin`; non-admin gets 403 on the page and on the admin API.
- [ ] Manual UI test of `/profile`.

## M8: Download with format choice & Automatic page turning during PDF audio playback

**Scope**
- `GET /scores/{id}/download-options` (any member): lists the files available for the score — the source file (`.mscz`/`.gpx`/`.gp`/`.gp5`/`.pdf`/`.midi`/`.mp3`/`.ogg`) and the derived files (`.mxl`, PDF export) — with a human-readable format label for each.
- Download itself reuses the existing authenticated `GET /scores/{id}/files/{file_id}/download`.
- Frontend: a **Download** button on the score card/detail; when several formats exist for the score, a menu lets the user pick (original MuseScore / Guitar Pro / MIDI, PDF export, MusicXML); a single available format downloads directly.
- Frontend: a dedicated one-click **Download PDF** button — the source PDF when the score is a PDF, otherwise the derived `pdf_export` — in addition to the format menu.
- `page_syncs` table (composite PK `score_id` + `audio_track_id` + `page_number`, `time_seconds`, `set_by`) + Alembic migration.
- API to read/write the syncs of a score; UI in the PDF player: a "this page starts here" button during audio playback, list/edit of the syncs.
- Automatic page turning follows the audio position during playback; manual page turning still possible (override). Syncs are set by pausing the audio at the right moment and clicking "this page starts here" — no waveform display (deliberately dropped: overkill for that workflow).

> **Current delivered scope**: authenticated downloads and automatic PDF page turning are delivered. The exact available download options are documented in `m8-verification.md`; the original scope list is not evidence that every listed option exists.

**Validation criteria**
- [ ] PDF-only score: one click downloads the PDF.
- [ ] Converted `.mscz`: the menu offers the original `.mscz`, the `.mxl`, and the PDF export; each downloads correctly.
- [ ] Non-member gets 403 on both endpoints; pytest coverage on the options listing and permissions.
- [ ] Set syncs during playback → reload → syncs persist and the correct page turns automatically at each timecode.
- [ ] Manual page turning overrides the automatic one without breaking the syncs.
- [ ] pytest on the syncs CRUD + permissions; manual scenario in the PDF player.

## M9: Publication channels 2 & 3 (depends on M6)

**Scope**
- Channel 2 (Proxmox community script); channel 3: Docker Compose (`Dockerfile` + `compose.yaml` + GHCR publishing + CI image test) - MuseScore stays a subprocess inside the image (GPL containment unchanged).
- Deliverables and Definition of Done per `publication_channels.md` §4-§5.

**Validation criteria**
- [ ] Proxmox: one command creates the CT and installs Lemoncello unattended via `install.sh`.
- [ ] Docker: `compose up` → green `/health` → score upload → conversion OK; image published to GHCR on tag.

## M10: Metadata enrichment (depends on M1) (1-2 weeks)

**Scope**
- Enrich only the existing user-editable fields `title`, `composer`, `genre` and `instruments`. `composer` is a functional **artist/composer** field: composer for classical music, artist or group for modern music. Do not add a `year` field.
- **MusicBrainz first**, limited to `title` and `composer`:
  - classical: search a **Work** and use its title and explicit composer relationship;
  - modern: search a **Recording** and use its title and artist credit;
  - show the entity type and the proposed value for each field so that performer and composer are not silently confused.
- `genre` and `instruments` remain manual in this milestone. Do not automatically import MusicBrainz genre tags or turn recording performers/tablature tracks into score instrumentation.
- Triggered by a user with metadata-edit permission (`standard` or `admin`) from the score edition UI; results shown as a **preview before applying**; never overwrites a non-empty field without explicit confirmation.
- No external links, score/file import or download, and no new Work/Recording/Edition tables. IMSLP is only a possible later classical prototype for `title` and `composer`; Songsterr is excluded while external links are out of scope.
- MusicBrainz API constraints: contactable `User-Agent`, at most one request/second on average per IP, handle 503 responses, and no periodic polling.

> **Scope change (user decision, post-implementation)**: the delivered M10 goes
> beyond the plan above on two points, at the user's explicit request after
> testing: (1) `genre` is enriched for **recordings** from the release-group
> tags (top genres by count; often absent on MusicBrainz — the field then
> stays empty), and the **cover image** of the release-group (Cover Art
> Archive) can be applied as the score's custom thumbnail — both still
> previewed and confirmation-gated like the other fields; (2) the modern
> recording search sends **all the information already known about the song**
> in one user action: the title (input up to the first comma, so an artist
> typed after a comma does not pollute the exact title phrase) plus the known
> artist — hint typed after the comma, user's composer field, or composer
> extracted from the original file — **resolved server-side to its MBID via
> MusicBrainz's fuzzy artist search** (a raw `artistname:` phrase needs the
> exact punctuation: « Blink 182 » matches nothing while the artist is
> « blink‐182 ») and applied as an `arid:` constraint, with fallbacks (title
> alone, then free text). Results are **sorted by artist, then by variant
> type (Album versions first), then by year ascending within each type**
> (oldest first — the original take surfaces at the top of each artist
> group), tagged by variant (album/single/EP/compilation/live/remix/other),
> and the album name displayed. Every recording query also carries
> `status:Official` (bootlegs excluded — on Radiohead « No Surprises » the 271
> raw matches drown the OK Computer take under bootleg live albums) and is
> paginated (windows of 100, up to 3 pages) so a relevant take is not missed
> past the first window. `instruments`
> remains manual, and no external link, score file or `year` value is added —
> those planned limits still hold. See `docs/dev/m10-verification.md` for the
> delivered behavior.

**Validation criteria**
- [ ] Classical Work search → preview → apply fills empty `title`/`composer` fields; existing values remain untouched without explicit confirmation.
- [ ] Modern Recording search → preview → apply fills empty `title`/`composer` fields with the recording title and artist credit.
- [ ] `genre` and `instruments` remain manually editable and are not changed by the enrichment flow.
- [ ] The flow adds no external link, score file or `year` value to the score.
- [ ] Pytest with mocked HTTP responses covers Work/Recording mapping, field-preservation rules, permissions, rate limiting and 503 handling; the manual UI scenario passes.
- [ ] The complete global quality gate remains green and blocking.

## M11: Installable PWA shell

**Scope**
- Installable application shell independent of the business model: manifest, icons and static service worker.
- Application update management.
- Production verification of alphaTab/PDF.js assets and their workers.
- External prerequisite: the reverse proxy and HTTPS remain the user's responsibility and are not integrated into the project. Document that PWA installation and the service worker require a secure context and are unavailable in production without user-provided HTTPS, except for localhost development.
- No score package and no business IndexedDB schema at this stage.
- If worker behavior with a service worker is uncertain, build a disposable prototype before M12 rather than merging a production abstraction that is not yet needed.

> **Current delivered scope**: the installers bundle nginx to serve the SPA and proxy the loopback API on the LAN port. This does not provide public TLS: the user still supplies the public reverse proxy, HTTPS, domain name and upload policy. M12 adds the offline package layer on top of this shell.

**Validation criteria**
- [ ] The app can be installed behind a user-provided HTTPS reverse proxy with the expected manifest and icons.
- [ ] The static service worker serves the shell and assets, and an application update is managed correctly.
- [ ] The documentation states the external HTTPS/reverse-proxy prerequisite and the unavailability of PWA features without HTTPS; no proxy or TLS configuration is added to the application.
- [ ] alphaTab/PDF.js assets and workers work in the production build with the service worker enabled.
- [ ] No score package or business IndexedDB schema is introduced, and the complete global quality gate remains green.

## M12: Read-only offline downloads

**Scope**
- Explicit download, one score at a time.
- Offline reading of files and annotations already visible to the user; local modification is excluded.
- Data isolated per user and purged at logout.
- Online reconnection when the JWT expires.
- Manual package deletion.
- Automatic updates of online modifications.
- Background downloads.

> **Current delivered scope (user decision)**: offline packages are isolated per user but are **not purged at logout**. They remain on the device and locked to the account; manual deletion is available per package and through "delete all offline scores". An expired JWT preserves offline reading and triggers reconnection when the app returns online. The original purged-at-logout criterion is therefore superseded.

**Validation criteria**
- [ ] A user can explicitly download one score and read its files and visible annotations offline.
- [ ] Downloaded data is isolated between users and purged at logout.
- [ ] An expired JWT triggers the online reconnection flow.
- [ ] Manual package deletion removes the downloaded data.
- [ ] Online modifications are automatically reflected in the downloaded data, and a background download can complete and be read offline.
- [ ] No offline modification is introduced, and the complete global quality gate remains green.

## M13: Online annotations

**Scope**
- Before coding, settle and document the structuring decisions: private and/or shared visibility; who can create, read, update and delete; and the PDF and alphaTab anchor formats.
- Build the PostgreSQL schema and API for online PDF and alphaTab annotations according to those decisions.
- If both private and shared visibility are retained, design them immediately in one table and in the authorization queries. Adding them later would require a migration and a permission rewrite.
- The anchor model can be JSONB validated by Pydantic, with two concrete variants: PDF and notation.
- Mutualize the automated permission tests; each reader adds only a manual anchor-positioning scenario.
- Outside the initial scope: replies and discussions, real time, freehand drawing, mentions and notifications, and offline modification.

**Validation criteria**
- [ ] The visibility, CRUD permission matrix and anchor-format decisions are documented before implementation.
- [ ] The PostgreSQL migration applies and the API supports the annotation lifecycle for the chosen visibility rules.
- [ ] The mutualized automated permission tests cover every decided create/read/update/delete rule.
- [ ] Pydantic validates both anchor variants, and the manual positioning scenario passes in each reader with stable anchors after reload.
- [ ] The complete global quality gate remains green and blocking.

## M14: Offline annotations and synchronization

**Scope**
- Add offline annotations and synchronization.
- Define the conflict-resolution strategy before choosing or building the synchronization mechanism.
- No generic outbox or other specific synchronization mechanism is prescribed at this stage.

**Validation criteria**
- [ ] The conflict-resolution strategy is documented, including concurrent online and offline changes.
- [ ] The manual offline-annotation and synchronization scenario follows that strategy.
- [ ] Conflict cases resolve according to the documented rules without violating annotation permissions.
- [ ] The complete global quality gate remains green and blocking.

## Releases & publication channels

Three publication channels, developed in the mandatory order **foundation → channel 1 → channel 2 → channel 3** (no installation logic ever duplicated between channels — everything goes through the foundation: `install.sh`, wheel, ops CLI, `/health`). Reference: `publication_channels.md`.

| Channel | Content | Milestone |
|---|---|---|
| Release mechanics | SemVer, single version source, `git tag` → GitHub Release + wheel/sdist (CI), `docs/release.md` | **M4** |
| 1 — manual install | `install.sh` + systemd units + ops CLI + `/health` + `doctor` + `docs/install-manual.md` | **M6** (after M5) |
| 2 — Proxmox community script | wrapper over channel 1 calling `install.sh` unattended; catalog submission only once the `lemoncello.env` format is frozen | **M9** |
| 3 — Docker Compose | `Dockerfile` + `compose.yaml` + GHCR publishing + CI image test | **M9** |

Rules:
- One tag = all artifacts of the active channels (source release + wheel from M4; + Docker image from M9). A release never updates one channel without the others.
- The `lemoncello.env` format may still evolve. Its freeze remains planned for a **future version**, before any Proxmox catalog submission and before `latest` is treated as a stable channel. Catalog submission is not current work while the project is too young.
- Support matrix: Debian 12+ and Ubuntu 24.04 LTS+ (bare metal, VM or LXC). Manual installs have been tested on Debian 12/13 and Ubuntu 24.04/26.04. Application environments use Python 3.14, auto-managed and isolated by `uv` or included in the Docker image. No host Python 3.14 is required; the manual bootstrap only needs an available Python interpreter, regardless of version.
- The release-mechanics and channel-1 gaps originally listed here were closed in M4 and M6. See the current status table above and the M4/M6 verification guides rather than treating those historical gaps as current.

## Global validation criteria (every milestone)

1. `uv run pytest` green; lint green.
2. `alembic upgrade head` applies on the previous milestone's database (migration, not recreation).
3. The milestone's manual scenario executed successfully in the appropriate environment: WSL for development milestones, or the clean target OS/deployment channel for installation milestones.
4. Documentation: each milestone adds its section to `docs/` (install, API, procedures).
5. From M4 on: a `git tag` produces all artifacts of the active publication channels (source release + wheel; + Docker image from M9) and CI stays green.
