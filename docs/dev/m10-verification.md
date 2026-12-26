# M10 verification guide — Metadata enrichment (MusicBrainz)

M10 delivers user-triggered metadata enrichment of the score's `title` and
`composer` (artist/composer) fields from MusicBrainz, inside the score edition
dialog. For **recordings** it also proposes the release-group `genre` and the
album **cover** (applied as the score's custom thumbnail). `instruments` stays
manual; the flow adds no external link, no score file and no `year` value, and
introduces no new table.

> Note: the original roadmap planned `genre` to stay manual; the user explicitly
> extended the scope after testing (genre + cover for recordings, single search
> using all known song metadata with results sorted by artist, then type
> (Album first), then year ascending within each type).
> The deviation is recorded in `docs/dev/roadmap.md` (M10) and
> `docs/dev/architecture.md` (§2.5).

## What M10 delivers

### Backend

- `backend/lemoncello/musicbrainz.py` — MusicBrainz WS/2 client (httpx2, same
  HTTP stack as the OIDC client):
  - `search(entity_type, query, artist_name=None)` — returns
    `(candidates, used_artist)`. Work search (verbatim query, so MusicBrainz
    search syntax works: `moonlight sonata`,
    `composer:beethoven AND work:sonata`). Recording search uses **all the
    information already known about the song** through a fallback chain
    (first non-empty result set wins):
    1. the title — the input up to the first comma, so an artist typed after
       a comma (« All the small things, blink 182 ») does not pollute the
       exact title phrase — constrained via `arid:` to the known artist. The
       artist name (hint typed after the comma, then the user's `composer`
       field, then the file-extracted composer) is **resolved server-side to
       its MBID by `resolve_artist()`** through MusicBrainz's fuzzy artist
       search (free text): a raw `artistname:"…"` phrase needs the exact
       punctuation (« Blink 182 » with a space returns 0 results while the
       artist is « blink‐182 » with a U+2010 hyphen — diagnosed on a real
       score), which the fuzzy resolution tolerates;
    2. the title alone (no artist constraint);
    3. the full input as free text.
    Every recording query also carries **`status:Official`** (bootlegs and
    promo-only pressings are excluded — diagnosed on Radiohead « No
    Surprises », whose 271 raw matches drowned the OK Computer take under
    bootleg live albums; the official filter drops the count to 27) and is
    **paginated** — windows of 100 (`_SEARCH_FETCH_LIMIT`), up to 3 pages
    (`_MAX_PAGES`), deduplicated by MBID, stopping early when a page is short
    or the match count is covered — so a relevant take is never missed just
    because it sits past the first window. The top 10 are returned, **tagged by
    variant** (album / single / EP / compilation / live / remix / other —
    from release-group primary/secondary types, with whole-word title
    keywords like « live »/« remix » winning first so « stereo mix » is not a
    remix) and **sorted by artist, then by variant type (Album versions
    first), then by year ascending within each type** (oldest first, unknown
    year last — the original take surfaces at the top of each type), each
    candidate carrying its **album (release) name and date** so the user can
    verify the source.
    `used_artist` is the canonical resolved artist name (None when
    unconstrained).
  - `fetch_entity(entity_type, mbid)` — full details of one entity: a Work
    lookup with `inc=artist-rels` (composer = the explicit `composer`
    relationship only — performers, dedications etc. are ignored), a Recording
    lookup with `inc=artists+releases+release-groups` (artist credit with
    joinphrases, best release = official clean-Album release-group, earliest
    date) plus a release-group lookup with `inc=genres` (top 3 genres by
    count — often absent on MusicBrainz) and the canonical cover URL
    (`{COVERARTARCHIVE_BASE_URL}/release-group/{mbid}/front-500`, default
    `https://coverartarchive.org`).
  - API rules respected: contactable User-Agent (`MUSICBRAINZ_USER_AGENT`,
    default `Lemoncello/<version> ( https://github.com/Bylos/lemoncello )`;
    `MUSICBRAINZ_BASE_URL` overrides the endpoint), a process-wide throttle of
    one request per 1.1 s (MusicBrainz asks for max 1 req/s average per IP),
    no polling — every call is user-triggered.
  - **Response cache**: WS/2 responses are cached in memory per
    path+params for `MUSICBRAINZ_CACHE_TTL_SECONDS` (default 3600 s, 0
    disables). Cache hits skip both the HTTP request and the throttle wait.
    MusicBrainz rate-limits per IP and the flow re-fetches the same entity
    (preview, then apply), so repeat consultations of the same candidate
    cost 0 requests.
  - **503 retry**: a 503 (MusicBrainz load-shedding its busy search service —
    diagnosed via curl: `x-ratelimit-who: global` / `search-shed`, « The
    MusicBrainz web server is currently busy », while the instance's IP had
    1308/1900 quota remaining on the lookup zone) is retried up to
    `MUSICBRAINZ_MAX_ATTEMPTS` total attempts (default 5) with a capped
    exponential backoff (≤ 5 s per wait, ~13 s worst case) honoring the
    `Retry-After` header. Every attempt goes through the process-wide
    throttle, so the aggregate rate stays within the 1 req/s rule. Other
    errors (400/404/502) are not retried; failures are never cached. The
    final 503 error message includes MusicBrainz's own error text and the
    attempt count, and each retry is logged (uvicorn warning).
- New router `backend/lemoncello/routers/enrichment.py` (standard+ level,
  i.e. the metadata-edit permission; library visibility rules apply):
  - `GET /scores/{id}/enrichment/search?query=&entity_type=work|recording` —
    candidates (mbid, entity type, title, artist credit, disambiguation,
    variant, album name + date, match score). For recordings the search
    resolves the known artist (hint typed after a comma in the input, user
    `composer` field, or `metadata.extracted.composer` from the original
    file) to its MBID server-side and constrains via `arid:`, with fallbacks
    (title alone, then free text); the response echoes the canonical resolved
    artist name as `artist_filter`. Works expose the composer only at the
    preview step.
  - `GET /scores/{id}/enrichment/preview?mbid=&entity_type=` — one candidate
    against the score's current values, field by field: current → proposed
    with an action per field (`fill` / `overwrite` / `same` / `none`), plus
    for recordings the album name/date, disambiguation, variant, release-group
    genre, canonical cover URL and `cover_action` (`fill` / `overwrite` when a
    custom thumbnail exists / `none` when no cover is available).
  - `POST /scores/{id}/enrichment/apply` — body `{mbid, entity_type,
    apply_title, apply_composer, apply_genre, apply_cover, confirm_overwrite}`.
    The server re-fetches the entity by MBID (client-proposed values are never
    trusted), fills empty fields, skips identical/absent proposals, and
    refuses to overwrite a non-empty field — or an existing custom thumbnail
    for the cover — without `confirm_overwrite` (409 listing the conflicting
    fields, checked **before any side effect**). The cover is downloaded
    server-side from the Cover Art Archive and stored as the score's custom
    thumbnail (shared `fetch_url_thumbnail` helper); cover problems (none
    available, fetch failure) are **non-fatal notes**. Applied fields are
    recorded in `metadata.user_fields` like a manual edit, so the conversion
    worker never overwrites them later. Response: `{score, notes}`
    (`EnrichmentApplyOut`).
- Errors: MusicBrainz unreachable → 502, rate-limited (503) → 503, rejected
  query (400) → 422, each with a readable `detail`.

### Frontend

- `frontend/src/EnrichmentPanel.tsx`, embedded in the score edition dialog
  (`EditScoreDialog`, standard/admin only): one search step for both flows —
  entity-type selector + query input (Works: prefilled with the current title
  + composer, verbatim; Recordings: the title, prefilled with the score's
  title — the server adds the known-artist constraint automatically and the
  panel displays it) → candidate list → preview → apply.
  - **Recording results** come back sorted by artist, then by variant type
    (Album versions first), then by year ascending within each type (oldest
    first); the list renders an **artist group header** whenever the artist
    credit changes, and each row shows a **variant pill**
    (album/single/EP/compilation/live/remix/other), the title, disambiguation
    and the **album name + date**.
  - Preview: per-field current → proposed + action badge (the composer field
    is labelled « Composer » for a Work and « Artist » for a Recording), plus
    for recordings the variant pill, album name/date, disambiguation, the
    **cover image** (hidden if it fails to load), a **genre** row and a
    **cover** checkbox row (disabled with a « no cover » note when none is
    available) → field checkboxes (preselected when the action is fill or
    overwrite) → explicit overwrite-confirmation checkbox when any selected
    field would overwrite → apply. Non-fatal apply notes are displayed.
  - Applied values flow back into the dialog form and the score list
    refreshes. The candidate rows use a dedicated dark list style (overriding
    the global yellow primary-button background) with a light-gray variant
    pill for readable contrast.
- UI strings in all 12 languages (`scores.enrichment.*`); the i18n key-check
  script declares the `scores.enrichment` dynamic domain (work/recording) and
  `scores.enrichment.variant` (album/single/ep/compilation/live/remix/misc —
  the « other » variant maps to the key `variant_misc` because a key ending in
  `_other` would be mistaken for a CLDR plural form by the checker).

### Tests

`backend/tests/test_enrichment.py` (52 tests, HTTP mocked at the
`musicbrainz._http_get_json` seam — no real network): recording search using
all known metadata (fuzzy artist resolution to an MBID then `arid:`
constraint, canonical name echoed as `artist_filter`, comma-split of
« title, artist » inputs with the hint resolved before the stored composer,
fallback to the file-extracted composer, fallback chain when the artist is
unresolved / the arid-constrained search is empty / the title alone is empty
— free text last resort —, plain title search with no artist call at all when
no artist is known, `status:Official` appended to every recording query,
pagination beyond the first 100-result window), results sorted by artist then variant type (Album
first) then year ascending within each type (oldest first, unknown year
last) with credit-variant grouping (« Blink 182 » / « blink-182 » /
« blink‐182 » form one group), at most 10 returned, variant classification
(keywords win over release types, « stereo mix » is not a remix), Work search
and lookup mapping, composer-relationship vs artist-credit extraction, preview field
actions (including identical → same), recording preview with album/genre/cover
(overwrite action when a custom thumbnail exists, no release → no genre no
cover, empty genres), apply rules (fill / overwrite-needs-confirmation / same /
none / nothing-selected 422), recording apply (artist credit, genre fill,
genre overwrite confirmation), cover apply (fetch, no-cover note, fetch-failure
note, overwrite confirmation), permissions (guest 403 on all endpoints,
standard OK, restricted library without grant 403, unknown score 404), the
request throttle, contactable User-Agent + `fmt=json`, 503/502/422 error
mapping end to end, the response cache (hit, TTL expiry, disabled, and
preview → apply hitting MusicBrainz only once per entity), and the 503 retry
(transient 503 then success with backoff asserted, exhaustion after
`MUSICBRAINZ_MAX_ATTEMPTS`, failures never cached).

## Verification commands

All from the repository root unless noted.

### Step 0 — quality gate

```bash
uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / 73 files already formatted / 354 passed, 1 deselected
cd frontend && pnpm build
# expect: i18n key check OK (12 locales in sync), tsc clean, vite build succeeds
```

### Step 1 — API scenario via Swagger UI

```bash
uv run uvicorn lemoncello.api:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000/docs
```

1. Authorize with a standard or admin account (the bootstrap admin works).
2. Upload a score (or reuse an existing one) and note its `id`. Clear its
   `composer` with `PATCH /scores/{id}` (`{"composer": null}`) to see the
   « fill » path.
3. `GET /scores/{id}/enrichment/search?query=moonlight%20sonata&entity_type=work`
   → expect 200 with a list of Works (title, mbid, score; `composer` null at
   this stage).
4. `GET /scores/{id}/enrichment/preview?mbid=<mbid>&entity_type=work` → expect
   200: `entity_type: "work"`, proposed title + composer (e.g. "Ludwig van
   Beethoven"), `fields.title.action: "overwrite"` (title is never empty) and
   `fields.composer.action: "fill"`.
5. `POST /scores/{id}/enrichment/apply` with
   `{"mbid": "...", "entity_type": "work", "apply_composer": true}` → expect
   200, `composer` filled, `title`/`genre`/`instruments` untouched, `notes: []`.
6. Same call with `"apply_title": true` and no `confirm_overwrite` → expect
   409 naming `title`; retry with `"confirm_overwrite": true` → 200, title
   updated.
7. Modern flow: set the score's `composer` (e.g. `PATCH /scores/{id}` with
   `{"composer": "Blink 182"}`), then
   `GET /scores/{id}/enrichment/search?query=All%20the%20small%20things,%20blink%20182&entity_type=recording`
   → expect 200: `artist_filter` echoes the canonical resolved artist name
   (e.g. « blink‐182 » — the fuzzy artist search tolerates the space/hyphen
   variant that defeats a raw `artistname:` phrase), at most 10 recordings
   constrained via `arid:` to that artist, sorted by artist then type (Album
   first) then year ascending within each type, each
   tagged by `variant` with `album` + `album_date` (the original album
   version first). Only the part before the comma enters the title phrase.
   Clear the composer (`{"composer": null}`) → the search falls back to the
   composer extracted from the original file if any, otherwise to the title
   alone (`artist_filter: null`).
8. `GET /scores/{id}/enrichment/preview?mbid=<recording-mbid>&entity_type=recording`
   → expect 200 with the artist credit, `album`, `genre` (often null — the
   release-group has no tags), `cover_url` (Cover Art Archive front-500) and
   `cover_action` ("fill" if the score has no custom thumbnail).
9. `POST /scores/{id}/enrichment/apply` with
   `{"mbid": "...", "entity_type": "recording", "apply_genre": true, "apply_cover": true}`
   → expect 200: `genre` filled (if proposed), the cover stored as the
   score's custom thumbnail (check `GET /scores/{id}/thumbnail`), `notes`
   listing any non-fatal cover problem. Re-apply with `apply_cover` and no
   `confirm_overwrite` → 409 naming `cover`.
10. Error paths: stop the network (or set `MUSICBRAINZ_BASE_URL` to an
    unreachable host and restart) → search returns 502 with a readable detail.

### Step 2 — UI scenario

```bash
cd frontend && pnpm dev   # http://localhost:5173 (proxies the API on :8000)
```

1. Log in as a standard/admin user, open a library, open a score's ⋮ menu →
   « Edit metadata ».
2. In the « Metadata enrichment (MusicBrainz) » panel, keep « Work
   (classical) », click Search → candidates appear with a Work chip. Click one
   → the preview shows Title and Composer rows (composer labelled
   « Composer ») with current → proposed values and action badges.
3. Switch the selector to « Recording (modern) » → the title input appears
   (prefilled with the score's title). Search → the panel shows the known
   artist used as constraint (user composer, or the composer extracted from
   the original file), and the results come back grouped under **artist
   headers**, sorted by artist then type (Album first) then year ascending
   within each type; each row shows a variant pill
   (Album, Single, Live, Remix…), the title and the album name + date, with
   the oldest Album take at the top of each artist group.
4. Click a recording → the preview shows the variant pill, album name/date,
   the cover image, Title/Artist/Genre rows (Artist label this time) and a
   Cover checkbox. Tick the fields to apply; if a badge says « overwrites the
   existing value », the confirmation checkbox appears and Apply stays
   disabled until it is ticked.
5. Apply → the form fields update with the MusicBrainz values, the cover
   becomes the score's thumbnail, a success message (and any non-fatal notes)
   shows; close the dialog (Save) and confirm the score card/list shows the
   new title/composer/genre/thumbnail. Instruments are unchanged.
6. As a guest user, the ⋮ menu shows no « Edit metadata » entry and the
   enrichment endpoints return 403.

## Validation criteria mapping

Original roadmap criteria (the genre/cover extension is a user-directed scope
change, recorded in the roadmap):

- [x] Classical Work search → preview → apply fills empty `title`/`composer`
      fields; existing values remain untouched without explicit confirmation —
      step 1.3-1.6 + `test_preview_work_shows_entity_type_and_field_actions`,
      `test_apply_fills_empty_composer_and_preserves_everything_else`,
      `test_apply_overwrite_requires_explicit_confirmation`.
- [x] Modern Recording search → preview → apply fills empty `title`/`composer`
      with the recording title and artist credit — steps 1.7-1.8 +
      `test_search_recordings_uses_all_known_metadata`,
      `test_apply_recording_fills_artist_credit`.
- [x] `genre` and `instruments` remain manually editable — `instruments` is
      never touched by the flow
      (`test_apply_fills_empty_composer_and_preserves_everything_else`);
      `genre` is now enrichable for recordings per the user's scope change
      (`test_apply_recording_fills_empty_genre`,
      `test_apply_genre_overwrite_requires_confirmation`).
- [x] The flow adds no external link, score file or `year` value — same test
      (metadata keys stay `{"user_fields"}`, source files untouched); the
      cover is stored as a derived custom thumbnail, not a source file.
- [x] Pytest with mocked HTTP responses covers Work/Recording mapping,
      field-preservation rules, permissions, rate limiting and 503 handling —
      `backend/tests/test_enrichment.py` (45 tests); the manual UI scenario is
      step 2.
- [x] The complete global quality gate remains green and blocking — step 0.

Added capabilities (user-directed scope change):

- [x] Single recording search using all known song metadata (title + known
      artist from user fields or the original file, resolved server-side to
      an MBID via the fuzzy artist search, then `arid:`-constrained) —
      step 1.7 +
      `test_search_recordings_uses_all_known_metadata`,
      `test_search_recordings_comma_split_title_and_artist_hint`,
      `test_search_recordings_falls_back_to_extracted_composer`,
      `test_search_recordings_without_known_artist`,
      `test_search_recordings_fallback_when_artist_unresolved`,
      `test_search_recordings_arid_empty_falls_back_to_title_only`,
      `test_search_recordings_fallback_to_free_text`.
- [x] Results sorted by artist, then by variant type (Album first), then by
      year ascending within each type (oldest first, unknown year last),
      tagged by variant, max 10 returned, album name shown —
      `test_search_recordings_sorted_by_artist_then_type_then_year`,
      `test_search_recordings_within_type_sorted_by_year_ascending`,
      `test_search_recordings_groups_credit_variants_of_one_artist`,
      `test_variant_keywords_win_over_release_types`,
      `test_variant_stereo_mix_is_not_a_remix`,
      `test_variant_from_release_group_types`,
      `test_search_recordings_returns_at_most_10`.
- [x] Release-group genre proposed and applicable (confirmation-gated) —
      step 1.9-1.10 + `test_preview_recording_shows_album_genre_and_cover`,
      `test_apply_recording_fills_empty_genre`.
- [x] Canonical cover proposed and applied as custom thumbnail (non-fatal
      notes on failure) — step 1.10 +
      `test_apply_cover_fetches_the_cover_art`,
      `test_apply_cover_without_cover_returns_a_note`,
      `test_apply_cover_fetch_failure_returns_a_note`,
      `test_apply_cover_overwrite_requires_confirmation`.

## Notes and limits

- **Artist credit strings vary for the same artist** (« Blink 182 »,
  « blink-182 », « blink‐182 » with a U+2010 hyphen — all linked to the same
  MBID): sorting and UI grouping normalize separators (spaces and Unicode
  dashes → one ASCII hyphen, case-folded) so one artist forms a single group.
  Without it, a fragment sorting earlier as a plain string pushed its
  compilations ahead of the original album takes (observed end-to-end on the
  « All the Small Things » score before the fix; after it, the *Enema of the
  State* original ranks first and its preview proposes the genre « punk rock,
  pop punk, alternative rock » and the album cover).
- **Artist resolution is server-side and fuzzy** (diagnosed on a real score):
  a raw `artistname:"…"` phrase constraint returns 0 results when the
  punctuation differs from MusicBrainz's canonical artist name (« Blink 182 »
  with a space vs « blink‐182 » with a U+2010 hyphen). The search therefore
  resolves the known artist name through the artist endpoint (free text — a
  phrase query there would need the exact punctuation too) and constrains via
  `arid:`; when resolution or the constrained search yields nothing, it falls
  back to the title alone, then to the full input as free text. Cost: one
  extra throttled request per search (cached like the others).
- `scores.title` is NOT NULL in the schema, so the title action is practically
  always `overwrite` (confirmation required) or `same` — the « fill » path
  applies to `composer` and `genre` (nullable). This follows the milestone
  rule « never overwrites a non-empty field without explicit confirmation »
  literally.
- The MusicBrainz **genre is often absent**: genres live on the release-group
  as community tags, and many release-groups have none — the preview then
  proposes nothing and the genre row shows « no proposal ». There is no
  fallback to the artist's tags (kept simple; the user applies genre manually
  in that case).
- The cover is the canonical Cover Art Archive **front-500** image of the
  release-group (307 redirect to archive.org, CORS `*`). It is downloaded
  server-side at apply time and stored like any custom thumbnail
  (`MAX_THUMBNAIL_BYTES` / `THUMBNAIL_URL_TIMEOUT_SECONDS` apply); the browser
  only displays the URL in the preview.
- The throttle is process-wide (per API process): several users enriching
  simultaneously share the 1 req/s budget, as MusicBrainz rates per IP. The
  response cache (default TTL 1 h) absorbs repeat consultations; it is
  per-process and in-memory, so an API restart clears it.
- Audit of outbound calls: MusicBrainz is only contacted by the enrichment
  endpoints (artists / search / preview / apply) — no worker, no CLI, no
  polling. The other outbound HTTP calls are OIDC (to the configured IdP), the
  custom thumbnail URL fetch (user-provided URLs) and the Cover Art Archive
  fetch at cover apply; none touches MusicBrainz outside the enrichment flow.
- Translations of the new UI strings are AI-generated, like the rest of the
  dictionaries, and need review.
