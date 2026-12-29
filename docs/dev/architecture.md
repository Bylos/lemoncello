# Lemoncello: technical report (source of truth)

**Validated scope**: sheet music libraries, authentication, PDF and notation readers (MuseScore, MusicXML, Guitar Pro, alphaTex and Capella), synchronized audio playback, metadata enrichment and read-only offline downloads. Score editing is out of scope.

**Validated pipeline**: `.mscz` files are converted to derived compressed MusicXML (`.mxl`) via MuseScore, with the original kept and on-demand regeneration supported. Supported native notation formats are read directly rather than forced through one conversion pivot: Guitar Pro (`.gp`/`.gpx`/`.gp5`, GP3-GP8), MusicXML and alphaTex via alphaTab, and Capella (`.capx`) via alphaTab. Notation audio is rendered in the browser with alphaTab/alphaSynth; MIDI audio associated with a PDF is rendered to MP3 by the worker; MP3/OGG audio is played directly.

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

- Original files are the source of truth. Derived `.mxl` files and explicit exports are a regenerable cache, not a universal pivot for every input format.
- Native notation formats are read directly when a supported reader exists; only `.mscz` requires the MuseScore conversion pipeline.
- Notation sound is produced **in the browser** (alphaSynth WASM), with synchronization and per-track mixing. MIDI audio for PDF scores is the explicit server-side exception, rendered to MP3 before playback.
- PDF exports and cover images are not automatic byproducts of every import. PDF export is explicit/on demand; covers are custom user uploads or confirmed M10 suggestions.

## 2. Data model

### 2.1. Entity-relationship diagram

```mermaid
erDiagram
  USER ||--o{ LIBRARY_USER_GRANT : "receives visibility"
  LIBRARY ||--o{ LIBRARY_USER_GRANT : "restricted by"
  LIBRARY ||--o{ SCORE : "contains"
  SCORE ||--o{ SOURCE_FILE : "has original"
  SCORE ||--o{ DERIVED_FILE : "has derived (0-n per type)"
  SCORE ||--o{ AUDIO_TRACK : "associates audio"
  SCORE ||--o{ PAGE_SYNC : "synchronizes (PDF)"
  AUDIO_TRACK ||--o{ PAGE_SYNC : "uses timecodes"
  USER ||--o{ PAGE_SYNC : "sets"
  USER ||--o{ PLAYBACK_SETTING : "personalizes"
  SCORE ||--o{ PLAYBACK_SETTING : "stores settings for"
```

### 2.2. Main tables

#### `users`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| email | CITEXT UNIQUE | |
| password_hash | TEXT NULL | NULL for a 100% OIDC account |
| display_name | TEXT | |
| level | ENUM | global `guest` / `standard` / `admin` level (M7) |
| oidc_subject | TEXT NULL | `sub` from the OIDC provider |
| preferences | JSONB | default view (list/grid/carousel), theme, etc. |

#### `libraries`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| name | TEXT UNIQUE | "Piano", "Orchestra", "Rock"... |
| description | TEXT | |
| is_restricted | BOOLEAN | when true, visibility requires an explicit user grant; admins always see all libraries |
| cover_file_id | FK files NULL | custom cover image |
| created_at / updated_at | TIMESTAMPTZ | |

#### `library_user_grants` (M7)

Authorization combines a **global user level** on `users` with explicit visibility grants for restricted libraries:

- `guest`: read-only browsing, playback and download;
- `standard`: guest rights plus library creation, score upload and metadata editing;
- `admin`: standard rights plus user/library administration and visibility of every library.

`library_user_grants(library_id, user_id)` forms the allow-list for a restricted library. Unrestricted libraries are visible to every user. The former per-library `guest`/`manager`/`owner` role table is obsolete. Personal playlists and favourites are not part of the current model.

#### `scores`

Central entity: a logical score, independent of its files.

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| library_id | FK libraries | |
| title | TEXT | extracted from the file at import, editable |
| composer | TEXT NULL | editable artist/composer: composer for classical works, artist or group for modern music |
| genre / instruments / tags | TEXT[] or JSONB | grid filters and user-editable metadata |
| cover_file_id | FK files NULL | custom cover from user upload or a confirmed M10 suggestion; never an automatic import thumbnail |
| status | ENUM | `pending`, `processing`, `ready`, `failed` |
| metadata | JSONB | anything from the file without a dedicated column |

**Why separate `scores` from files**: a logical score can have one original, zero or more regenerable derivatives and associated audio. Regeneration replaces derived files without touching the score entity, its metadata, custom cover, playback settings or page syncs.

#### `source_files` (originals)

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| score_id | FK scores | |
| format | ENUM | `mscz`, `mxl`, `musicxml`, `gpx`, `gp`, `gp3`, `gp4`, `gp5`, `alphaTex`, `capx`, `pdf`, `midi`, `mp3`, `ogg`... |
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
| kind | ENUM | `musicxml` (`.mscz` conversion), `pdf_export` (explicit on-demand export only) |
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

#### `page_syncs` (M8): page → timecode annotation for PDFs

| Field | Type | Notes |
|---|---|---|
| score_id + audio_track_id + page_number | composite PK | |
| time_seconds | NUMERIC(8,3) | audio start of the page |
| set_by | FK users | |

Automatic page turning during PDF audio playback is delivered. Syncs are edited in the PDF player with a "this page starts here" action during playback; manual page turning remains available as an override.

#### Additional current tables

- `playback_settings(score_id, user_id, JSONB)`: per-user, per-score mute/solo, tempo and zoom, without touching shared metadata.
- `app_settings(key, value)`: server-side configuration such as OIDC and registration behavior.
- `library_user_grants(library_id, user_id)`: explicit visibility allow-list for restricted libraries (M7).

Playlists, playlist items, favourites and a separate score-tag table are not current design decisions.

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

The conversion states apply to `.mscz` and to explicit derivative generation. Supported native PDF/notation/audio files can become `ready` immediately after upload validation, without a MuseScore conversion or automatic PDF/thumbnail generation.

### 2.5. Metadata enrichment (M10)

M10 enriches only the existing user-editable fields `title`, `composer`, `genre` and `instruments`. The `composer` column is a functional **artist/composer** field: it holds the composer for classical music and the artist or group for modern music. There is no `year` field in this scope.

MusicBrainz is the initial external metadata source, limited to `title` and `composer`: a Work supplies the classical title and composer relationship, while a Recording supplies the modern title and artist credit. `genre` and `instruments` remain manual until their licensing and semantics are validated. In particular, recording performers and tablature tracks must not be treated as the instrumentation of a Lemoncello score.

The enrichment flow is user-triggered, previewed field by field, and never overwrites a non-empty field without explicit confirmation. It does not retrieve or store external links or score files, and it does not introduce Work/Recording/Edition tables. IMSLP is only a possible later classical source for `title` and `composer`; Songsterr is excluded while external links are out of scope.

**Delivered deviation (user decision)**: as implemented, recordings also propose the release-group **genre** (top MusicBrainz tags by count, often absent) and the release-group **cover** (Cover Art Archive `front-500`, fetched server-side and stored as the score's custom thumbnail) — both previewed and confirmation-gated like the other fields. The modern recording search sends **all known song metadata** in one user action: the title (input up to the first comma) plus the known artist (hint typed after the comma, user's `composer` field, or file-extracted composer), **resolved server-side to its MBID via MusicBrainz's fuzzy artist search** (a raw `artistname:` phrase needs the exact punctuation — « Blink 182 » vs « blink‐182 » — diagnosed on a real score) and applied as an `arid:` constraint, with fallbacks (title alone, then free text). Every recording query also carries `status:Official` (bootlegs excluded — on Radiohead « No Surprises » the 271 raw matches drown the OK Computer take under bootleg live albums) and is paginated (windows of 100, up to 3 pages, deduplicated by MBID) so a relevant take is not missed past the first window. Results are **sorted by artist, then by variant type (Album versions first), then by year ascending within each type** (oldest first — the original take surfaces at the top of each artist group), tagged by variant (album/single/EP/compilation/live/remix/other) and showing the album name. `instruments` remains manual; no external link, score file or `year` value is added. Responses are cached in memory (`MUSICBRAINZ_CACHE_TTL_SECONDS`) behind a process-wide 1 req/s throttle, and 503 load-shedding is retried with capped backoff (`MUSICBRAINZ_MAX_ATTEMPTS`).

### 2.6. Installable PWA shell (M11)

M11 delivered an installable application shell: manifest, icons, service worker, application updates, and production verification of alphaTab/PDF.js assets. The installers bundle nginx to serve the SPA and proxy the loopback API on the LAN port; this is not public TLS. The public reverse proxy, HTTPS, domain name and edge upload policy remain the user's responsibility. PWA installation and service workers require a secure context and are unavailable in production without user-provided HTTPS, except for localhost development. M11 itself introduced no score package or business IndexedDB schema; M12 subsequently added the explicit per-user offline package layer described below.

### 2.7. Read-only offline downloads (M12)

M12 provides explicit downloads, one score at a time, for offline reading of files and annotations already visible to the user. Local data is isolated per user. Manual package deletion is supported. An expired JWT requires online reconnection. Automatic updates of online changes and background downloads are included, while local modification remains outside this read-only milestone.

**Delivered design (M12)**: each score card carries an offline toggle; downloading one score stores a per-user package — IndexedDB (`lemoncello-offline-<user id>`, keyed on the JWT `sub`) holds the package manifest and the JSON API responses needed to render the score, the Cache API cache of the same name holds the binary files. The service worker (`public/sw.ts`, injectManifest) serves those files network-first with cache fallback, so online changes are picked up automatically and the copy is readable offline; JSON GETs fall back to IndexedDB in `api()` on network failure. Offline, only libraries containing downloaded scores are visible (with only their downloaded scores), a "Mode hors ligne" badge shows in the top bar, and every write affordance (⋮ menu, upload, edit) is hidden. Background downloads complete via the Background Sync API if the tab closes mid-download. **User decision (deviation from the roadmap's "purged at logout" criterion)**: logout does not purge the offline data — it stays on the device, locked to the account (per-user namespacing); the profile page offers a manual "delete all offline scores" button. An expired JWT keeps offline reading working and triggers the login reconnection flow as soon as the app is back online (401 → token dropped → `/login`).

### 2.8. Online annotations (M13)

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

**Validated decision: PostgreSQL.** Justification: concurrent writes are real (Celery workers converting while the API serves reads and user edits) and PostgreSQL handles them natively (MVCC); search (JSONB + `pg_trgm` + FTS) is a core library feature. MariaDB was rejected: as much maintenance as PostgreSQL without its features (weaker JSON and fuzzy search).

**Documented alternative: SQLite** (not implemented in v1). Possibly considered in v2 for family/single-user instances: zero service, one file in `/data`, trivial backups. Constraints if the port is done: WAL + `busy_timeout`, short transactions, no raw SQL in the code (everything through SQLAlchemy), fuzzy search via FTS5. Code must be portable from v1 (no native PostgreSQL SQL outside the search code) to keep this door open at no immediate cost.

### 3.2. Conversion: MuseScore 4 headless

- Dedicated environment: `mscore4` + `xvfb-run` + Leland/Bravura engraving fonts. Conversion in a subprocess: `xvfb-run -a mscore4 -o score.mxl original.mscz`. Only `.mscz` follows this conversion path; Guitar Pro, MusicXML, alphaTex and Capella use their native readers. MIDI audio associated with a PDF is rendered to MP3 by the worker, not converted from Guitar Pro.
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
| Direct authentication | local accounts, **argon2id** hashing; the first local account is the bootstrap admin, later local accounts are created by an admin; `HIDE_LOCAL_LOGIN=true` can hide the local form when OIDC is configured |
| OIDC auto-provisioning | **on first OIDC login, an account is created automatically** if none exists (matching on `oidc_subject`, then on email depending on settings); otherwise the existing account is used |
| Authorization | application-level global `guest`/`standard`/`admin` levels plus restricted-library grants; the IdP provides identity, not Lemoncello permissions |
| UX | login form with email + password fields, **plus a "Sign in with <OIDC_NAME>" button shown only if OIDC is enabled in the server settings, and a "Back to <OIDC_NAME>" link shown only when `OIDC_HOST` is set** |

The two modes coexist: a user can have a local account, an OIDC account, or both linked (same `users` row, both `password_hash` and `oidc_subject` set).

### 3.4. Frontend: React + TypeScript + handwritten CSS

| Component | Choice | Justification |
|---|---|---|
| Framework | **React 18** + TypeScript | sheet music player ecosystem (alphaTab, react-pdf) |
| Build | Vite | |
| UI styling | handwritten CSS | no MUI, HeroUI or shadcn/ui dependency |
| Server state | **TanStack Query** | cache, paginated queries |
| Carousel | CSS/scroll-based implementation | no Embla dependency |

List/grid/carousel views are layouts over the same paginated query (`GET /scores?view=&sort=&filters=`), with sorting (title, composer, date, duration) and filters (tags, instruments, library). View preferences live in `users.preferences`.

### 3.5. Player: two modes, one component

#### "Notation" mode (MuseScore, MusicXML, Guitar Pro, alphaTex, Capella)

| Component | Choice | Justification |
|---|---|---|
| Rendering + playback | **alphaTab** (MIT) | native MusicXML, Guitar Pro, alphaTex and Capella, cursor, auto-scroll, per-track mixer (mute/solo/volume), transposition |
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

**Validated decision**: the API serves plain HTTP on a loopback/local port. The installers bundle **nginx** to serve the SPA and reverse-proxy the API on the same LAN origin (port 8080 by default); this bundled web tier does not provide public TLS. The user supplies the public reverse proxy, HTTPS, domain name and edge upload policy. Lemoncello runs either **natively in an LXC container** (systemd units, manual `install.sh` or one-command Proxmox CT via `scripts/proxmox-ct.sh`) or through **Docker Compose** (`compose.yaml`, `ghcr.io/bylos/lemoncello` image). **Reference distribution for the automated channels: Debian 13 (trixie)**; manual installs have been tested on **Debian 12/13 and Ubuntu 24.04/26.04**. **Application environments use Python 3.14, auto-managed and isolated by `uv` or included in the Docker image; no host Python 3.14 is required.** In both layouts the container-level config is `/etc/lemoncello.env` and score storage is `/data`. Dependency installation is documented in `docs/install-manual.md`, `docs/install-lxc.md` and `docs/install-docker.md`.

#### Service layout (systemd units)

| Service | systemd unit | Notes |
|---|---|---|
| FastAPI API | `lemoncello-api.service` | uvicorn on a local port, `Restart=always` |
| Celery worker | `lemoncello-worker.service` | conversion |
| PostgreSQL 16 | native package | or dedicated instance in another LXC |
| Redis | native package | Celery broker |
| MuseScore 4 headless | binary, no daemon | called as a subprocess by the worker via `xvfb-run -a` |
| (no embedded IdP) | — | if SSO: external IdP of the user's choice |
| Web UI / LAN proxy | bundled nginx | SPA on `:8080`, API proxied from loopback on the same origin |
| Public reverse proxy / TLS | external | Caddy, nginx, Traefik or another user-managed edge |

**Network scope**: the API serves **plain HTTP on `127.0.0.1:8000`** by default. Bundled nginx serves the web UI on the LAN port `:8080` and proxies the API on the same origin. **Public TLS, HTTPS, domain name and the public reverse proxy remain the user's responsibility** (Caddy, nginx, Traefik or an existing central proxy). The application handles standard forwarding headers (`X-Forwarded-For`, etc.) via ASGI, and the public base URL is `BASE_URL`, used for OIDC redirects and generated links.

These statements remain valid for M12: offline downloads and the PWA shell do not add public HTTPS or external reverse-proxy configuration.

**Documented edge requirements** (user's responsibility): a public HTTP proxy to the bundled web port (8080 by default), a sufficiently large upload limit for score files (e.g. 100 MB), HTTPS recommended when exposed to the Internet and **effectively required for OIDC** (stable callback URL and secure browser context). From M11, user-provided HTTPS is also required for PWA installation and the service worker in production; without it, those PWA features are unavailable, except for localhost development.

#### Installation procedure (to be maintained in the project, e.g. `docs/install-lxc.md`)

1. **Create the container**: Debian 13 LXC for automated channels; manual installs are tested on Debian 12/13 and Ubuntu 24.04/26.04. Recommended: 2 vCPU / 2 GB RAM / **8 GB** disk for the app, plus a dedicated `/data` mount for score files.
2. **System packages**: PostgreSQL, Redis, nginx, `build-essential`, `libmagic1`, `xvfb`, `libgl1`, `fontconfig`, `curl` and `git`, installed by `install.sh` with distribution fallbacks.
3. **MuseScore 4 headless**: install the official MuseScore Studio AppImage at a pinned version, plus the Leland/Bravura engraving fonts and soundfont. MuseScore always runs through `xvfb-run -a` as a subprocess.
4. **Database**: create the dedicated role/database and configure Redis; `install.sh` performs the supported setup and `lemoncello init-db`/`migrate` apply the schema.
5. **Application**: `install.sh` bootstraps with any available Python interpreter, then uses `uv` to auto-manage **Python 3.14** in the dedicated venv, installs the release wheel and SPA, and configures `/etc/lemoncello.env` and `/data`.
6. **Services**: enable `lemoncello-api.service` and `lemoncello-worker.service` (`EnvironmentFile=/etc/lemoncello.env`) and the bundled nginx web tier serving `:8080` while the API remains on loopback.
7. **Public edge**: point the user-managed public proxy to port 8080, set uploads ≥ 100 MB and configure HTTPS for public access/OIDC/PWA. Set `BASE_URL` to the actual public URL.
8. **Upgrades**: use `install.sh --upgrade` for backup → wheel update → `lemoncello migrate` → restart → health check. After a MuseScore upgrade, run `lemoncello rescan` to regenerate derived files.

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

The only GPL component (MuseScore) is isolated as an external subprocess on every installation channel.

## 5. Development phases and current status

1. **M0-M1 — Foundation and application core: delivered.** FastAPI, PostgreSQL, libraries, scores, uploads and local authentication. Current registration and permission rules are defined by M5/M7, not by the initial M1 scope.
2. **M2-M4 — Readers, conversion and playback: delivered.** `.mscz` conversion, native notation readers, alphaTab/alphaSynth, PDF.js, direct MP3/OGG and worker-rendered MIDI-to-MP3 audio.
3. **M5 — OIDC compatibility: delivered.** Generic external OIDC client, no embedded IdP, bootstrap-only local registration.
4. **M6 and M9 — Publication channels: delivered.** Manual, Proxmox and Docker channels; manual installs tested on Debian 12/13 and Ubuntu 24.04/26.04. M9 evidence distinctions remain documented in `m9-verification.md`.
5. **M7 — Global permissions and profile: delivered.** Global levels and restricted-library grants replace per-library roles.
6. **M8 — Downloads and PDF page turning: delivered.** Authenticated file downloads and `page_syncs` automatic page turning.
7. **M10 — Metadata enrichment: delivered.** User-reviewed MusicBrainz suggestions with the documented genre/cover and recording-search deviations.
8. **M11-M12 — PWA and read-only offline downloads: delivered.** Installable shell, explicit per-user offline packages, background downloads and automatic online updates; packages persist at logout by user decision.
9. **M13 — Online annotations: planned.** Visibility, CRUD permissions and stable PDF/alphaTab anchors must be decided before implementation.
10. **M14 — Offline annotations and synchronization: planned.** Conflict-resolution strategy must be defined before choosing the synchronization mechanism.
