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
  M1 --> M4["M4 PDF player"]
  M1 --> M5["M5 OIDC"]
  M4 --> V2["V2: auto page-turn, playlists, favourites"]
```

Rationale for the order:
- **M1 before everything**: without authentication or a data model, nothing can be tested realistically; it is the foundation for everything else.
- **M2 before M3**: alphaTab reads the `.mxl` produced by the pipeline; the notation player is empty without conversion.
- **M4 (PDF) only depends on M1**: it can run in parallel with M2/M3 if needed (solo development: sequential recommended).
- **M5 (OIDC) last before V2**: local authentication is enough to develop; OIDC is a perfectly isolated brick, with no dependencies.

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

## M4: PDF player (1 week)

**Scope**
- PDF mode: PDF.js (react-pdf), native `<audio>` for MP3/OGG, manual page turning (keyboard, click, tap).
- `audio_tracks` table: associate several audio tracks with a PDF score, default track.
- MIDI associated with a PDF: read by alphaTab for mute/solo (`midi_channel_map` mapping).

**Validation criteria**
- [ ] Open a PDF score without audio: silent reading, manual page turning via keyboard and click.
- [ ] With an associated MP3: audio playback, pause/resume, audio track switching.
- [ ] The same PDF with 2 audio tracks (play-back + full): switching without reloading the page.
- [ ] Mobile/tablet: tap to turn (test on touch screen or emulation).

## M5: OIDC compatibility (1 week)

**Scope**
- Generic OIDC client via authlib: discovery, Authorization Code + PKCE, token exchange, `sub` → user mapping.
- Auto-provisioning on first login, linking a local/OIDC account on the same `users` row.
- Server settings: `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`; OIDC disabled when unset; conditional SSO button; local account creation mandatory when OIDC is off.

**Validation criteria**
- [ ] With a test IdP (Pocket-ID or Keycloak locally, disposable): SSO button visible, full flow, user auto-created on first login.
- [ ] Second login: account reused, no duplicate.
- [ ] Same user with local + OIDC account: both accesses lead to the same profile.
- [ ] OIDC not configured: no SSO button, local login works.
- [ ] IdP unavailable: clean error message, local login still functional.

## V2 (after personal production rollout)

- `page_syncs` + automatic page turning during PDF audio playback.
- Playlists, favourites, transposition, export.
- Metadata scraping from online databases to pre-fill score metadata: **IMSLP first** (score-level metadata: composer, work title, opus…), then MusicBrainz (recording-level metadata).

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
