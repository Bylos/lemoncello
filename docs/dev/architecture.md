# Lemoncello: technical report (source of truth)

**Validated scope**: sheet music libraries, authentication, PDF/MuseScore/Guitar Pro reader, synchronized audio playback. Score editing is out of scope.

**Validated pipeline**: `.mscz` converted to internal MusicXML via MuseScore (original file kept, on-demand full library regeneration supported); Guitar Pro files (`.gp`/`.gpx`/`.gp5`, GP3-GP8) read **directly** by alphaTab — never converted, because the MuseScore conversion flattens tablature into standard notation; on-the-fly audio rendering via alphaTab/alphaSynth (MuseScore, Guitar Pro, MIDI); direct MP3 playback for PDFs.

## 1. Architecture overview

```mermaid
flowchart LR
  subgraph Client["Browser"]
    UI["React frontend (libraries, views, filters)"]
    Player["Player: alphaTab / PDF.js"]
    Synth["alphaSynth (WASM) + soundfont"]
  end
  subgraph Server["Python backend"]
    API["FastAPI (REST)"]
    Auth["OIDC client + local accounts"]
    Jobs["Celery / workers"]
    Convert["MuseScore headless conversion (.mxl)"]
  end
  DB[("PostgreSQL")]
  FS[("File storage: originals + derived")]
  API --> DB
  API --> FS
  Jobs --> FS
  Jobs --> DB
  UI --> API
  Player --> API
  Player --> Synth
```

**Guiding principles**

- The internal pivot format is **compressed MusicXML (.mxl)**: a single rendering engine, a single track model, uniform metadata.
- Sound is produced **in the browser** (alphaSynth WASM) for everything notation- or MIDI-based: synchronization by construction, native mute/solo, no server-side transcoding.
- Every derived file is **regenerable** from the original: originals are the source of truth, derived files are a cache.

## 2. Data model

### 2.1. Entity-relationship diagram

```mermaid
erDiagram
  USER ||--o{ LIBRARY_ROLE : "has a role"
  LIBRARY ||--o{ LIBRARY_ROLE : "contains via role"
  LIBRARY ||--o{ SCORE : "contains"
  SCORE ||--o{ SOURCE_FILE : "has original"
  SCORE ||--o{ DERIVED_FILE : "has derived (0-n per type)"
  SCORE ||--o{ AUDIO_TRACK : "associates audio"
  SCORE ||--o{ METADATA : "carries"
  USER ||--o{ PLAYLIST : "creates"
  PLAYLIST ||--o{ PLAYLIST_ITEM : "lists"
  SCORE ||--o{ PLAYLIST_ITEM : "referenced by"
  SCORE ||--o{ PAGE_SYNC : "synchronizes (PDF)"
```

### 2.2. Main tables

#### `users`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| email | CITEXT UNIQUE | |
| password_hash | TEXT NULL | NULL for a 100% OIDC account |
| display_name | TEXT | |
| is_admin | BOOLEAN | library and account management |
| oidc_subject | TEXT NULL | `sub` from the OIDC provider |
| preferences | JSONB | default view (list/grid/carousel), theme, etc. |

#### `libraries`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| name | TEXT UNIQUE | "Piano", "Orchestra", "Rock"... |
| description | TEXT | |
| cover_file_id | FK files NULL | cover image |
| created_at / updated_at | TIMESTAMPTZ | |

#### `library_roles`

> **Superseded**: the per-library `guest/manager/owner` roles are replaced by a
> global user level on `users` (`guest`/`standard`/`admin`) plus a library visibility
> grant list (`library_user_grants`, `libraries.is_restricted`) — see
> `docs/dev/m7-verification.md`.

**Validated model: shared library, media-server style (Jellyfin/Kavita)**, no personal collections. `(library_id, user_id, role)` with:

- `guest`: read-only (browsing, playback, personal playlists and favourites), **no upload, no modification**;
- `manager`: everything a guest can do, **plus score upload, metadata editing, audio track management and triggering regeneration**;
- `owner`: full library management, including assigning roles to other users;
- server admin (`users.is_admin`): all rights on all libraries.

A user only sees the libraries where they have a role (or is admin). Upload rights are therefore granted per library via the `manager` role.

#### `scores`

Central entity: a logical score, independent of its files.

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| library_id | FK libraries | |
| title | TEXT | extracted from the file at import, editable |
| composer | TEXT NULL | editable artist/composer: composer for classical works, artist or group for modern music |
| genre / instruments / tags | TEXT[] or via a `tags` table | grid filters |
| duration_seconds | INT NULL | computed at conversion |
| difficulty | SMALLINT NULL | optional metadata |
| thumbnail_file_id | FK files | optional custom user-uploaded thumbnail |
| status | ENUM | `pending`, `processing`, `ready`, `failed` |
| metadata | JSONB | anything from the file without a dedicated column |

**Why separate `scores` from files**: a logical score has an original and a derived MusicXML file (PDF export on demand). Library regeneration replaces derived files without touching the entity or the playlists, tags and playback settings.

#### `source_files` (originals)

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| score_id | FK scores | |
| format | ENUM | `mscz`, `gpx`, `gp`, `gp5`, `pdf`, `midi`, `mp3`... |
| storage_path | TEXT | `/libraries/{id}/scores/{id}/original.{ext}` |
| checksum_sha256 | TEXT | deduplication, duplicate detection at upload |
| filename_original | TEXT | original filename shown to the user |
| size_bytes | BIGINT | |
| uploaded_by / uploaded_at | | traceability |

#### `derived_files` (regenerable derivatives)

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| score_id | FK scores | |
| kind | ENUM | `musicxml` (conversion), `pdf_export` (on-demand export) |
| storage_path | TEXT | same folder as the original |
| generated_at | TIMESTAMPTZ | |
| generator_version | TEXT | converter version, to invalidate the cache on upgrades |

#### `audio_tracks` (associated audio, notably for PDFs)

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| score_id | FK scores | |
| label | TEXT | "Piano", "Accompaniment", "Full version"... |
| format | ENUM | `mp3`, `ogg`, `midi` |
| storage_path | TEXT | |
| is_default | BOOLEAN | several audio tracks possible for one PDF |
| midi_channel_map | JSONB NULL | for MIDI: mapping of tracks to instrument names, for the mixer |

A PDF score without an audio track is simply read silently with manual page turning. Several audio tracks per score (e.g. play-along + metronome).

#### `page_syncs` (M8): page → timecode annotation for PDFs)

| Field | Type | Notes |
|---|---|---|
| score_id + audio_track_id + page_number | composite PK | |
| time_seconds | NUMERIC(8,3) | audio start of the page |
| set_by | FK users | |

Will eventually enable automatic page turning during PDF audio playback. Simple to edit in the UI (a "this page starts here" button during playback).

#### `playlists` / `playlist_items`

Manual order (`position INT`), for recitals, lessons, rehearsals.

#### Additional tables

- `score_tags(score_id, tag)` or a normalized `tags` table if tags carry metadata.
- `favourites(user_id, score_id)` for Jellyfin-style marking.
- `playback_settings(score_id, user_id, JSONB)`: per-user, per-score mute/solo, tempo and zoom, without touching shared metadata.

### 2.3. Storage layout

```text
/data/libraries/{library_id}/scores/{score_id}/
  original.mscz          # source file, never modified
  score.mxl              # derived compressed MusicXML
  score.pdf              # PDF export, generated on demand
  audio/main-track.mp3
  audio/accompaniment.mid
```

Trivial backups and migration, deleting a score = deleting a folder, regeneration = clearing derived files and re-running jobs.

### 2.4. Import pipeline states

```mermaid
stateDiagram-v2
  [*] --> pending : upload
  pending --> processing : Celery worker
  processing --> ready : conversion + metadata OK
  processing --> failed : error (corrupt file, unsupported format)
  failed --> processing : manual retry
  ready --> processing : regeneration (converter upgrade)
```

### 2.5. Metadata enrichment (M10)

M10 enriches only the existing user-editable fields `title`, `composer`, `genre` and `instruments`. The `composer` column is a functional **artist/composer** field: it holds the composer for classical music and the artist or group for modern music. There is no `year` field in this scope.

MusicBrainz is the initial external metadata source, limited to `title` and `composer`: a Work supplies the classical title and composer relationship, while a Recording supplies the modern title and artist credit. `genre` and `instruments` remain manual until their licensing and semantics are validated. In particular, recording performers and tablature tracks must not be treated as the instrumentation of a Lemoncello score.

The enrichment flow is user-triggered, previewed field by field, and never overwrites a non-empty field without explicit confirmation. It does not retrieve or store external links or score files, and it does not introduce Work/Recording/Edition tables. IMSLP is only a possible later classical source for `title` and `composer`; Songsterr is excluded while external links are out of scope.

**Delivered deviation (user decision)**: as implemented, recordings also propose the release-group **genre** (top MusicBrainz tags by count, often absent) and the release-group **cover** (Cover Art Archive `front-500`, fetched server-side and stored as the score's custom thumbnail) — both previewed and confirmation-gated like the other fields. The modern recording search sends **all known song metadata** in one user action: the title (input up to the first comma) plus the known artist (hint typed after the comma, user's `composer` field, or file-extracted composer), **resolved server-side to its MBID via MusicBrainz's fuzzy artist search** (a raw `artistname:` phrase needs the exact punctuation — « Blink 182 » vs « blink‐182 » — diagnosed on a real score) and applied as an `arid:` constraint, with fallbacks (title alone, then free text). Every recording query also carries `status:Official` (bootlegs excluded — on Radiohead « No Surprises » the 271 raw matches drown the OK Computer take under bootleg live albums) and is paginated (windows of 100, up to 3 pages, deduplicated by MBID) so a relevant take is not missed past the first window. Results are **sorted by artist, then by variant type (Album versions first), then by year ascending within each type** (oldest first — the original take surfaces at the top of each artist group), tagged by variant (album/single/EP/compilation/live/remix/other) and showing the album name. `instruments` remains manual; no external link, score file or `year` value is added. Responses are cached in memory (`MUSICBRAINZ_CACHE_TTL_SECONDS`) behind a process-wide 1 req/s throttle, and 503 load-shedding is retried with capped backoff (`MUSICBRAINZ_MAX_ATTEMPTS`).

### 2.7. Installable PWA shell (M11)

M11 is deliberately independent of the business model and limited to an installable application shell: manifest, icons and static service worker, application updates, and production verification of alphaTab/PDF.js assets. The reverse proxy and HTTPS remain the user's responsibility and are not integrated into the project. M11 documents that PWA installation and the service worker require a secure context and are unavailable in production without user-provided HTTPS, except for localhost development. It includes no score package and no business IndexedDB schema. If worker behavior with a service worker is uncertain, a disposable prototype may be built before M11 to avoid introducing an unused production abstraction.

### 2.8. Read-only offline downloads (M12)

M12 provides explicit downloads, one score at a time, for offline reading of files and annotations already visible to the user. Local data is isolated per user. Manual package deletion is supported. An expired JWT requires online reconnection. Automatic updates of online changes and background downloads are included, while local modification remains outside this read-only milestone.

**Delivered design (M12)**: each score card carries an offline toggle; downloading one score stores a per-user package — IndexedDB (`lemoncello-offline-<user id>`, keyed on the JWT `sub`) holds the package manifest and the JSON API responses needed to render the score, the Cache API cache of the same name holds the binary files. The service worker (`public/sw.ts`, injectManifest) serves those files network-first with cache fallback, so online changes are picked up automatically and the copy is readable offline; JSON GETs fall back to IndexedDB in `api()` on network failure. Offline, only libraries containing downloaded scores are visible (with only their downloaded scores), a "Mode hors ligne" badge shows in the top bar, and every write affordance (⋮ menu, upload, edit) is hidden. Background downloads complete via the Background Sync API if the tab closes mid-download. **User decision (deviation from the roadmap's "purged at logout" criterion)**: logout does not purge the offline data — it stays on the device, locked to the account (per-user namespacing); the profile page offers a manual "delete all offline scores" button. An expired JWT keeps offline reading working and triggers the login reconnection flow as soon as the app is back online (401 → token dropped → `/login`).

### 2.6. Online annotations (M13)

Before implementation, M13 must settle the structuring decisions: private and/or shared visibility, who can create, read, update and delete annotations, and the PDF and alphaTab anchor formats. If both visibilities are retained, they are designed immediately in one table and in the authorization queries rather than added through a later migration and permission rewrite.

The anchor model can use JSONB validated by Pydantic, with two concrete variants: PDF and notation. Automated permission tests are shared across readers; each reader adds only a manual anchor-positioning scenario. Replies and discussions, real time, freehand drawing, mentions and notifications, and offline modification are outside the initial scope.

### 2.9. Offline annotations and synchronization (M14)

M14 adds offline annotations and their synchronization. Its first structuring task is to define the conflict-resolution strategy; no particular queue, outbox or synchronization mechanism is prescribed before that decision.

## 3. Technology choices per component

### 3.1. Backend: Python + FastAPI

| Component | Choice | Justification |
|---|---|---|
| API framework | **FastAPI** | async, automatic OpenAPI/Swagger, Pydantic typing |
| Database | **PostgreSQL 16** | JSONB, `pg_trgm` for fuzzy search, native full-text |
| ORM | **SQLAlchemy 2** + Alembic | versioned migrations |
| Background jobs | **Celery** + **Redis** | conversion, status tracking |
| File validation | python-magic | real MIME type at upload |
| Search | PostgreSQL FTS + pg_trgm | optional Meilisearch for very large collections |
| Server | Uvicorn, plain HTTP on a local port | TLS and reverse proxy are the user's responsibility (see 3.6) |

Python is the right choice here: the backend is orchestration; all audio/notation processing happens in the browser.

#### Database choice: PostgreSQL, SQLite as a documented alternative

**Validated decision: PostgreSQL.** Justification: concurrent writes are real (Celery workers converting while the API serves reads and favourites) and PostgreSQL handles them natively (MVCC); search (JSONB + `pg_trgm` + FTS) is a core library feature. MariaDB was rejected: as much maintenance as PostgreSQL without its features (weaker JSON and fuzzy search).

**Documented alternative: SQLite** (not implemented in v1). Possibly considered in v2 for family/single-user instances: zero service, one file in `/data`, trivial backups. Constraints if the port is done: WAL + `busy_timeout`, short transactions, no raw SQL in the code (everything through SQLAlchemy), fuzzy search via FTS5. Code must be portable from v1 (no native PostgreSQL SQL outside the search code) to keep this door open at no immediate cost.

### 3.2. Conversion: MuseScore 4 headless

- Dedicated environment: `mscore4` + `xvfb-run` + Leland/Bravura engraving fonts. Conversion in a subprocess: `xvfb-run -a mscore4 -o score.mxl original.mscz` (only `.mscz` is converted — Guitar Pro files are read natively by alphaTab; `.gp`/`.gpx` to `.pdf`/`.mp3` only for MIDI audio tracks).
- Qt-free alternative: webmscore (WASM), lighter but less faithful to v4.
- **License**: MuseScore is GPL; calling it as a subprocess does not contaminate your code. Never link it as a library.
- Store `generator_version` on each derived file: upgrading the converter invalidates and regenerates the whole library on demand (Jellyfin-style "rescan").

### 3.3. Authentication: local accounts + external OIDC compatibility (client only)

**Validated decision**: Lemoncello ships and installs **no IdP**. The application is an **OIDC client** (relying party): it accepts credentials from an **external** centralized authentication system of the user's choice (Authentik, Keycloak, Authelia, Kanidm, Pocket-ID...), in the same way as Jellyfin's SSO plugin or Kavita's/Romm's OIDC support. IdP deployment is out of the application's scope.

| Need | Choice |
|---|---|
| SSO compatibility | **generic OIDC client**: discovery (`.well-known/openid-configuration`), Authorization Code + PKCE flow, token exchange, `sub` → user mapping |
| API-side library | **authlib** (Python) |
| Configuration | environment variables: `OIDC_HOST` (base URL of the IdP, e.g. `https://my-authentik.com` — target of the login page back link, shown only when set, no fallback to the issuer), `OIDC_ISSUER` (exact issuer advertised by the IdP), `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`, `OIDC_NAME` (login page label: button + back link, default `SSO`); OIDC disabled when unset |
| Direct authentication | local accounts, **argon2id** hashing (passlib); account creation always supported (mandatory when OIDC is disabled, configurable server-side otherwise) |
| OIDC auto-provisioning | **on first OIDC login, an account is created automatically** if none exists (matching on `oidc_subject`, then on email depending on settings); otherwise the existing account is used |
| Roles | application-level (admin, library_role); the IdP only provides identity, optional group claim for automatic admin role |
| UX | login form with email + password fields, **plus a "Sign in with <OIDC_NAME>" button shown only if OIDC is enabled in the server settings, and a "Back to <OIDC_NAME>" link shown only when `OIDC_HOST` is set** |

The two modes coexist: a user can have a local account, an OIDC account, or both linked (same `users` row, both `password_hash` and `oidc_subject` set).

### 3.4. Frontend: React + component library

| Component | Choice | Justification |
|---|---|---|
| Framework | **React 18** + TypeScript | sheet music player ecosystem (react-alphaTab, react-pdf) |
| Build | Vite | |
| UI library | **MUI** or **HeroUI**; alternative **shadcn/ui** | Jellyfin-like look |
| Server state | **TanStack Query** | cache, infinite grid pagination |
| Carousel | Embla Carousel | maintained, lightweight |

List/grid/carousel views are layouts over the same paginated query (`GET /scores?view=&sort=&filters=`), with sorting (title, composer, date, duration) and filters (tags, instruments, library). View preferences live in `users.preferences`.

### 3.5. Player: two modes, one component

#### "Notation" mode (MuseScore, Guitar Pro)

| Component | Choice | Justification |
|---|---|---|
| Rendering + playback | **alphaTab** (MIT) | natively reads MusicXML and Guitar Pro, cursor, auto-scroll, per-track mixer (mute/solo/volume), transposition |
| Synthesizer | **alphaSynth** (integrated WASM) + soundfont (General User GS or MuseScore General) | on-the-fly browser audio, native sync |

#### "PDF" mode

| Component | Choice | Justification |
|---|---|---|
| Display | **PDF.js** (react-pdf) | page by page, zoom, rotation |
| MP3/OGG audio | native `<audio>` element | |
| MIDI audio | rendered to MP3 by the worker (MuseScore headless), then native `<audio>` | alphaTab cannot import raw MIDI files |
| Page turning | keyboard (Space/arrows), click, tap | manual, plus automatic via page sync markers (`page_syncs`) on the active audio track |

Transport bar identical in both modes; the per-track mixer applies to the notation player.

### 3.6. Deployment: native LXC (channels 1-2) or Docker Compose (channel 3), plain HTTP

**Validated decision**: the application serves plain HTTP on a local port, with no embedded reverse proxy or TLS (the user's own proxy goes in front). It runs either **natively in an LXC container** (each service a standard systemd unit — manual install `install.sh` on Debian 12+/Ubuntu 24.04 LTS+, or one-command Proxmox CT via `scripts/proxmox-ct.sh`) or via the **Docker Compose channel** (`compose.yaml`, single `ghcr.io/bylos/lemoncello` image — the v1 "no Docker" decision was deliberately reopened in M9 as a publication channel; the app itself stays proxy-agnostic). **Reference distribution for the automated channels (Proxmox CT, Docker image): Debian 13 (trixie)**; the manual install keeps Debian 12+ / Ubuntu 24.04 LTS+ support. In both layouts the config is `/etc/lemoncello.env` and the score storage `/data`. Dependency installation steps (PostgreSQL, Redis, MuseScore headless, fonts) are part of the project setup procedure (`docs/install-manual.md`, `docs/install-lxc.md`, `docs/install-docker.md`).

#### Service layout (systemd units)

| Service | systemd unit | Notes |
|---|---|---|
| FastAPI API | `lemoncello-api.service` | uvicorn on a local port, `Restart=always` |
| Celery worker | `lemoncello-worker.service` | conversion |
| PostgreSQL 16 | native package | or dedicated instance in another LXC |
| Redis | native package | Celery broker |
| MuseScore 4 headless | binary, no daemon | called as a subprocess by the worker via `xvfb-run -a` |
| (no embedded IdP) | — | if SSO: external IdP of the user's choice |
| (no embedded reverse proxy) | — | TLS and edge infrastructure are the user's responsibility |

**Network scope**: the application serves **plain HTTP on a local port** (e.g. `127.0.0.1:8000` or the LXC's LAN IP). **TLS, HTTPS, domain name and reverse proxy are out of the application's scope**: the user is responsible for adding the necessary security in front of it (Caddy, Nginx, Traefik, or an existing central reverse proxy). The application embeds no certificate and no proxy configuration; it only handles standard forwarding headers (`X-Forwarded-For`, etc.) via ASGI, and the public base URL is a parameter (`BASE_URL`) used for OIDC redirects and generated links.

These statements remain valid for M12: the project does not add HTTPS or reverse-proxy configuration.

**Documented edge requirements** (user's responsibility): an HTTP proxy to the application's local port, a sufficiently large upload limit for score files (e.g. 100 MB), HTTPS recommended when exposed to the Internet and **effectively required for OIDC** (stable callback URL and secure browser context). From M11, user-provided HTTPS is also required for PWA installation and the service worker in production; without it, those PWA features are unavailable, except for localhost development.

#### Installation procedure (to be maintained in the project, e.g. `docs/install-lxc.md`)

1. **Create the container**: Debian 13 LXC (reference; 12+ accepted), 2 vCPU / 2 GB RAM / **8 GB** disk recommended (the app itself; note the PostgreSQL data of the LXC channel lives on this rootfs — metadata only, small), and mount the score storage (`/data`) as a bind mount to detach the bulky files from the container.
2. **System packages**: `python3.12+ venv build-essential libmagic1 postgresql redis-server xvfb libgl1 fontconfig curl git`.
3. **MuseScore 4 headless**: install the official MuseScore Studio package (the `mscore4` binary is enough, no graphical session: always call it via `xvfb-run -a`) + copy the engraving fonts (Leland/Bravura) to `/usr/share/fonts`. Check: `xvfb-run -a mscore4 -o /tmp/test.mxl test.mscz`.
4. **Database**: `CREATE DATABASE lemoncello;` + dedicated user; configure Redis without persistence (throwaway broker) or with AOF.
5. **Application**: clone the repository, Python environment with `uv` (or venv + pip), `alembic upgrade head`, import the General User GS / MuseScore General soundfont into the static folder served by the API.
6. **systemd**: install the `lemoncello-api.service` and `lemoncello-worker.service` units (`Restart=always`, `EnvironmentFile=/etc/lemoncello.env` for secrets: DB, Redis, OIDC, `/data` path), then `systemctl enable --now`.
7. **Edge**: nothing to install on the application side; document the requirements (proxy to the local port, uploads ≥ 100 MB, HTTPS recommended, required for OIDC) with an example Caddyfile and an example nginx configuration. Set `BASE_URL` to the actual public URL.
8. **Upgrades**: `git pull && alembic upgrade head && systemctl restart lemoncello-api lemoncello-worker`. Provide a derived-file regeneration script after a MuseScore upgrade (the `generator_version` field invalidates the cache).

#### LXC notes

- Do not enable Docker nesting in the LXC: all services run natively, by design (the Docker Compose channel is a separate host-level deployment, not nesting).
- Score storage (`/data`) outside the container (LXC bind mount) simplifies backups and application migrations.
- MuseScore as a subprocess keeps the GPL license isolated (external execution, no linking).

## 4. Components and licenses summary

| Component | Technology | License | Maturity |
|---|---|---|---|
| API | FastAPI | MIT | very good |
| DB | PostgreSQL | PostgreSQL License | excellent |
| Jobs | Celery + Redis | BSD / MIT | excellent |
| Conversion | MuseScore 4 headless | GPL (subprocess) | good |
| Notation rendering + synth | alphaTab / alphaSynth | MIT | good |
| PDF | PDF.js | Apache 2.0 | excellent |
| SSO compatibility | generic OIDC client (authlib) — no IdP provided | MIT | n/a |
| Frontend | React + Vite | MIT | excellent |

The only GPL component (MuseScore) is isolated as a containerized subprocess.

## 5. Development phases

1. **Foundation**: FastAPI + PostgreSQL + local auth, libraries, score CRUD, file upload, list/grid views.
2. **Conversion pipeline**: Celery worker, MuseScore headless environment, MusicXML + extracted metadata, on-demand regeneration.
3. **Notation player**: alphaTab + alphaSynth + mute/solo mixer.
4. **PDF player**: PDF.js + `<audio>`, manual page turning; MIDI via alphaTab.
5. **OIDC compatibility**: generic OIDC client (authlib), compatible with any external IdP; no embedded IdP.
6. **M8**: download with format choice and automatic PDF page turning (`page_syncs`).
7. **Publication channels**: Proxmox and Docker Compose distribution.
8. **Metadata enrichment**: user-reviewed suggestions from external music catalogs.
9. **Installable PWA shell**: static shell/assets and application updates, with user-provided HTTPS as an external prerequisite.
10. **Read-only offline downloads**: explicit per-score downloads, visible annotations, per-user isolation, background downloads and automatic updates.
11. **Online annotations**: PDF/alphaTab annotations with visibility and CRUD permissions decided up front, plus stable anchors.
12. **Offline annotations and synchronization**: conflict-resolution strategy defined before the synchronization mechanism.
