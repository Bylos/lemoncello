# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Convention: changes are documented under `[Unreleased]` with each commit/push (each CI run covers
the corresponding entry). Before each release, `[Unreleased]` is renamed to the release version
and date, and a fresh empty `[Unreleased]` section is opened.

## [Unreleased]

## [1.7.0] - 2026-12-30

### Added

- **Paged A4 view in the notation player** (unification with the PDF viewer): the
  "Page" layout now renders real A4 pages (full 210×297 aspect) — one page at a
  time, with previous/next buttons, a page indicator, edge tap zones and keyboard
  page turning (arrows / Space / PgUp / PgDn / Home / End), exactly like the PDF
  player. Page breaks are computed from the rendered systems and only ever fall
  between systems; each page shows exactly its own systems (the content is
  clipped at the bottom of the page's last system, so the next page's first system
  never peeks at the bottom of the previous one), and the page window grows past
  one A4 capacity on the last page instead of clipping its last system — same
  semantics as the print-to-PDF clone. The fit modes match the PDF viewer (full
  width / full height / full page / custom zoom) and act as a zoom of the whole
  canvas via CSS scale: the layout width is fixed, so the number of bars per line
  never changes with the fit; the page has a white top margin, and the zoom slider
  follows the effective scale. In "Original file" playback the current page follows
  the alphaTab cursor automatically; clicking a beat seeks the cursor there (edge
  taps do not turn the page in this mode, to avoid conflicting with the seek). The
  "Parchment" layout is unchanged (continuous scroll) and is mutually exclusive
  with an audio track: selecting one forces the page layout.
- **Audio tracks on notation scores**: files (MP3/OGG/MIDI) can now be attached to
  any score (previously PDF-only) from the score edition dialog, and the notation
  player's settings panel opens with an "Audio source" selector: "Original file"
  (default — alphaTab synthesis with synchronized cursor, mixer and tempo) or one of
  the score's audio tracks. Selecting a track plays the file through a plain audio
  element (tempo/soundfont hidden, the mixer stays visible, the alphaTab cursor and
  beat highlight are hidden) and turns the A4 pages automatically on the track's
  page-sync markers ("this page starts here" button in the transport bar, per-track
  markers, manual override) — the same mechanism as the PDF player.
  The ♪ badge on score cards now shows for any format with audio tracks. No
  backend change: `audio_tracks` / `page_syncs` were already score-scoped. Offline
  packages additionally cache `GET /scores/{id}/audio-tracks`.
- **Offline download progress**: while a score package downloads, the offline
  toggle on the score card stays disabled and shows the byte-accurate progress
  percentage (HEAD pre-pass for sizes + streamed reads) instead of the grayed
  arrow; it highlights once the score is available offline. New
  `offline.downloading` i18n key in all 12 locales.
- The zoom slider range is unified at 20%–250% in the notation player (page and
  parchment) and the PDF viewer (was 50% minimum in parchment and PDF).

### Fixed

- **Click-to-seek in the paged notation view**: clicking a measure sent the cursor to
  an unrelated position because the seek used `beat.playbackStart`, which is
  relative to the current bar in alphaTab's model; it now uses
  `beat.absolutePlaybackStart`.

## [1.6.0] - 2026-12-29

### Added

- **Read-only offline downloads in the installed PWA**: a per-score offline toggle
  icon on every score card (visible only in the installed PWA) downloads the
  score for offline reading — source/derived files, audio tracks, thumbnail,
  parent-library cover and metadata, the preferred soundfont, and the JSON API
  responses the players need. Data is isolated per user (IndexedDB and the
  Cache API are namespaced by the JWT `sub`); the service worker serves
  downloaded files network-first with cache fallback, so online changes are
  picked up automatically and offline answers are instant (app-shell
  precache, per-user caches, 3 s network timeout with a short circuit breaker
  for platforms where `navigator.onLine` stays true in airplane mode). Offline
  navigation shows only libraries containing downloaded scores, a
  « Mode hors ligne » badge in the top bar and login page, hides the ⋮ score menu
  and write actions, and an empty offline cache shows « Aucune partition
  disponible hors ligne ». The profile page gains a « delete all offline scores »
  button. Logout does not purge offline data — it stays on the device, locked
  to the account. UI strings added in the 12 locales.

### Changed

- The app version is embedded in the SPA bundle (`VITE_APP_VERSION`) from
  `pyproject.toml` via a `LEMONCELLO_VERSION` Docker build arg, so the app can
  detect at boot when the API is newer than the served frontend and trigger a
  service-worker update.
- Tags now create **pre-releases**; releases are published manually after
  validation. Plain updates follow only published releases; a pre-release is
  selected explicitly with `--version`.

## [1.5.0] - 2026-12-28

### Added

- **Read-only offline downloads**: a per-score offline toggle icon on every
  score card downloads the score for offline reading (source/derived files, audio
  tracks, thumbnail, parent-library metadata, and the JSON API responses the
  players need). Data is isolated per user — IndexedDB and the Cache API are
  namespaced by the JWT `sub`, so another account on the same device never sees
  them — and the service worker (now `public/sw.ts`, injectManifest, hand-rolled)
  serves downloaded files network-first with cache fallback: online changes are
  picked up automatically, offline the downloaded copy is served. JSON GETs fall
  back to IndexedDB on network failure, so the players work offline unchanged.
  Offline navigation: only libraries containing downloaded scores are visible
  (with only their downloaded scores), a « Mode hors ligne » badge sits in the top
  bar left of the user name, the ⋮ score menu and all write actions are hidden, an
  empty offline cache shows « Aucune partition disponible hors ligne », and
  removing the last downloaded score of a library navigates back home. The session
  survives an offline boot from the cached profile (only a real 401 clears it);
  an expired JWT triggers the login reconnection flow as soon as the app is back
  online. Background downloads complete via the Background Sync API if the tab
  closes mid-download. The profile page gains a « delete all offline scores »
  button. **User decision (documented deviation from the roadmap)**: logout does
  NOT purge the offline data — it stays on the device, locked to the account.
  UI strings added in the 12 locales.

## [1.4.1] - 2026-12-27

### Added

- **Installable PWA shell (M11)**: the frontend now ships a web app manifest
  (standalone display, theme/background `#14161a`, icons 192/512 + maskable
  generated from `logo.svg`, Apple touch icon) and a static service worker
  (vite-plugin-pwa / Workbox, `registerType: "autoUpdate"` — user decision after
  manual tests: open tabs reload automatically when the new service worker
  activates, so no update toast). The SW precaches only the app shell
  — API calls pass through untouched and soundfonts are cached CacheFirst — so
  no business data is ever cached at this stage (no IndexedDB, no score package;
  that is M12). Navigations fall back to `index.html` except the OIDC redirect
  chain and the API docs. Updates are automatic: when the browser picks up a new
  `sw.js`, the new SW activates (`skipWaiting` + `clients.claim`) and open tabs
  reload by themselves. An « Install » entry in the user menu (production
  builds, app not installed, browser mode only) triggers the native install
  prompt on Chromium-based browsers (Chrome/Edge/Opera); on the others (Safari
  iOS/macOS, Firefox) it opens a modal with the browser's manual steps. nginx (Docker
  channel and `install.sh`) serves `sw.js` and `manifest.webmanifest` with
  `Cache-Control: no-cache` so updates are detected immediately. PWA
  installation and the service worker require a secure context: user-provided
  HTTPS in production, localhost for development. UI strings added in the 12
  locales.

## [1.4.0] - 2026-12-27

### Added

- **Metadata enrichment from MusicBrainz (M10)**: from the score edition dialog
  (standard/admin), a new « Metadata enrichment » panel searches MusicBrainz —
  **Works** for classical music (title + the explicit composer relationship,
  fetched with `inc=artist-rels`) and **Recordings** for modern music — and
  previews the proposed values field by field (current → proposed, with a
  fill / overwrite / identical / no-proposal badge per field; the
  `composer` column is labelled « Composer » for a Work and « Artist » for a
  Recording so performers and composers are never silently confused).
  **Recording searches send every piece of information already known about
  the song**, through a fallback chain (first non-empty result set wins):
  the title — the input up to the first comma, so an artist typed after a
  comma (« All the small things, blink 182 ») does not pollute the exact
  title phrase — constrained to the known artist via `arid:`. The artist
  name (the hint typed after the comma, then the user's `composer` field,
  then the composer extracted from the original file — `metadata.extracted`)
  is **resolved server-side to its MBID through MusicBrainz's fuzzy artist
  search**, which tolerates punctuation variants that defeat raw `artistname:`
  phrases (« Blink 182 » with a space matches nothing while the artist is
  « blink‐182 » with a hyphen — diagnosed on a real score); the response
  echoes the canonical resolved name as `artist_filter`. Fallbacks: title
  alone, then the full input as free text. Results are **sorted by artist,
  then by variant type (Album versions first), then by year ascending within
  each type** (oldest first, unknown year last — the original take surfaces
  at the top of each type) and
  **tagged by variant** (album / single / EP / compilation / live / remix /
  other, from the release-group primary/secondary types plus whole-word title
  keywords); artist credit strings of the same artist (« Blink 182 »,
  « blink-182 », « blink‐182 ») are **normalized for grouping** so one artist
  forms a single group — otherwise a fragment sorting earlier as a plain
  string would push its compilations ahead of the original album takes
  (verified end-to-end on a real score). Each row shows the **album (release)
  name and date** so the user can verify the source, and the UI groups the
rows under artist headers. Every recording query carries **`status:Official`**
  (bootlegs and promo-only pressings are excluded — diagnosed on Radiohead
  « No Surprises », where 271 raw matches drowned the OK Computer take under
  bootleg live albums) and is **paginated** (windows of 100, up to 3 pages,
  deduplicated by MBID) so a relevant take is never missed just because it
  sits past the first window; the top 10 are returned. The preview additionally proposes the
  **release-group genre** (top tags by count; often absent on MusicBrainz —
  the field then stays empty) and the **canonical cover image** (Cover Art
  Archive `release-group/{mbid}/front-500`, endpoint overridden by
  `COVERARTARCHIVE_BASE_URL`), both applicable like the other fields — the
  cover is downloaded server-side and stored as the score's custom thumbnail
  (an existing custom thumbnail requires the overwrite confirmation;
  cover-fetch failures are reported as non-fatal notes in the apply response,
  which now returns `{score, notes}` instead of the bare score). Applying
  fills empty fields and never overwrites a non-empty one without an
  explicit confirmation checkbox (the API enforces it: 409 listing the
  conflicting fields otherwise, checked before any side effect); the server
  re-fetches the entity by MBID on apply, so client-proposed values are never
  trusted. `instruments` stays manual, and the flow adds no external link or
  `year` value. Other endpoints: `GET /scores/{id}/enrichment/search`,
  `GET /scores/{id}/enrichment/preview`, `POST /scores/{id}/enrichment/apply`.
  MusicBrainz API rules are respected in `lemoncello/musicbrainz.py`: a
  contactable User-Agent (`MUSICBRAINZ_USER_AGENT`, default built from the app
  version + project URL; `MUSICBRAINZ_BASE_URL` overrides the WS/2 endpoint), a
  process-wide throttle of one request per 1.1 s, 503 rate-limit responses
  surfaced as a readable error, no polling. **Responses are cached in memory**
  (`MUSICBRAINZ_CACHE_TTL_SECONDS`, default 3600 s, 0 disables): re-clicking a
  candidate or applying a previewed suggestion is served locally without a new
  MusicBrainz request — repeat consultations cost 0 (MusicBrainz rate-limits
  per IP). **503 load-shedding is retried automatically**: up to
  `MUSICBRAINZ_MAX_ATTEMPTS` total attempts (default 5) with a capped
  exponential backoff honoring MusicBrainz's `Retry-After` header — each
  attempt still goes through the process-wide throttle, so the aggregate rate
  stays within the 1 req/s rule; the final error message includes
  MusicBrainz's own « web server is currently busy » detail and the attempt
  count (diagnosed with curl: the 503s came from MusicBrainz's global search
  load-shedding — `x-ratelimit-who: search-shed` — not from the instance's IP,
  which had 1308/1900 quota remaining). The results list uses a dedicated
  dark row style (no yellow primary-button background) with a light-gray
  variant pill for readable contrast. Tests:
  `backend/tests/test_enrichment.py` (52 tests, mocked HTTP: recording search
  using all known metadata — fuzzy artist resolution to an MBID then `arid:`
  constraint, comma-split of « title, artist » inputs, fallbacks when the
  artist is unresolved / the constrained search is empty / the title alone is
  empty, pagination beyond the first fetch window, artist-then-type-then-year sorting with credit-variant grouping,
  variant classification, Work/Recording mapping, genre/cover preview and
  apply, field-preservation rules, permissions, rate limiting, 503/502/422
  handling, cache hit/expiry/disable and the preview→apply flow, 503 retry
  then success and retry exhaustion). UI strings translated in all 12 languages.

### Changed

- **Player settings panel**: the collapsible secondary row of the notation
  player's transport bar is merged into the mixer panel, which becomes a single
  « Settings » panel stacking, top to bottom, the layout selection, the notation
  selection, the mixer and the soundfont selection. The transport bar keeps a
  single settings button, ordered settings → print → fullscreen. In the PDF
  player, the fit adjustment (fit mode + zoom) and the audio track selector move
  into the same settings panel (fit, then audio track), with the settings button
  placed before fullscreen. The panel keeps the previous open/close behavior
  (side panel open by default on wide screens, stacked and closed by default on
  screens ≤ 1024px, breakpoint crossing resets the manual toggle) and stays
  hidden in fullscreen on both players. The shared behavior lives in
  `frontend/src/useSettingsPanel.ts`; the i18n key `common.settings` is added in
  all 12 languages and the obsolete `player.hideOptions` / `player.showOptions`
  / `player.displayOptions` keys are removed.
- **Score metadata form label**: the composer field label in the upload and
  edit-metadata forms is now « Artist / Composer » (was « Composer / Author »)
  in all 12 languages — the field is a functional artist/composer value
  (composer for classical works, artist for modern music).
- **`arranger` field removed**: dropped from the upload/edit forms, the API
  schemas, the `Score` model and the database (Alembic migration
  `b8c9d0e1f2a3` drops the `scores.arranger` column; no existing row carried
  a value). The i18n key `scores.arranger` is removed from all 12 locales.

### Fixed

- **Enrichment preview checkboxes glued to their labels**: in the metadata
  enrichment panel (score edition dialog), the field-selection checkboxes
  touched their label text — `.modal label` (specificity 0,1,1) overrode the
  `display: flex` of `.enrichment-field-check` (0,1,0), dropping its `gap`.
  The rule is now `.enrichment-panel .enrichment-field-check` (0,2,0), which
  wins and restores the 0.3rem space between each checkbox and its label.
- **« [object Object] » on API validation errors (422)**: `frontend/src/api.ts`
  stringified the error `detail` with `String()`, but FastAPI returns 422
  details as a *list* of `{loc, msg, type}` objects (e.g. an invalid email at
  login) — the UI displayed « [object Object] ». A shared `errorMessage()`
  helper (used by `api` and `apiBlob`) now formats each validation item as
  « loc: msg » (e.g. « email: value is not a valid email address: The part
  after the @-sign is not valid. It should have a period. »); plain string
  details pass through unchanged.

## [1.3.1] - 2026-12-25

### Added

- **Responsive notation-player mixer**: the mixer no longer squeezes the score
  on small screens. A single sliders-icon button in the transport bar (same
  `icon-btn ghost` style as the display-options toggle) collapses/expands the
  mixer in both layouts. Wide screens (> 1024px): side panel on the right,
  open by default — collapsed, the score takes the full width. Narrow screens
  (tablet/phone, ≤ 1024px): the mixer stacks **above** the score, closed by
  default, so the notation keeps the full width. Crossing the breakpoint
  restores the automatic default of the new mode (open on wide, closed on
  narrow), dropping any manual toggle.

- **Frontend internationalization (12 languages)**: the whole UI is now
  translatable (i18next + react-i18next), with English as the source and fallback
  language and dictionaries for French, Spanish, German, Portuguese, Italian,
  Dutch, Polish, Russian, Arabic, Chinese (simplified) and Japanese
  (`frontend/src/locales/`, ~200 keys covering every page, with interpolation
  and CLDR plural rules per language — including the complex Polish/Russian and
  six-category Arabic plurals; Arabic switches the UI to RTL — menus anchor on
  the logical inline edge (CSS `inset-inline-end`) so they open inside the
  screen — while the score rendering surfaces (alphaTab, PDF viewer, print
  clone) stay explicitly LTR, notation reading left-to-right worldwide). The
  instance-wide UI language is set by an admin from the new « Interface language »
  section of the admin page — `GET/PUT /admin/settings/language` (admin only,
  validated against the supported languages), stored in the new `app_settings`
  table (Alembic migration `a7b8c9d0e1f2`) — and exposed publicly as the
  `language` field of `GET /auth/config`, so the SPA (login page included) picks
  it before authentication; the admin's own session switches immediately, other
  users get the new language at their next page load. Backend error messages
  deliberately stay in English: they are developer-facing (bug reports), not
  user-facing UI; a database schema behind the code (migration not applied)
  raises an explicit « run alembic upgrade head » error instead of a generic 500.
  `frontend/scripts/check-i18n-keys.mjs` (wired into `pnpm build`, also available
  as `pnpm check:i18n`) fails the build when a `t()` key used in the code is
  missing from any dictionary, when locale key sets diverge, or when a plural
  form is incomplete. Tests: `backend/tests/test_i18n.py` (default language,
  401/403 permissions, admin round-trip, public config exposure, every supported
  language accepted, unsupported language rejected, explicit missing-table
  error).

- **OIDC display name and portal link**: the new `OIDC_NAME` setting (default `SSO`)
  labels the login page button (« Sign in with <OIDC_NAME> ») and a
  « Back to <OIDC_NAME> » link sits under it, pointing at the new optional
  `OIDC_HOST` setting (base URL of the IdP, e.g. `https://my-authentik.com`) —
  the link is shown only when `OIDC_HOST` is set, with no fallback to the
  issuer. `GET /auth/config` exposes `oidc_name`, `oidc_host` and `oidc_issuer`.

### Changed

- **`base_url` setting default aligned** on the browser-facing origin convention:
  `http://localhost:5173` instead of `http://localhost:8000` — only used to build
  the default OIDC redirect URI when `BASE_URL` is unset.
- **README**: new « Basic environment configuration » subsection in the Installation
  section (purpose + example for each env variable outside the OIDC block), and the
  OIDC section aligned with `.env.example` (`OIDC_HOST` portal URL for the back
  link, `OIDC_NAME` label, `HIDE_LOCAL_LOGIN` ignored when OIDC is off, Authentik
  example completed).
- **`BASE_URL` documented as the browser-facing origin of the instance** (used to build
  the OIDC redirect URI `{BASE_URL}/auth/oidc/callback`): `.env.example` now defaults
  to `http://localhost:5173` (the Vite dev server proxies `/auth/oidc/*` to the API on
  `:8000`), `scripts/install.sh` writes `http://localhost:8080` instead of
  `http://localhost:8000` into `/etc/lemoncello.env`, and the template comments state
  the rule — LAN address `http://<lan-ip>:8080` or public HTTPS domain behind the
  reverse proxy, never the loopback-only API port `:8000`. docs/dev/m5-verification.md
  updated accordingly.

### Fixed

- **i18n key-check script hardcoded an absolute path**: `frontend/scripts/check-i18n-keys.mjs`
  resolved the locales directory from a dev-machine absolute path, which broke
  `pnpm build` in the Docker image build and on CI runners (ENOENT on scandir).
  Paths are now resolved relative to the script location, so the build works
  from any checkout location.

## [1.2.0] - 2026-12-23

### Added

- **Native MusicXML, alphaTex and Capella import**: `.musicxml` / `.xml` / `.mxl`,
  `.atex` and `.capx` sources are treated like Guitar Pro — detected by content,
  `ready` at upload with no MuseScore conversion, and played directly by alphaTab
  from the source file. Detection sniffs root elements for plain XML (`score-partwise`
  vs CapXML `<gallery>`/`<pageObjects>` markers), alphaTex meta commands (`\title`,
  `\tempo`, …), and zip containers — a `score.xml` entry is disambiguated between
  compressed MusicXML (`.mxl`) and Capella (`.capx`) by sniffing the document root,
  and `container.xml` rootfiles are checked before the `.mscz` rule since both formats
  ship a `META-INF/container.xml`. Title/composer are pre-filled from
  `movement-title`/`creator` (MusicXML) and `\title`/`\music` (alphaTex); CapXML
  exposes no usable metadata. Type badges: green MusicXML, violet alphaTex, teal
  Capella. The `source_format` PG enum gains `musicxml`, `alphatex` and `capella`
  (Alembic migrations `e5f6a7b8c9d0`, `f6a7b8c9d0e1`). alphaTex and Capella stay out
  of the on-demand MuseScore PDF export (MuseScore cannot read them) — the browser
  print button still works since it prints the alphaTab rendering.
- **Global score search on the home page**: the same title/composer and
  genre/tag/instrument filters as the library detail page, backed by `GET /scores`
  which already scopes results to the libraries visible to the user. While any filter
  is non-empty the library tiles are hidden and the matching scores are listed with
  their library name; clearing the filters manually or via the new cross button brings
  the tiles back.
- **Demo GIF at the top of the README**: `docs/demo.gif` (1600×900, 12 s, 2.6 MB,
  captured with ScreenToGif) showing library navigation and playback, displayed right
  after the badges.

### Changed

- **Library list view columns**: the list view now shows Title / Type (source badge) /
  Artist / Genre / Instruments (full comma-separated list) / Status, with artist, genre
  and instruments in small font. The File column is removed; the row action menu (⋮)
  sits in the Status cell.

### Fixed

- **Gray notes on secondary voices in the notation player**: alphaTab paints notes of
  secondary voices (`voice.index !== 0`) with `secondaryGlyphColor`, which defaults to
  black at alpha 100/255 (~40% opacity) and therefore looks gray on white. The player
  now aligns `secondaryGlyphColor` on `mainGlyphColor` so all voices render in the same
  opaque color.

## [1.1.3] - 2026-12-20

### Added

- **String tuning display on tab staves in the notation player**: each tab staff now
  shows its tuning inline at the left of the first system (alphaTab 1.9
  `TuningDisplayMode.Staff`) — every note name faces its tab line (alphaTab renders
  note names with flats: Db, Eb…). Guitar Pro files declare the tuning hidden per
  track when authored (`perTrackDisplayTuning=false` for every track); the player
  clears that per-track map so the tuning is always shown on tab staves. Staves
  without tablature (percussion, standard-notation-only) are skipped by alphaTab
  itself.

## [1.1.2] - 2026-12-19

### Changed

- **Instrument selection toggles in the notation player mixer**: the "Instrument" dropdown
  in the transport bar is replaced by an eye button on each mixer row (next to Mute/Solo).
  All instruments are visible by default (plain eye buttons, no highlight). Clicking an
  eye selects that instrument (yellow-highlighted plain eye) and hides the others
  (eye-slash); clicking another eye-slash adds it to the selection so both are shown;
  clicking a selected eye deselects it. An empty selection returns to the normal
  all-instruments display. The selection is re-applied when the player is recreated
  (zoom change).

## [1.1.1] - 2026-12-19

### Fixed

- **Black login page on Safari/iOS**: hardening after a user report of a blank page on
  iOS Safari. (1) `localStorage` access in `api.ts` is now wrapped in try/catch — on iOS
  with "Block All Cookies" enabled, any storage access throws a SecurityError and the
  uncaught error in the auth init effect unmounted the whole app. (2) The notation/PDF
  player pages are now lazy-loaded (`React.lazy` + `Suspense`), so alphaTab/pdfjs
  (~2 MB) no longer execute their module init on every page, login included — the
  initial bundle is split (Player/PdfPlayer chunks load on demand). (3) `.app` uses
  `100dvh` (with `100vh` fallback) for correct viewport height on iOS Safari.

## [1.1.0] - 2026-12-19

### Changed

- **Unified genre/tag/instrument filter** in library score lists: the separate
  `tag` and `instrument` query params (exact array match) are replaced by a single
  `meta` param on `GET /scores` and `GET /libraries/{id}/scores`, and the library page
  shows one "Filter genre / tag / instrument" input instead of two. Like the
  title/composer search (`q`), it is a case-insensitive substring match
  (`ILIKE '%…%'`) over `genre`, `tags` and `instruments`.

### Fixed

- **Audio playback broken in production builds** (notation player, incl. Guitar Pro):
  alphaTab's audio worklet is referenced via `new URL("./alphaTab.worklet.mjs", import.meta.url)`
  passed to `audioWorklet.addModule()` — a pattern Vite does not recognize as a worker, so it
  treated the ~1.5 KB file as a plain asset and inlined it as a `data:` URL (under the default 4 KB
  `assetsInlineLimit`). The worklet starts with `import "./alphaTab.core.mjs"`, which can never
  resolve from a `data:` URL, so the Audio Worklet failed with `TypeError: Erreur lors de la
  résolution du spécificateur de module « ./alphaTab.core.mjs »` and alphaSynth never started (score
  rendered, but silent). `build.assetsInlineLimit` now excludes alphaTab files so the worklet is
  emitted as a real file (`/assets/alphaTab.worklet-*.mjs`), and `alphaTab.core.mjs` is copied to
  `public/assets/` by `scripts/copy-alphatab-assets.mjs` (renamed from `copy-alphatab-fonts.mjs`)
  so the worklet's relative import resolves next to it. nginx already serves `.mjs` as
  `text/javascript` with long-cache.

- **Score unreadable when the browser force-darkens websites (Firefox Android "apply dark
  theme to sites")**: that setting remaps CSS background colors (even an explicit white
  one) but not SVG presentation attributes, so a forced-light score rendered black-on-black,
  and inverting the whole container double-applied (light-on-light). Under
  `prefers-color-scheme: dark` the notation player now uses an explicit dark background
  on the container subtree (`.player-scroll`, `.at-container`, `.at-surface`, partial
  divs, `canvas`) and inverts only the `svg` itself (`filter: invert(1)
  hue-rotate(180deg)`, with the svg kept transparent so the filter does not invert the
  background), giving light notation on a dark background in every case. For the light scheme, an opaque `background: #fff` +
  `color-scheme: light` remains forced on the alphaTab subtree, the player pages, and the
  react-pdf page wrapper/canvas in the PDF player.

## [1.0.0] - 2026-12-17

### Added

- **Instrument filter** in library score lists, same as the tag filter: the conversion
  now extracts the instruments from the MusicXML `part-list` (`<part-name>`, fallback
  `<instrument-name>`) into `score.instruments`, the `instrument` query param filters
  `/scores` and `/libraries/{id}/scores`, and the library page has an "Instrument
  filter" input. User-edited instruments (PATCH) are never overwritten, like
  title/composer. Existing scores get their instruments on their next conversion.

## [0.9.4] - 2026-12-17

### Changed

- New high-resolution SVG logo (`frontend/public/logo.svg`) — vector, automatically
  scaled to every usage (favicon, header, login page).

### Fixed

- `install.sh` (nginx site): `/auth/oidc/login` and `/auth/oidc/callback` are browser
  navigations to the API (the SSO link), but the `is_navigation` rule rewrote them to
  the SPA shell — the SSO button bounced back to the login page. A dedicated
  `location ~ ^/auth/oidc/` now proxies them to the API before the general rule.

### Added

- README: new "OIDC single sign-on (SSO)" section at the end of Installation — env vars
  (`BASE_URL`/`FRONTEND_URL` in HTTPS, `OIDC_ISSUER`, `OIDC_CLIENT_ID/SECRET`,
  `OIDC_REDIRECT_URI` default, `HIDE_LOCAL_LOGIN`), redirect URI to register at the
  IdP, required scopes/claims (`openid email profile`, `sub` + `email`), minimal Caddy
  example and an Authentik walkthrough.

## [0.9.3] - 2026-12-17

### Changed

- **No automatic thumbnail for MuseScore files**: conversion now produces `.mxl`
  only (no temp PDF render, no `thumb.png`, `thumbnail_file_id` stays null) — same as
  Guitar Pro / PDF, which never had one. Custom user-uploaded thumbnails are unchanged
  and still survive rescans.
- **Bootstrap create-account page**: added a "Confirm password" field (client-side match
  check) on the first-admin registration form.
- `proxmox-ct.sh`: the created CT is now tagged `github-script` (was `lemoncello`) — the
  `community-script` tag stays reserved for the official catalog.

## [0.9.2] - 2026-12-16

### Changed

- `proxmox-ct.sh`: **no more host bind mount** — the CT gets no `--mp0`; `/data` is a plain
  directory on the CT rootfs (created by `install.sh`), and the final summary points to
  it with a reminder that `DATA_DIR` in `/etc/lemoncello.env` moves the storage.
  `--data-mount` is removed; docs (install-lxc.md, README) updated. The CT is tagged
  plain `lemoncello` (PVE 8's CLI rejects `name:color` in tags — color it yellow in the
  web UI if supported); the `community-script` tag is reserved for the official
  catalog and will be added at submission; the ASCII header is yellow.

### Fixed

- `install.sh`: force a newline after the "nginx + SPA" step line (nginx logs were
  appended on the same line).
- `proxmox-ct.sh`: the CT is created with `--features nesting=1,keyctl=1` (usual
  community-script practice) — required on Debian 13: systemd 257 sets up a user
  namespace for `User=` services (redis-server) and fails with 217/USER in an
  unprivileged CT without nesting.
- `proxmox-ct.sh` (found on real Proxmox runs): ANSI colors were printed literally
  (`'\033[…'` in single quotes is text, not an ESC byte — now `$'\033[…]'`, still
  disabled when stderr is not a TTY or `NO_COLOR` is set); the ASCII header had
  doubled backslashes; a fresh Debian 13 CT has no `curl`, which `install.sh` needs to
  fetch the release wheel — the script now bootstraps `curl ca-certificates` in the CT
  before running `install.sh`; auto-detected VMID only checked LXC containers
  (`pct status`), so a VMID used by a QEMU VM was considered free and `pct create`
  failed with "VM 100 already exists" — a VMID is now taken if used by a CT *or* a VM
  (`qm status`), and an explicit `--vmid` on a QEMU VM is rejected with a clear error.
- `test_proxmox_channel.py`: the dry-run test now allows only the minimal curl
  bootstrap (`apt-get update` / `apt-get install curl ca-certificates`) as the single
  exception to the "no system administration in the wrapper" rule, and asserts the
  absence of `--mp0` (no bind mount).

## [0.9.1] - 2026-12-16

### Changed

- **Bootstrap-only self-registration**: `POST /auth/register` is now open only while no
  **local** account exists (the first local account becomes the admin, as before) and
  returns 403 afterwards — accounts are then created by an admin from the admin page.
  `GET /auth/config` now returns `{"oidc_enabled", "registration_open",
  "local_login_visible"}`; the login page shows the create-account form instead of the
  login form while `registration_open` is true, and no create-account UI at all once a
  local account exists. The gate keys on local accounts (not on any user) so an OIDC
  first sign-in cannot lock out admin creation. The old `ALLOW_LOCAL_REGISTRATION`
  setting is removed (env templates, `install.sh`, README updated).
- **OIDC-only login page**: new `HIDE_LOCAL_LOGIN` (default `false`); when `true` and OIDC
  is configured, the login page shows only the SSO button (`local_login_visible=false`).
- **Change password from the profile**: local accounts only — new
  `POST /auth/me/password` (`current_password` + `new_password`, min 8 chars; 403 for
  100% OIDC accounts, 401 on wrong current password) and a "Change password" form on
  the profile page (visible only when `UserOut.is_local`, new field).

### Fixed

- `install.sh` could hang silently at "system packages" on Ubuntu cloud images:
  `unattended-upgrades` holds the dpkg/apt locks at boot and a bare `apt-get -qq`
  waits forever. All apt calls now go through a wrapper that waits (bounded, 600s,
  with a log line) for the locks; `NEEDRESTART_MODE=a` also silences needrestart's
  service prompt on Ubuntu. The main package install keeps apt's global progress bar
  (no `-q`/`-qq`) so a slow download is visibly progressing.

- CI: `docker.yml` computed the GHCR tags with `printf '%s:%s\n' IMAGE latest v xy sha`,
  which recycles the format per argument pair and emitted an invalid dangling tag
  (`<sha>:`) — the v0.9.0 image build failed with `invalid reference format`. Tags are
  now built by prefixing each suffix line (`latest`, `X.Y.Z`, `X.Y`, short SHA) with the
  full image path. `release.yml` is now idempotent: a re-pushed tag updates the existing
  GitHub Release (`gh release edit` + `gh release upload --clobber`) instead of failing
  on "already exists".

## [0.9.0] - 2026-12-16

### Added

- `docs/dev/upgrade-policy.md`: dependency & distribution upgrade policy — support targets
  with EOL dates (Python 3.14 → Oct 2030 and the 3.15 cap rule, Debian 13 LTS ~2030,
  Debian 12 LTS ends June 2028, Ubuntu 24.04 until Apr 2029, PostgreSQL 16 EOL Nov 2028,
  MuseScore pinned AppImage with hardcoded build number, Node 22 EOL Apr 2027, Redis 7→8,
  `uv lock --upgrade` at releases) and the per-bump procedures (Python, distro, PostgreSQL,
  MuseScore, Python deps). Cross-linked from `docs/dev/release.md`.

### Changed

- **Python 3.14** is now the project interpreter (was 3.12): `requires-python = ">=3.14,<3.15"`
  (3.15 excluded until binary deps like psycopg-binary ship cp315 wheels — bump the cap at a
  later release), ruff `target-version = "py314"` (11 auto-fixed UP rules: unquoted
  annotations, `Generator[Session]`), `uv.lock` re-locked, CI/release `UV_PYTHON: "3.14"`,
  `install.sh` provisions a standalone 3.14 via uv (distro Python irrelevant), Dockerfile
  bases `python:3.14-slim-trixie`, README badge + setup.md aligned. Full suite green on
  CPython 3.14.10 (265 passed); wheel builds with `Requires-Python: <3.15,>=3.14`.
  Removes the Python 3.12 EOL-2028 watchpoint — 3.14 is supported until Oct 2030.

- Reference distribution of the automated channels is now **Debian 13 (trixie)** for longevity (new project): `scripts/proxmox-ct.sh` uses the `debian-13-standard` template and **auto-downloads it via `pveam` when absent** (`--template` is the only way to use another template), and the Dockerfile bases moved to `python:3.12-slim-trixie` / `node:22-trixie-slim` / `postgres:16-trixie` (apt package names use the trixie t64 renames with fallbacks, no FUSE package — containers run the AppImage with `--appimage-extract-and-run`). The **manual install keeps Debian 12+ and Ubuntu 24.04 LTS+** support (`install.sh` unchanged). Docs aligned (README, install-manual/lxc/docker, architecture §3.6, publication_channels).
- `scripts/proxmox-ct.sh` now follows the community-scripts conventions: self-contained one-liner `bash -c "$(curl -fsSL …/proxmox-ct.sh)"` with the VMID auto-picked when `--vmid` is omitted, ASCII header + colored `[INFO]`/`[ OK ]` progress + final summary box (`--quiet` for errors only), `--dry-run`, and an **8 GB** default rootfs (`--disk 8`; `/data` is a separate bind mount sized for the score library). Like the community scripts, it also installs a stable **update helper inside the CT** (`/usr/bin/update`): upgrades are `pct exec <vmid> -- update [--version vX.Y.Z]`, no leftover `/tmp/install.sh` needed. `docs/install-lxc.md` documents the one-liner as the primary install command and the helper for upgrades.
- Post-M9 verification notes (docs/dev/m9-verification.md): templates supportés (Debian 13 auto, 12+/Ubuntu 24.04 via `--template`), bases Docker trixie + watchpoints EOL (Python 3.12 2028, PG16 2028), tailles disque cohérentes à 8 GB (rootfs) + `/data` dédié, et changement de montage sous `/data` transparent sans rescan (les chemins absolus en base sont ancrés à `DATA_DIR=/data` constant). `architecture.md` aligné (8 GB + note que les données PostgreSQL du canal LXC vivent sur le rootfs).

### Added

- M9 channel 2 (Proxmox VE): `scripts/proxmox-ct.sh` — a thin wrapper over `install.sh` run on the Proxmox host as root. It only creates the LXC container (newest Debian 12+ template from the cache or `--template`, 2 vCPU / 2 GB / 20 GB by default, `/data` bind-mounted from a host dir via `--data-mount`, no nesting) and then calls `install.sh` unattended inside the CT (`pct exec`, version/base-url/web-port forwarded, `BASE_URL` defaulting to `http://<ct-ip>:<web-port>`). Idempotent (an existing VMID only re-runs `install.sh` inside), `--force` destroys the CT first, `--dry-run` prints every command without executing. User doc `docs/install-lxc.md` (one-command install, after-install, upgrade via `--upgrade`, layout). Tests: `backend/tests/test_publication_channels.py` (syntax of both scripts, `--help`, argument validation, dry-run command generation) + a CI smoke step (`bash -n`, `--help`, `--dry-run`).

- M9 channel 3 (Docker Compose): `Dockerfile` (multi-stage, wheel-based: builder stages build the wheel and the SPA, the runtime stage installs only system packages + the artifacts; MuseScore 4 pinned via `ARG MSCORE_VERSION`, Leland fonts and the GeneralUser GS soundfont downloaded at build time — nothing at container startup; MuseScore stays a subprocess, GPL containment unchanged), `compose.yaml` (`api` / `worker` / `web` / `postgres` / `redis` from the single `ghcr.io/bylos/lemoncello` image; `./data` → `/data` and `./lemoncello.env` → `/etc/lemoncello.env` mirror the LXC layout; healthchecks via `/health`; only the web port `8080` is published, plain HTTP, no embedded proxy/TLS), `lemoncello.env.example`, `scripts/docker-entrypoint.sh` (runs `lemoncello migrate` at container start, then execs the command), `scripts/docker-nginx-site.conf` (SPA on :8080, API proxied to the `api` service, navigations get the SPA shell), and `.github/workflows/docker.yml`: build + compose end-to-end test on every push/PR, GHCR publish on `v*` tags (`latest`, `X.Y`, `X.Y.Z`, short SHA). End-to-end test `scripts/test-compose.sh`: compose up → green `/health` → register → create library → upload a real `.mscz` → conversion `ready` → derived `.mxl` downloadable. User doc `docs/install-docker.md`.

### Fixed

- M9 Docker channel, CI iterations: `nginx -t` at image build time failed with
  « host not found in upstream \"api\" » — the compose service name only resolves at
  runtime, so the nginx site now uses `proxy_pass http://$api_backend;` with
  `resolver 127.0.0.11` (Docker embedded DNS); verified locally with `nginx -t`. The
  e2e step failed with « Permission denied » (scripts committed 100644 —
  `core.fileMode` is false on the DrvFs worktree) — the workflow now invokes
  `bash scripts/test-compose.sh`. The api container stayed unhealthy because the stock
  `postgres:16` image ships no contrib modules and the M1 migration runs
  `CREATE EXTENSION citext` — compose now uses a companion
  `ghcr.io/bylos/lemoncello-postgres` image (Dockerfile `postgres` target:
  `postgres:16-bookworm` + PGDG's `postgresql-contrib-16`, published on the same tags).
  The Dockerfile's last stage is the app `runtime` again (the default build target),
  the entrypoint execs the `lemoncello` CLI (not the bare subcommand) and drops from
  root to the `lemoncello` user via setpriv for app commands only (nginx stays root),
  `xauth` is installed (`xvfb-run` needs it under `--no-install-recommends`), and
  `test-compose.sh` dumps `docker compose ps/logs` on failure so the CI step log is
  self-sufficient. The `docker.yml` e2e (compose up → green `/health` → register →
  library → real `.mscz` upload → conversion `ready` → `.mxl` downloadable) is green.

## [0.8.0] - 2026-12-15

### Added

- M8 (page sync part): automatic PDF page turning during audio playback. New `page_syncs` table (migration `d4e5f6a7b8c9`; composite PK `score_id` + `page_number` + `audio_track_id`, `time_seconds`, `set_by`) and API `GET /scores/{id}/page-syncs` (read, any member), `PUT /scores/{id}/page-syncs` (upsert a marker, standard+), `DELETE /scores/{id}/page-syncs/{audio_track_id}/{page_number}` (standard+); deleting an audio track cascades to its markers. Frontend PDF player: a **This page starts here** bookmark button in the transport bar (pauses the audio, asks confirmation — with a distinct warning when the page already has a marker — then upserts it at the current position), a visual marker on synced pages (filled bookmark + dot on the page indicator), and automatic page turning that follows the active track's markers during playback (manual page turning overrides it until the next marker). Tests: `backend/tests/test_page_syncs.py` (8 tests).


## [0.7.2] - 2026-12-14

### Added

- M8 (download part): `GET /scores/{id}/download-options` (any library member, guest included) lists every file available for a score — the source file(s) (`.mscz`/`.gp`/`.gpx`/`.gp5`/`.pdf`/`.midi`/`.mp3`/`.ogg`) and the derived `.mxl` (plus a legacy `pdf_export` row when one exists) — with a human-readable label, download filename and size. The download itself reuses the existing authenticated `GET /scores/{id}/files/{file_id}/download`. Frontend: the score ⋮ context menu (now visible to every member; edit/delete stay standard+) gained a **Download ▸** submenu (wide, no wrapped items) listing the downloadable files — a cached `pdf_export` is never proposed there — a pure PDF source's own item is labelled **Download PDF (size)** and downloads the file directly. Separately, the notation player gained a **Print to PDF** toolbar button (`frontend/src/printScore.ts`): it opens the browser print dialog on a print-only clone of the current rendering, paginated into A4 pages cut between systems (a staff is never split across pages) — the PDF saved from the browser matches the chosen Layout / Notation / Instrument (Guitar Pro included, tablature preserved). `PUT /scores/{id}/pdf-export` remains available (any member; python-magic validated PDF, size-limited; **overwrites any previous `pdf_export`**). A server-side fallback remains: `POST /scores/{id}/export-pdf` (MuseScore headless, Celery task `lemoncello.export_pdf`, overwrites the cache, errors in `metadata.pdf_export_error`) — note it flattens Guitar Pro tablature. Tests: `backend/tests/test_export_pdf.py` (7 tests). Tests: `backend/tests/test_download_options.py` (9 tests: listing per score type, thumbnail excluded, 401/403/404 permissions incl. restricted libraries, download round-trip of every option). The automatic PDF page-turning part of M8 (`page_syncs`) is a separate step.

### Removed

- Conversion: no more default PDF export on upload/rescan of `.mscz` files (Guitar Pro files were already never converted, so nothing changes for them). The conversion still renders a PDF to a **temporary** file to build the first-page thumbnail, then deletes it — no `score.pdf` / `pdf_export` derived file is stored anymore. Consequence in the M8 Download submenu: no "PDF export" entry is proposed anymore (the cached `pdf_export` is filtered out of the menu; `GET /scores/{id}/pdf-player` still falls back to a legacy one); the PDF source item remains (direct download). `test_conversion.py` / `test_conversion_slow.py` updated: conversion yields `{musicxml, thumbnail}` and no `score.pdf` on disk.

### Changed

- Sanitize after M8: `GET /scores/{id}/download-options` no longer exposes the unused `pdf_file_id` field (the one-click PDF button it targeted is gone — PDF sources download via their own menu item, notation scores print from the player); the dead `PdfExportOut` frontend type was removed. The server-side export API (`POST /scores/{id}/export-pdf`, `PUT /scores/{id}/pdf-export`) is kept.

- Notation player: layout selector (Page / Parchment), **Parchment now the default**. Page justifies every row to the full width (one very dense bar stretches the whole row); Parchment keeps page-style rows but sizes each bar from the file's own layout, giving variable bar widths.
- Score edition dialog: the audio-track section no longer appears for MuseScore / Guitar Pro scores — the notation file itself is rendered with audio in the notation player; audio tracks only apply to PDF scores.
- README features: per-format sub-sections (MuseScore conversion, native Guitar Pro, PDF + audio tracks); removed the stale "automatic conversion of notation files" bullet (only `.mscz` is converted since 0.7.1).

## [0.7.1] - 2026-12-13

### Changed

- Guitar Pro files (`.gp`/`.gp3`/`.gp4`/`.gp5`/`.gpx`, GP3-GP8) are no longer converted through MuseScore: that conversion flattened the tablature into standard notation. alphaTab imports Guitar Pro natively, so GP scores are now `ready` immediately at upload (never enqueued on the conversion worker) and the notation player loads the source file directly, tablature preserved. `GET /scores/{id}/player` exposes it as `play_file_id` (the derived `.mxl` when present, otherwise the GP source file) instead of `musicxml_file_id`. Only `.mscz` still goes through the MuseScore pipeline. Consequence: GP scores have no generated PDF export / first-page thumbnail until a custom thumbnail is uploaded.
- Notation player: display-mode selector (tablature / standard / both, default "both") applied live via the alphaTab stave flags. Modes are capability-aware per stave (from the flags the file declares): "tab" renders tablature only where the stave supports it and leaves the others in standard notation (and vice versa), so no rendering error can occur; inapplicable choices are disabled in the dropdown. The notation / instrument / soundfont selectors sit on a collapsible second row of the transport bar (expanded by default); the time slider keeps the full first row next to play/options/full-screen.

## [0.7.0] - 2026-12-13

### Changed

- Images: doubled the **stored** resolution of score thumbnails (`THUMBNAIL_HEIGHT` 200 → 400) and library covers (`COVER_HEIGHT` 120 → 240) — the frontend display slots stay at 200/120 px, so images are stored at 2x and downscaled by the browser (crisper rendering, no visible pixelation). Existing stored images keep their resolution until re-uploaded / regenerated (rescan).

### Fixed

- Upload: `.gp3` / `.gp4` files were rejected with 415 — the opaque-format fallback in `detect_format` only knew the `gp` and `gp5` extensions. `gp3`/`gp4` are now accepted (mapped to the `gp` format, converted by MuseScore like the other Guitar Pro versions). Regression test in `test_scores.py`.
- M7 admin page empty in the UI: the `/admin` API prefix was missing from the Vite dev proxy (`frontend/vite.config.ts`) and from the nginx API regex in `scripts/install.sh`, so `/admin/users` was answered by the SPA shell (index.html) instead of the API and the users table rendered no rows. Both configs now route `/admin` to the API.

### Added

- M7 admin page, global permission levels & user profile:
  - global user level on `users` (`guest` / `standard` / `admin`), migrated from the `is_admin` boolean (Alembic migration `c3d4e5f6a7b8`: `is_admin=true` → `admin`, others → `standard`; `is_admin` dropped). New accounts (local registration after the first, OIDC auto-provisioning) start as **guest**; the first local account still bootstraps as admin
  - the per-library `guest/manager/owner` role model of M1 is **superseded**: `library_roles` table and the member-management endpoints removed; write actions (create library, upload, edit metadata, covers/thumbnails, audio tracks, retry/rescan, delete) require the **standard** level; **guest** is read-only (including downloads); **admin** adds the admin API and sees all libraries
  - library visibility: `libraries.is_restricted` + `library_user_grants` (explicit grant list, composite PK, cascades). Default: every library visible to every user; a restricted library is hidden from `GET /libraries` and 403 on its endpoints unless the user holds a grant (admins always see all)
  - admin API (`routers/admin.py`, admin only): `GET /admin/users`, `POST /admin/users` (create a local user at any level, 409 on duplicate email), `PATCH /admin/users/{id}` (promote/demote incl. admin; 409 demoting the last admin), `DELETE /admin/users/{id}` (204; grants + playback settings cascade; 409 self-delete), `GET /admin/libraries` (visibility matrix), `PATCH /admin/libraries/{id}/visibility`, `PUT`/`DELETE /admin/libraries/{id}/grants/{user_id}`
  - profile: `GET /auth/me` exposes `level` (no more `is_admin`); `PATCH /auth/me` also changes `display_name` and still merges `preferences`
  - frontend: top-bar user name is now a button with a contextual menu (Profile / Administration for admins / Sign out); new `/admin` page (user table with level editor + delete, create-local-user form, library × user visibility matrix; non-admin gets an explicit 403 page) and `/profile` page (level, display name, and a typed preferences form generated from the keys the code uses — `soundfont` select fed by `GET /soundfonts`; the stored JSON prefills the form on load and is regenerated from the form on save); Libraries/LibraryDetail write buttons gated on standard+
  - tests: `backend/tests/test_admin.py` (admin API, visibility matrix, cascades, profile) and `test_permissions.py` rewritten as a level × endpoint matrix (guest/standard/admin × 18 actions); 226 tests pass
  - `docs/dev/m7-verification.md`

## [0.6.0] - 2026-12-13

### Added

- `scripts/install.sh`: a fresh install is now fully functional out of the box — it downloads the **Leland engraving fonts** (OFL, from `musescore/MuseScore` pinned to `MSCORE_VERSION`, into `/usr/share/fonts/opentype/leland/` + `fc-cache -f`) and the **GeneralUser GS soundfont** (~31 MB, official `mrbumpy409/GeneralUser-GS` repository, `RIFF` magic verified, License v2.0 — free of charge and free to use in software projects; still a deployment asset, never shipped in the wheel) into `/opt/lemoncello/soundfonts/`, and sets `SOUNDFONTS_DIR` in `/etc/lemoncello.env`. Both downloads are non-fatal with an actionable log line (MuseScore's embedded fonts still render conversions; playback stays silent without a soundfont).

- Manual install (M6): the web UI is now deployed by `install.sh` and reachable on the LAN — the release workflow builds the SPA and attaches a `frontend-dist.tgz` asset to the GitHub Release (CI gains a `frontend-build` job), and `install.sh` downloads it (`--frontend-dist` to override), installs nginx on the host, and serves the SPA on `:8080` (`--web-port`) with the REST API proxied to `127.0.0.1:8000` on the same origin. The API itself still binds loopback only — it is never exposed on the LAN or the internet. Public access goes through the user's reverse proxy (e.g. Caddy → WireGuard → LXC:8080, HTTPS). Releases without a `.tgz` asset install the API only (warning, no failure).

### Changed

- Release workflow (`.github/workflows/release.yml`): the GitHub Release notes are now the version's `CHANGELOG.md` section, extracted automatically at tag time (`gh release create --notes-file`), instead of a static sentence. Documented in `docs/dev/release.md`.

- Docs: `README.md` and `docs/install-manual.md` aligned with the actual deployment — the manual install serves the web UI on the LAN through the bundled nginx (default `:8080`, flag `--web-port`) which reverse-proxies the REST API on the same origin, while the API itself binds `127.0.0.1:8000` only and is never exposed; TLS/domain/public edge stay with the user's own reverse proxy in front. Recommended LXC sizing corrected to 8 GB free disk space (system only — `/data` is a dedicated mount), `sudo bash /tmp/install.sh` documented (root privileges, sudo is enough), `--upgrade` without `--version` upgrades to the latest release (`--version vX.Y.Z` pins one; downgrades are not supported in general — restore the `pg_dump` backup instead). The « Day-2 operations » section of `docs/install-manual.md` is renamed « Operations (the `lemoncello` CLI) » (reference in `docs/dev/m6-verification.md` aligned).

- Configuration: removed the redundant `SOUNDFONT_PATH` (single-file) setting — only `SOUNDFONTS_DIR` (directory of `.sf2`/`.sf3`, user-selectable in the player) remains. Touches `config.py`, `routers/soundfonts.py`, `doctor.py`, `schemas.py`, `.env.example`, the player UI message and the tests (the single-file test replaced by an empty-directory case).

- `docs/dev/setup.md`: the development setup doc now recommends **Ubuntu 24.04 LTS / 26.04 LTS** as the reference distribution and drops all Debian- and LXC-specific notes. Verified end to end on a fresh Debian 13 WSL2 and an Ubuntu 24.04 test system; the doc now installs everything actually needed: `postgresql-contrib` (the `citext` extension used by the schema and the test suite), `file` (used by the step-4 verification command), `fuse3` (the `fusermount` binary — on WSL the `/dev/fuse` node can exist without a working `fusermount`, so the AppImage cannot mount and the app's `--appimage-extract-and-run` fallback does not trigger, failing conversions with `open dir error: No such file or directory`), and the MuseScore AppImage runtime libraries `libegl1 libxkbcommon0 libdbus-1-3 libglib2.0-0(t64) libpipewire-0.3-0(t64)` (required on the no-FUSE `--appimage-extract-and-run` path). Step 6 now creates the dedicated `lemoncello_test` database (pytest otherwise fails with `database "lemoncello_test" does not exist`), and the soundfont URL now points to the official GeneralUser-GS GitHub repository — the old schristiancollins.com direct link serves the site's HTML page (verified `RIFF` magic on the new download).

### Fixed

- Frontend: ship the alphaTab engraving font (Bravura) with the SPA — a `predev`/`prebuild` script copies `Bravura.woff2/.woff/.otf` from `@coderline/alphatab` into `public/assets/font/`, so the files land in `dist/assets/font/` and are served in production (previously 404 → alphaTab could not render any score: "[AlphaTab][Font] Loading Failed, rendering cannot start"); `install.sh` nginx `/assets/` block now also maps `otf`.

- `scripts/install.sh` (nginx site): the Vite build assets are now served from a dedicated `location /assets/` with an explicit `types` block — the stock `mime.types` has no `mjs` entry, so `pdf.worker.min-*.mjs` was served as `application/octet-stream` and browsers refused to load the module (« Setting up fake worker failed: error loading dynamically imported module »), breaking the PDF player and alphaTab in production (dev was unaffected because Vite serves correct MIME types). `.mjs`/`.js` are now served as `text/javascript`, plus wasm/fonts/images, with long-cache headers (content-hashed names). Validated locally against the real SPA build + API: workers return `200 text/javascript`, SPA shell on navigations, API proxying unchanged.

- `scripts/install.sh` (nginx SPA routing): a hard refresh on a SPA route that collides with an API prefix (`/libraries/:id`, `/scores/:id/play|pdf`) was proxied to the API (regex location wins over the SPA `location /`) and returned a blank page with the API's `401 {"detail":"Not authenticated"}` or `404 {"detail":"Not Found"}`. The site now maps `Accept: text/html` (browser navigation) to the SPA shell via `rewrite ^ /index.html last`, and only proxies XHR/fetch — same rule as the Vite dev proxy. Validated with a local nginx + dummy API: navigations on `/libraries/abc` and `/scores/abc/play` return the SPA shell, XHR still reaches the API.

- `scripts/install.sh`: install the PostgreSQL contrib modules (`postgresql-contrib-16`, falling back to the `postgresql-contrib` metapackage). The M1 migration runs `CREATE EXTENSION IF NOT EXISTS citext`; Debian bundles contrib in the server package, but on Ubuntu 24.04 `postgresql-16` alone does not ship it, so `lemoncello migrate` failed with `extension "citext" is not available` and the install aborted before `install_services` — no systemd units, empty `journalctl`, `/health` down. Reproduced on a fresh Ubuntu 24.04 LXC; the doctor showed `relation "alembic_version" does not exist`.

- `scripts/install.sh`: fix a silent abort on Ubuntu 24.04 — the last line of `install_venv()` was `[ -d "$UV_PYTHON_INSTALL_DIR" ] && chmod -R ...`; on Ubuntu 24.04 the system Python is already 3.12 so uv never downloads a standalone build there, the test fails, the function returns 1 under `set -e` and the script exits silently right after the wheel install (no migrations, no systemd units). Replaced with an errexit-safe `if` guard.

- `scripts/install.sh` / `lemoncello doctor`: the `fonts-leland` apt package does not exist in any Debian/Ubuntu repo (verified on Debian 12/13, Ubuntu 24.04/26.04) and the MuseScore AppImage does not expose Leland as loose files, so the old best-effort `apt install fonts-leland || true` never installed anything and `doctor` warned `no Leland/Bravura engraving font found` on every fresh install. Removed the dead apt line; fonts now come from the MuseScore repo download above, and the doctor hint points at the correct manual command.

- `scripts/install.sh` (Debian 13): fresh templates ship `LANG="C"` in `/etc/default/locale` and ship no `sudo`. The PostgreSQL cluster was initdb'd as SQL_ASCII (Debian 13's postgresql-common reads the system locale file, not the env) and `sudo -u postgres …` failed. The script now pins `LANG=C.UTF-8` via `localectl set-locale` before installing PostgreSQL, uses `runuser` (util-linux, always present) instead of `sudo`, and `setup_database` auto-recreates a SQL_ASCII cluster as UTF-8 on a fresh install (no `lemoncello` database yet) instead of only failing. Verified end to end on a fresh Debian 13 LXC: green `/health`, SPA on `:8080`, real `.mscz` upload converts to `ready`.

- `scripts/install.sh`: fresh install from a GitHub release failed at the wheel step with `error: Failed to parse: '[step] download wheel from release v0.1.0 ... OK ...'` — `resolve_wheel()` is captured via command substitution (`wheel="$(resolve_wheel)"`), but the `log`/`step`/`ok`/`fail` progress helpers printed to stdout, so the captured value contained the progress lines in addition to the wheel path. Progress output now goes to stderr; stdout of `resolve_wheel` carries only the wheel path (the `--wheel` branch was unaffected). Verified with a stubbed-`curl` run: `$(resolve_wheel)` returns exactly `/tmp/lemoncello-<tag>.whl`.

- `scripts/install.sh`: fresh install on a minimal Debian 12 LXC failed at `lemoncello migrate` with `TypeError: cannot use a string pattern on a bytes-like object` — with no locale set (POSIX/C), postgresql-common initdb's the cluster as SQL_ASCII and psycopg then returns text as bytes. The script now exports `LC_ALL=C.UTF-8` before installing PostgreSQL (fresh clusters are UTF-8) and `setup_database` refuses a SQL_ASCII cluster with an actionable recreate command.

- `scripts/install.sh`: the systemd units failed to start with `status=203/EXEC, Permission denied` on LXC templates where root has umask 077 — the venv was created 0700 so `User=lemoncello` could not traverse/execute it (root could, which is why `lemoncello doctor` worked). The script now sets `umask 022` and explicitly `chmod 755 $APP_HOME` + `chmod -R a+rX $VENV` after the wheel install, so a re-run also repairs a previously broken venv.

- `scripts/install.sh`: services still failed with `status=203/EXEC, Permission denied` after the umask fix — the real cause was uv's standalone Python living under `/root/.local/share/uv` (mode 0700), so the venv's `bin/python` symlinked into a directory the `lemoncello` service user cannot traverse (root can, which is why `lemoncello doctor` worked). The script now sets `UV_PYTHON_INSTALL_DIR=/opt/lemoncello/python`, recreates an existing venv whose python resolves outside it, and `chmod -R a+rX` both the venv and uv's python tree.

- `scripts/install.sh`: the services crashed at startup with `PermissionError: '/etc/lemoncello.env'` — the env file was `0600 root:root`, but the app reads it directly as the `lemoncello` user (config.py `/etc/lemoncello.env` fallback; systemd's `EnvironmentFile=` reads it as root). It is now `root:lemoncello 0640`, enforced on every run so a re-run repairs an existing `0600` file.

- Packaging: `packaging` added to `[project.dependencies]` — kombu (Celery's Redis transport) imports `packaging.version` at runtime but doesn't declare it, so the wheel installed from a release crashed the worker with `ModuleNotFoundError: No module named 'packaging'` (in dev it came in transitively; same class of bug as `httpx2`).

- Conversion: the MuseScore 4 AppImage needs FUSE to mount itself; in an unprivileged LXC (`/dev/fuse` absent) it died with "Cannot mount AppImage". `lemoncello.conversion.mscore_argv()` now appends `--appimage-extract-and-run` when the binary is an AppImage and `/dev/fuse` is missing — used by both the conversion and the `generator_version` probe (so `doctor` turns green too). Unit test in `backend/tests/test_conversion.py`.

- `scripts/install.sh`: the worker unit now sets `PrivateTmp=true` — the MuseScore AppImage extracts to `/tmp/appimage_extracted_<hash>` when run without FUSE, and a root-run extraction dir (mode 0700) made the service user fail with "Failed to extract AppImage".

- `scripts/install.sh`: system packages now include `libegl1`, `libxkbcommon0`, `libdbus-1-3`, `libglib2.0-0(t64)` and `libpipewire-0.3-0(t64)` — runtime libraries of the MuseScore AppImage when it runs `--appimage-extract-and-run` (no FUSE in an unprivileged LXC).

- Conversion: `generator_version()` now picks the first output line that looks like a version instead of the last line — the AppImage runtime prints a `libsystemd.so.0` path on stderr after the version, which made the probe (and `doctor`) report a warning. Unit test added.

- `scripts/install.sh`: the systemd units are now embedded in the script as heredocs and the standalone `scripts/lemoncello-{api,worker}.service` files removed — the documented usage downloads only `install.sh` to `/tmp`, so `install_services` failed with `cannot stat '/tmp/lemoncello-api.service'` when run that way. The installer is now a single self-contained file.

- `scripts/install.sh`: wheel download now keeps the original asset filename (`/tmp/lemoncello-0.1.0-py3-none-any.whl` instead of the synthesized `/tmp/lemoncello-v0.1.0.whl`) — uv/pip reject a wheel filename without Python/ABI/platform tags ("Must have a Python tag"), so the release install failed right after the download.

- Line endings: the previous commit stored `scripts/install.sh` (and `CHANGELOG.md`) with CRLF because the DrvFs worktree was checked out with CRLF and no normalization was configured — GitHub raw then served a CRLF script and bash failed with `line 18: $'\r': command not found`. Added `.gitattributes` (`* text=auto eol=lf`) and renormalized both files to LF; the served blob is LF again.

- Packaging: `httpx2` is imported at runtime by `lemoncello/oidc.py` (OIDC discovery + JWKS fetch) but was declared only in the dev dependency group — the wheel installed fine but `import lemoncello.api` crashed outside the repo (`ModuleNotFoundError: httpx2`), caught by the release workflow's wheel smoke test on tag v0.1.0. Moved to `[project.dependencies]`; the wheel now imports and runs in a fresh venv.

## [0.1.0] - 2026-12-10

### Changed

- `docs/dev/roadmap.md`: full renumbering to a flat M0–M10 plan (V2 phase removed) — M8 = download with format choice + one-click PDF download + automatic PDF page turning (`page_syncs`), M9 = publication channels 2 & 3 (Proxmox + Docker), M10 = metadata scraping (IMSLP then MusicBrainz); stale `V2` references in `release.md`, `m4-verification.md` and `publication_channels.md` aligned to the new numbering; README milestone checklist updated (M0–M5 done, M6–M10 pending)
- `docs/dev/roadmap.md`: M5 scope settled — OIDC configuration env-only (no runtime admin toggle), new `ALLOW_LOCAL_REGISTRATION` flag (default `true`; when `false`, `POST /auth/register` → 403 and the login page hides the create-account button), bootstrap admin = first **local** account only while OIDC auto-provisioned accounts are always normal users (promotable from the admin page); new **M7** milestone (depends on M5 only, can run parallel to M6): admin page + global permission levels `guest`/`standard`/`admin` superseding the per-library roles of M1, library visibility matrix (default: all libraries visible to all users, admin sees all), user promotion/demotion and deletion; V2.1 gains a one-click **Download PDF** button (source PDF else derived `pdf_export`); Proxmox channel 2 fixed to V2.5 (M7 is now the admin milestone)
- Documentation reorganized: development docs moved to `docs/dev/` (`architecture.md`, `roadmap.md`, `publication_channels.md`, `m0`-`m3`-verification.md); new `docs/dev/setup.md` holds the development environment setup previously embedded in the README; README restructured with conventional sections (Description / Features / Installation with Manual, Proxmox community-script and Docker channels / Development / Documentation / Contributing / License)
- `docs/roadmap.md`: post-M3 review — new cross-cutting section "Releases & publication channels" (reference `docs/publication_channels.md`) with the channel mapping: release mechanics in M4, new milestone M6 (manual install channel: `install.sh` + systemd + ops CLI + `/health` + `doctor`) after M5, Proxmox channel 2 as M7 or V2.4, Docker channel 3 in V2+ (deliberately reopening the v1 "no Docker" decision); concrete gaps vs. the current code listed as work items (`/health` version + DB/Redis status, version duplicated in `pyproject.toml`/`api.py`, missing `[project.scripts]` ops CLI, no release workflow); support matrix Debian 12+ / Ubuntu 24.04 LTS+; new global validation criterion (a tag produces all artifacts of the active channels from M4 on)
- `docs/roadmap.md`: V2 restructured from a catch-all list into vertical milestones — V2.1 download with format choice (source `.mscz`/`.gpx`/`.pdf`/`.midi`… vs derived `.mxl`/PDF export via a new `GET /scores/{id}/download-options`), V2.2 automatic page turning (`page_syncs`, no waveform display), V2.3 metadata scraping (IMSLP first, then MusicBrainz), V2.4 ASCII tab import (ASCII tab → MusicXML `<tab>` → existing MuseScore pipeline, with optional MIDI companion supplying exact durations via per-measure alignment and pitch-equivalence check `tuning[string] + fret == midi note`; partial per-measure match accepted with a metadata warning, only a massive mismatch fails), V2.5 publication channels 2 & 3; playlists, favourites, transposition and export dropped from V2; tablature display needs no milestone (alphaTab renders each staff in its original mode by default, the derived `.mxl` already carries it)
- `docs/roadmap.md`: user-editable thumbnails (online image URL or PNG/JPEG upload) added to the M2 scope; online metadata scraping (IMSLP first, then MusicBrainz) added to V2
- Upload: PDF/MIDI/MP3/OGG scores are `ready` immediately (natively readable); only notation formats (`.mscz`, `.gpx`, `.gp`, `.gp5`) stay `pending` and go through the conversion worker

### Added

- M6 deployment foundation + channel 1 (manual install):
  - operations CLI as a `[project.scripts]` entry point — `lemoncello serve | worker | migrate | init-db | rescan | doctor` (`backend/lemoncello/cli.py`); all operational logic lives in the package, never in shell scripts; the wheel ships the Alembic migrations (`hatch force-include`) so `lemoncello migrate` works outside the repository tree (repo-root fallback in a source checkout)
  - `lemoncello doctor` (`backend/lemoncello/doctor.py`): one `[ok]`/`[warn]`/`[fail]` line per prerequisite with an actionable hint — JWT secret, database, migrations head, Redis, `DATA_DIR` writability, MuseScore binary + probed version (`generator_version`), `xvfb-run`, `pdftoppm`, Leland/Bravura fonts, soundfonts; exit 1 on any failure
  - `lemoncello rescan [--library <id>]` shares `lemoncello/rescan.py` with the API endpoint `POST /libraries/{id}/rescan` (derived files deleted + re-queued, custom thumbnails preserved)
  - single configuration via `/etc/lemoncello.env`: systemd `EnvironmentFile=` in production, `config.py` falls back to `/etc/lemoncello.env` when no `./.env` exists (dev unchanged)
  - `scripts/install.sh`: non-interactive, idempotent, flag-driven (`--env-file`, `--data-dir`, `--version`, `--wheel`, `--base-url`, `--upgrade`); installs system packages (PostgreSQL, Redis, xvfb, fonts, poppler, libmagic, ALSA/FUSE), MuseScore Studio 4 via the official AppImage at a pinned version, the `lemoncello` service user, the dedicated venv `/opt/lemoncello/venv` + wheel from the GitHub Release, `/etc/lemoncello.env` (created once with a generated `JWT_SECRET`), `/data`, DB role/database, systemd units; ends on a green `/health`; `--upgrade` = pg_dump backup → wheel → migrate → restart
  - `scripts/lemoncello-api.service` / `scripts/lemoncello-worker.service` (`User=lemoncello`, `EnvironmentFile=/etc/lemoncello.env`, `Restart=always`, CLI `serve`/`worker`)
  - `docs/install-manual.md` (user-facing manual install doc), `docs/dev/m6-verification.md`
  - 25 new pytest tests in `backend/tests/test_cli.py` (parser, migrate wiring, doctor checks + exit codes, shared rescan, CLI rescan, API rescan regression)
  - CI: `lemoncello --help` smoke step; release workflow: wheel smoke test now also checks the CLI binary and the packaged migrations
- M5 OIDC compatibility:
  - OIDC client (`lemoncello/oidc.py`, authlib): discovery, Authorization Code + PKCE (S256), token exchange, ID-token validation against the provider JWKS (signature + `iss`/`aud`/`exp`/`nonce` claims); SSO enabled when `OIDC_ISSUER` + `OIDC_CLIENT_ID` + `OIDC_CLIENT_SECRET` are set, `OIDC_REDIRECT_URI` defaults to `{BASE_URL}/auth/oidc/callback`; no IdP embedded, config env-only
  - flow state (state + nonce + PKCE verifier) in a short-lived httponly cookie signed with `JWT_SECRET` — no session store
  - `GET /auth/config` (public): `oidc_enabled` + `allow_local_registration` for the login page; `GET /auth/oidc/login` (303 to the IdP, or clean redirect to the login page when the IdP is unreachable); `GET /auth/oidc/callback` (state check, code exchange, auto-provisioning on first login, linking by email onto the same `users` row, JWT handed to the SPA in the URL fragment `#token=…`, readable `oidc_error` redirects on failure)
  - registration gate: `ALLOW_LOCAL_REGISTRATION` (default `true`); `POST /auth/register` → 403 when `false` and OIDC enabled; local registration always available when OIDC is off
  - bootstrap rule: the first **local** account becomes the server admin; OIDC-provisioned accounts are always normal users (no schema change — `oidc_subject` / nullable `password_hash` shipped in M1)
  - settings + `.env.example`: new `ALLOW_LOCAL_REGISTRATION`, `FRONTEND_URL` (SPA origin for the post-callback redirect; dev `http://localhost:5173`)
  - frontend: SSO button on the login page only when OIDC is enabled, create-account tab hidden when registration is closed, `?oidc_error=` displayed, new `/auth/callback` route reading the JWT from the URL fragment, Vite proxy forwards `/auth/oidc/*` full-page navigations to the API
  - 12 new pytest tests in `backend/tests/test_oidc.py` (network mocked at the `lemoncello.oidc` boundary, signed flow cookie real): config flags, gate, bootstrap, provisioning/reuse/linking, state/CSRF, IdP errors
  - `docs/dev/m5-verification.md`
- M4 PDF player + release mechanics:
  - single version source: `lemoncello.__version__` via `importlib.metadata` (the `0.1.0` duplicated in `api.py` removed; FastAPI app version, `GET /` and `GET /health` all read it)
  - `GET /health` extended (`lemoncello/health.py`): version + PostgreSQL (`SELECT 1`) and Redis (`PING`) checks — `{"status": "ok"|"degraded", "version": …, "checks": {"database": …, "redis": …}}`, 200 when ok, 503 when degraded; consumed by `install.sh`/Proxmox/compose healthchecks from M6
  - audio tracks API (`routers/audio_tracks.py`): `POST /scores/{id}/audio-tracks` (manager+, multipart, python-magic validated MP3/OGG/MIDI, stored under the score folder `audio/`, optional `midi_channel_map` JSON for MIDI), `GET` list (any member), `PATCH` label/default/`midi_channel_map` (default is exclusive), `DELETE` (row + file), `GET .../download`; `audio_tracks` embedded in `ScoreOut`
  - `GET /scores/{id}/pdf-player`: PDF routing info — source PDF else derived `pdf_export` (`has_pdf`/`pdf_file_id`) + audio tracks
  - frontend: `react-pdf` + `pdfjs-dist`; PDF player page at `/scores/:id/pdf` (page-by-page PDF.js rendering, zoom, manual page turning via keyboard ←/→/Space/PgUp/PgDn/Home/End, Prev/Next buttons and click/tap zones on the page edges), audio transport with track selector — MP3/OGG via native `<audio>` (play/pause/seek), MIDI via a hidden alphaTab instance with per-track mute/solo (`src/components/MidiAudioPlayer.tsx`, names from `midi_channel_map`); switching audio tracks without reloading the page
  - frontend: routing by type — PDF scores open `/scores/:id/pdf`, playable notation scores `/scores/:id/play`; the notation player links PDF scores to the PDF player; score edit dialog (manager+) gained an audio-track upload/default/delete section
  - release mechanics: `.github/workflows/release.yml` — on `v*` tags, checks tag == package version, builds wheel + sdist (`uv build`), smoke-tests the wheel in a throwaway venv outside the repo, creates the GitHub Release with the artifacts; `docs/dev/release.md` (tag → artifacts procedure, wheel via GitHub Releases only, default port 8000, dedicated venv, support matrix Debian 12+ / Ubuntu 24.04 LTS+)
  - 15 new pytest tests: `backend/tests/test_health.py` (version single source, /health ok/degraded, real DB check) and `backend/tests/test_audio_tracks.py` (CRUD, permissions, MIME, default exclusivity, delete cleans files, pdf-player routing)
  - image uploads are downscaled server-side (Pillow) to the fixed display height, keeping the aspect ratio: custom score thumbnails → 200 px, library covers → 120 px, conversion-generated first-page thumbnails → 200 px; images already small enough are stored byte-identical (animated GIFs keep their frames); `backend/tests/test_images.py` (9 tests)
  - UI: brand (logo + "Lemoncello") links to the site root; player pages link back to the score's library (name shown) instead of the root; back link moved inline next to the page title; compact page-head margins; player canvases fill the viewport height (flex layout instead of fixed calc offsets); score thumbnails capped at 200 px height with the app background color
  - PDF player: fit modes (full width / full height / full page / custom zoom) computed from the PDF viewport and the container size (ResizeObserver), and a full-screen button on the PDF page (Fullscreen API, page head hidden in `:fullscreen`)
  - PDF player transport unified with the notation player layout: play/pause + stop on the left, time cursor (flex slider) and audio-track selector right after, page controls moved to the far right before the full-screen button; playback controls disabled and the track selector shows "No audio track found" when the score has no audio track; MIDI tracks are driven from the same transport via a headless alphaTab engine (`MidiAudioEngine`, imperative play/stop/seek handle)
  - 2 new pytest tests in `backend/tests/test_audio_tracks.py`: a PDF score with several attached music files (MP3/OGG/MIDI) lists every track in `pdf-player` with its default flag and downloads each one; an audio file can also be attached as an additional source file of a PDF score
  - MIDI audio tracks are rendered to MP3 server-side by the worker (`lemoncello.convert_audio_track`, MuseScore headless subprocess; migrations `a1b2c3d4e5f6`/`b2c3d4e5f6a7` add `audio_tracks.converted_storage_path`/`conversion_error`): the alphaTab 1.9 npm bundle has no MIDI file importer ("No compatible importer found"), so MIDI tracks play through the native `<audio>` element once converted — `ready`/`error` flags on `AudioTrackOut`, 409 from the download endpoint while pending or with the error message when failed, `POST /scores/{id}/audio-tracks/{track_id}/retry` (manager+) to re-queue (also unblocks tracks uploaded before the conversion was wired), PDF player polls until ready and offers a "Retry conversion" button; the per-channel MIDI mixer is dropped accordingly (`midi_channel_map` still stored)
  - PDF player: audio-track uploads now invalidate the `pdf-player` query, so the track list refreshes without a manual page reload
  - UI: score status badge only shown for `pending`/`processing` (no badge = ready; failed keeps its error message); the duration estimate was removed (unreliable — e.g. 946s for a few-second piece — and not displayed): dropped from the conversion metadata extraction and from the list/grid views; the edit-metadata dialog now reads the score from the refetched list, so audio-track uploads/deletes appear immediately without closing the dialog
  - `docs/dev/m4-verification.md`
- M3 notation player:
  - `playback_settings` table (Alembic migration `f8d2444dd313`, composite PK `(score_id, user_id)`, JSONB settings) for per-user per-score playback settings (per-track mute/solo/volume, tempo, zoom), cascade-deleted with the score or user
  - `GET /scores/{id}/player` (any member): routing info — `playable` only when the score is `ready` with a derived `.mxl`; a PDF score can never open the notation player
  - `GET`/`PUT /scores/{id}/playback-settings` (any member incl. guest): read/upsert the caller's own settings, validated (tempo 0.25–4, zoom 0.25–4, volume 0–2, 422 otherwise), isolated per user
  - soundfonts: `GET /soundfonts` lists the detected `.sf2`/`.sf3` files (`SOUNDFONTS_DIR` directory, or the single `SOUNDFONT_PATH` file, first one = default); `GET /soundfont` serves the default, `GET /soundfonts/{name}` a named one — names must match a detected file exactly, so path traversal is a 404; `PATCH /auth/me` merges per-user preferences (`users.preferences`) and remembers the selected soundfont; 404 with a readable message when nothing is configured (soundfonts are deployment assets, not shipped)
  - frontend player: soundfont picker in the transport bar (choice persisted per user via `PATCH /auth/me`, hot-swapped in alphaSynth without reloading the score)
  - frontend: `@coderline/alphatab` (MIT) player page at `/scores/:id/play` — `.mxl` + soundfont fetched with the Bearer token, alphaTab with animated beat cursor + auto-scroll + lazy loading, transport bar (play/pause/stop/seek/tempo/zoom), per-track mixer (mute/solo/volume), settings loaded on mount and saved debounced via `PUT /scores/{id}/playback-settings`; non-playable scores (PDF, pending, failed) show an explicit message, never a blank screen; score titles link to the player when playable
  - 34 new pytest tests: `backend/tests/test_player.py` (player routing, settings CRUD/isolation/roles/422/cascade, soundfont 401/404/200) and `backend/tests/test_soundfonts.py` (soundfonts listing/serving/traversal-protection, `PATCH /auth/me` preferences)
  - `docs/m3-verification.md`
- UI: library covers — `PUT /libraries/{id}/cover` (owner+, multipart; PNG/JPEG/WebP/GIF validated with python-magic, size limit) and `GET /libraries/{id}/cover` (any member); `LibraryOut.has_cover`; image helpers shared in `lemoncello/images.py` (score thumbnails refactored onto it); the cover lives as `cover.<ext>` in the library folder and is removed with it on delete; 4 new tests in `backend/tests/test_libraries.py`
- UI: Libraries page — fixed-height cover slot between the title and the description (empty placeholder when the library has no cover), per-card ⋮ context menu (owner/admin) with **Edit library** (name/description/cover dialog) and **Delete Library**, cover upload in the create-library dialog
- UI: the score upload dialog now accepts an optional thumbnail, uploaded right after the score via `PUT /scores/{id}/thumbnail`
- UI: site logo `frontend/public/logo.svg` wired into the graphic charter — favicon (`index.html`), large centered icon on the login page, small icon left of the "Lemoncello" title in the top bar
- M2 conversion pipeline:
  - Celery worker `lemoncello/worker.py` (`uv run celery -A lemoncello.worker worker`), broker/result from `REDIS_URL`, one conversion at a time per worker (`worker_prefetch_multiplier=1`), task time limits from `CONVERSION_TIMEOUT_SECONDS`
  - conversion core `lemoncello/conversion.py`: `xvfb-run -a $MSCORE_PATH -o score.mxl original.{mscz,gpx,gp,gp5}` subprocess (GPL containment; output-file existence checked, not the exit code — the MuseScore 4 CLI fails silently), derived PDF export, first-page PNG thumbnail via `pdftoppm` (poppler-utils), metadata extraction from the `.mxl` (title, composer, duration), states `pending → processing → ready/failed` with a readable `metadata.error`
  - `generator_version` (MuseScore version) recorded on every derived file; custom thumbnails survive rescans
  - uploads of notation formats enqueue `lemoncello.convert_score`; `POST /scores/{id}/retry` (manager+, works from `failed` and from a stuck `processing`) and `POST /libraries/{id}/rescan` (manager+, deletes derived files and re-queues the whole library, tags/metadata intact)
  - `GET /scores/{id}/files/{file_id}/download` now serves derived files too; `GET /scores/{id}/thumbnail`
  - user-replaceable thumbnail `PUT /scores/{id}/thumbnail` (manager+): PNG/JPEG/WebP/GIF upload (python-magic validated) or online image URL fetched and validated server-side
  - settings: `MSCORE_PATH`, `PDFTOPPM_PATH`, `CONVERSION_TIMEOUT_SECONDS`, `MAX_THUMBNAIL_BYTES`, `THUMBNAIL_URL_TIMEOUT_SECONDS`
  - 24 new pytest tests (fake mscore/pdftoppm binaries: success, silent-failure, missing source, retry, rescan, thumbnails incl. blank-field Swagger cases, permissions) + one real-conversion integration test marked `slow` (`backend/tests/fixtures/real.mscz`, runs with `pytest -m slow`, deselected by default and skipped in CI)
  - frontend: status badges with polling while conversions run, retry and rescan buttons (manager+), thumbnail display and custom thumbnail upload; upload dialog with directly editable metadata fields; per-card context menu (⋮) with **Edit metadata** dialog (all score fields + thumbnail upload) and **Delete score** (manager+); **Sign out** always visible in the top bar next to the user name; **+** button next to the "Libraries" title opening a new-library pop-up; Upload/Rescan buttons grouped on the right of the page head
  - `docs/m2-verification.md`
- M1 application core (auth, libraries, scores):
  - v1 schema + Alembic migration `bdc7337ccc0c`: `users` (CITEXT email, `is_admin`, `oidc_subject`, `preferences` JSONB), `libraries`, `library_roles` (guest/manager/owner), `scores` (status enum, `metadata` JSONB), `source_files` (SHA-256), `derived_files`, `audio_tracks`, with indexes and FK cascades
  - local auth: `POST /auth/register`, `POST /auth/login`, `GET /auth/me`; argon2id hashing (argon2-cffi), JWT Bearer sessions (`JWT_SECRET`, `JWT_EXPIRE_MINUTES`); first registered account becomes admin
  - libraries CRUD + member role management (last-owner guard), visibility restricted to libraries with a role (admins see all)
  - scores: upload endpoint with streamed SHA-256 duplicate detection (409), python-magic MIME validation (415), upload size limit (413), files stored under `{DATA_DIR}/libraries/{library_id}/scores/{score_id}/`; metadata CRUD; download; delete removes the score folder with no orphan rows; scores created `pending`
  - paginated listing `GET /scores` and `GET /libraries/{id}/scores` with `view`, `sort`, `order`, `page`/`page_size`, filters (`library_id`, `tag`, `instrument`, `q`, `status`)
  - permission dependencies by role (manager+ upload/edit/delete, owner manages members, admin bypass)
  - frontend: login/register page, libraries grid, score grid/list with sort/search/tag filter/pagination and upload button; Vite dev proxy to the API; react-router-dom + TanStack Query
  - 65 pytest tests on the dedicated `lemoncello_test` database via `DATABASE_URL` (auth, role × endpoint matrix, upload/dedup/MIME, pagination, deletion)
  - CI: PostgreSQL 16 service + `libmagic1t64` for the test job, `UV_PYTHON=3.12` pinned
  - `docs/m1-verification.md`
- M0 project foundation:
  - repository layout (`backend/`, `frontend/`, `docs/`, `scripts/`) with a uv-managed Python project (`pyproject.toml`, `uv.lock`, package `backend/lemoncello`)
  - backend dependencies: FastAPI, Uvicorn, SQLAlchemy, Alembic, pydantic-settings, psycopg, Redis, Celery
  - dev tooling: ruff (lint + format), pytest
  - `.env.example` and Pydantic settings (`backend/lemoncello/config.py`)
  - Alembic initialized (`alembic.ini`, `migrations/`), `env.py` wired to `DATABASE_URL`
  - minimal FastAPI app `lemoncello.api:app` (`GET /`, `GET /health`, Swagger UI at `/docs`)
  - frontend scaffold: React 18 + TypeScript + Vite + pnpm, blank page, dev server on :5173, working production build
  - GitHub Actions CI (`.github/workflows/ci.yml`): ruff + pytest on every push/PR (validated green on first push)
  - `docs/m0-verification.md`: what M0 delivers and how to verify it
  - `CHANGELOG.md` (Keep a Changelog format) and a restructured project `README.md` (About / Installation & deployment / Development / Contributing / License)
  - `LICENSE`: GPL-3.0-or-later, (C) 2026 Bylos <bylos@jolibergo.fr>

### Fixed

- UI: the whole score card (grid view) is clickable and opens the player when the score is playable (except the ⋮ context menu, which stops propagation); score thumbnails are also linked; library covers were already linked
- Player UI: soundfont loading deadlock fixed — in alphaTab 1.9 `api.playerReady` is `readyForPlayback` (needs soundfont+midi), so the soundfont is now loaded by polling `api.player` until the worker exists (`api.loadSoundFont` is a silent no-op before that); `soundFontLoadFailed`/`error` events surface a visible banner; initial render shows ALL tracks (`api.load()` without track indexes renders only the first track — the instrument filter is applied explicitly on `scoreLoaded` and re-applied after a zoom-triggered api recreation via a ref); track filter dropdown (left of the soundfont picker) renders a single instrument via `renderTracks`; mixer widened to 360px with wrapping names; fullscreen toggle at the right end of the transport bar (browser Fullscreen API, mixer/header hidden in `:fullscreen`); duration line removed (already shown next to the time slider)
- Player UI: `positionChanged` is now wired from the api-level `playerReady` event (`api.player` is null until the alphaSynth worker boots — the time slider stayed at 00:00); playback cursor is now visible (alphaTab ships no visual style for `.at-cursor-bar`/`.at-cursor-beat` — styled in our CSS; `playerMode` set to `EnabledSynthesizer` since it defaults to `Disabled` in 1.9); zoom slider recreates the alphaTab instance with the new `display.scale` (debounced 250 ms, score/soundfont bytes cached — the scale applied at construction is the reliable path; live `updateSettings()`+`render()` through the worker renderer did not take effect in the browser); queries `player`/`playback-settings` use `staleTime: Infinity` + no window-focus refetch so the instance is not recreated behind the user's back; score renders on a forced light background (black notation on white); `enableSeekToClick` seeks playback to the clicked beat; play/pause/stop are icon buttons (triangle morphs to pause while playing); mixer mute/solo are toggle buttons (yellow/red when active) in a condensed row
- Frontend dev server: `@coderline/alphatab` added to `optimizeDeps.exclude` — Vite's dep optimizer broke `alphaTab.worker.mjs` (alphaSynth WASM worker) in dev mode, so the player rendered nothing and playback never started; the worker file is now served correctly (production build was already fine). Also: the dev proxy now covers `/soundfont` and `/soundfonts`, previously only `/auth`/`/libraries`/`/scores` were proxied, so soundfont requests failed in the browser
- Conversion: tool subprocesses (mscore AppImage, pdftoppm) now run with a sanitized environment (`LD_LIBRARY_PATH`/`LD_PRELOAD` stripped) — when the worker is started from a VSCode terminal, the bundled `libstdc++.so.6` leaked into the AppImage and broke Qt6 with `version 'GLIBCXX_3.4.29' not found`; regression test in `backend/tests/test_conversion.py`
- UI: Vite dev proxy no longer forwards browser navigations (`Accept: text/html`) to the API — refreshing a SPA route such as `/libraries/:id` returned the API's 401 `{"detail": "Not authenticated"}` as a blank page; navigations now fall through to `index.html` while XHR/fetch calls stay proxied
- Frontend: score thumbnails are now fetched with the Bearer token (blob URL) — a plain
  `<img src>` cannot send the `Authorization` header and got 401, so thumbnails never
  displayed in the UI
- Frontend: after a custom thumbnail upload, the card image now refreshes immediately
  (the thumbnail component refetches when `thumbnail_file_id` changes; a manual page
  reload was previously required)
- Thumbnail replace: setting a new custom thumbnail no longer deletes the just-written
  file when the old and new images share the same extension (both use the
  `thumbnail_custom.<ext>` name) — the old row is removed but its file is only unlinked
  when the path differs (regression test added)
- Thumbnail `PUT /scores/{id}/thumbnail`: the file field is now declared with `File()`
  instead of `Form()`, so the OpenAPI schema is `multipart/form-data` and Swagger UI
  renders a real `-F` file upload (it previously showed a non-executable urlencoded `-d`
  body, causing a spurious 422)
- Thumbnail `PUT /scores/{id}/thumbnail`: a blank `url` form field (Swagger "send empty
  value") is now treated as absent, so uploading a file with an empty `url` no longer
  returns 422 (regression test added)
- Replaced deprecated `HTTP_422_UNPROCESSABLE_ENTITY` with `HTTP_422_UNPROCESSABLE_CONTENT`
  (Starlette deprecation warning in the test output)
- Frontend: removed the stale `pnpm.onlyBuiltDependencies` field from `package.json`
  (pnpm 12 warning; build approvals already live in `pnpm-workspace.yaml` `allowBuilds`)
- Upload: ZIP-based formats (`.mscz`, `.gpx`) are now detected via the ZIP container
  itself (`zipfile.is_zipfile` fallback) when libmagic reports the archive as
  `application/octet-stream` — fixes a 415 on CI runners with a different magic database
- Upload: if `DATA_DIR` is missing or not writable, the API now returns a readable 500
  ("Cannot write to storage directory …") instead of a bare "Internal Server Error",
  logs a warning at startup, and rolls back the pending score row; dev docs now include
  `sudo mkdir -p /data && sudo chown "$USER" /data`
