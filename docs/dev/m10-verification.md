# M10 verification guide — Metadata enrichment (MusicBrainz)

M10 delivers user-triggered metadata enrichment of the score's `title` and
`composer` (artist/composer) fields from MusicBrainz, inside the score edition
dialog. `genre` and `instruments` stay manual; the flow adds no external link,
no file and no `year` value, and introduces no new table.

## What M10 delivers

### Backend

- `backend/lemoncello/musicbrainz.py` — MusicBrainz WS/2 client (httpx2, same
  HTTP stack as the OIDC client):
  - `search(entity_type, query)` — Work or Recording search (limit 10). The
    query is passed verbatim, so MusicBrainz search syntax works
    (`moonlight sonata`, `composer:beethoven AND work:sonata`).
  - `fetch_entity(entity_type, mbid)` — full details of one entity: a Work
    lookup with `inc=artist-rels` (composer = the explicit `composer`
    relationship only — performers, dedications etc. are ignored), a Recording
    lookup (artist credit with joinphrases).
  - API rules respected: contactable User-Agent (`MUSICBRAINZ_USER_AGENT`,
    default `Lemoncello/<version> ( https://github.com/Bylos/lemoncello )`;
    `MUSICBRAINZ_BASE_URL` overrides the endpoint), a process-wide throttle of
    one request per 1.1 s (MusicBrainz asks for max 1 req/s average per IP),
    503 rate-limit responses surfaced as a readable error (never retried
    blindly), no polling — every call is user-triggered.
  - **Response cache**: WS/2 responses are cached in memory per
    path+params for `MUSICBRAINZ_CACHE_TTL_SECONDS` (default 3600 s, 0
    disables). Cache hits skip both the HTTP request and the throttle wait.
    MusicBrainz rate-limits per IP and the flow re-fetches the same entity
    (preview, then apply), so without the cache each candidate click cost a
    request; with it, search → preview → apply costs 2 HTTP requests and
    repeat consultations of the same candidate cost 0. Search results are
    limited to 10 candidates (`_SEARCH_LIMIT`).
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
    candidates (mbid, entity type, title, artist credit for Recordings, match
    score). Works expose the composer only at the preview step.
  - `GET /scores/{id}/enrichment/preview?mbid=&entity_type=` — one candidate
    against the score's current values, field by field: current → proposed
    with an action per field (`fill` / `overwrite` / `same` / `none`).
  - `POST /scores/{id}/enrichment/apply` — body `{mbid, entity_type,
    apply_title, apply_composer, confirm_overwrite}`. The server re-fetches
    the entity by MBID (client-proposed values are never trusted), fills empty
    fields, skips identical/absent proposals, and refuses to overwrite a
    non-empty field without `confirm_overwrite` (409 listing the conflicting
    fields). Applied fields are recorded in `metadata.user_fields` like a
    manual edit, so the conversion worker never overwrites them later.
- Errors: MusicBrainz unreachable → 502, rate-limited (503) → 503, rejected
  query (400) → 422, each with a readable `detail`.

### Frontend

- `frontend/src/EnrichmentPanel.tsx`, embedded in the score edition dialog
  (`EditScoreDialog`, standard/admin only): query input (prefilled with the
  current title + composer) + Work/Recording selector → candidate list →
  preview (per-field current → proposed + action badge; the composer field is
  labelled « Composer » for a Work and « Artist » for a Recording) → field
  checkboxes → explicit overwrite-confirmation checkbox when needed → apply.
  Applied values flow back into the dialog form and the score list refreshes.
  The candidate rows use a dedicated dark list style (overriding the global
  yellow primary-button background) with a light-gray entity-type pill for
  readable contrast.
- UI strings in all 12 languages (`scores.enrichment.*`); the i18n key-check
  script declares the `scores.enrichment` dynamic domain (work/recording).

### Tests

`backend/tests/test_enrichment.py` (29 tests, HTTP mocked at the
`musicbrainz._http_get_json` seam — no real network): Work/Recording search
and lookup mapping, composer-relationship vs artist-credit extraction,
field-preservation rules (fill / overwrite-needs-confirmation / same / none),
genre/instruments/files untouched, no external link in metadata, permissions
(guest 403, standard OK, restricted library without grant 403, unknown score
404), the request throttle, contactable User-Agent + `fmt=json`,
503/502/422 error mapping end to end, the response cache (hit, TTL expiry,
disabled, and the search → preview ×2 → apply flow costing exactly 2 HTTP
requests), and the 503 retry (transient 503 then success with backoff
asserted, exhaustion after `MUSICBRAINZ_MAX_ATTEMPTS`, failures never
cached).

## Verification commands

All from the repository root unless noted.

### Step 0 — quality gate

```bash
uv run ruff check && uv run ruff format --check && uv run pytest
# expect: All checks passed! / 73 files already formatted / 331 passed, 1 deselected
cd frontend && pnpm build
# expect: i18n key check OK, tsc clean, vite build succeeds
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
   200: `entity_type: "work"`, proposed title + composer (e.g. “Ludwig van
   Beethoven”), `fields.title.action: "overwrite"` (title is never empty) and
   `fields.composer.action: "fill"`.
5. `POST /scores/{id}/enrichment/apply` with
   `{"mbid": "...", "entity_type": "work", "apply_composer": true}` → expect
   200, `composer` filled, `title`/`genre`/`instruments` untouched.
6. Same call with `"apply_title": true` and no `confirm_overwrite` → expect
   409 naming `title`; retry with `"confirm_overwrite": true` → 200, title
   updated.
7. Repeat steps 3-5 with `entity_type=recording` and e.g. `query=take five` →
   the preview shows the recording title and its artist credit.
8. Error paths: stop the network (or set `MUSICBRAINZ_BASE_URL` to an
   unreachable host and restart) → search returns 502 with a readable detail.

### Step 2 — UI scenario

```bash
cd frontend && pnpm dev   # http://localhost:5173 (proxies the API on :8000)
```

1. Log in as a standard/admin user, open a library, open a score's ⋮ menu →
   « Edit metadata ».
2. In the « Metadata enrichment (MusicBrainz) » panel, keep the prefilled
   query, pick « Work (classical) », click Search → candidates appear with a
   Work chip.
3. Click a candidate → the preview shows Title and Composer rows with current
   → proposed values and action badges; the composer row is labelled
   « Composer ». Switch the selector to « Recording (modern) » and search
   again → the row is labelled « Artist ».
4. Tick the fields to apply; if a badge says « overwrites the existing value »,
   the confirmation checkbox appears and Apply stays disabled until it is
   ticked.
5. Apply → the form fields update with the MusicBrainz values and a success
   message shows; close the dialog (Save) and confirm the score card/list
   shows the new title/composer. Genre and instruments are unchanged.
6. As a guest user, the ⋮ menu shows no « Edit metadata » entry and the
   enrichment endpoints return 403.

## Validation criteria mapping

- [x] Classical Work search → preview → apply fills empty `title`/`composer`
      fields; existing values remain untouched without explicit confirmation —
      step 1.3-1.6 + `test_preview_work_shows_entity_type_and_field_actions`,
      `test_apply_fills_empty_composer_and_preserves_everything_else`,
      `test_apply_overwrite_requires_explicit_confirmation`.
- [x] Modern Recording search → preview → apply fills empty `title`/`composer`
      with the recording title and artist credit — step 1.7 +
      `test_search_recording_includes_artist_credit`,
      `test_apply_recording_fills_artist_credit`.
- [x] `genre` and `instruments` remain manually editable and are not changed by
      the enrichment flow — `test_apply_fills_empty_composer_and_preserves_everything_else`.
- [x] The flow adds no external link, score file or `year` value — same test
      (metadata keys stay `{"user_fields"}`, source files untouched).
- [x] Pytest with mocked HTTP responses covers Work/Recording mapping,
      field-preservation rules, permissions, rate limiting and 503 handling —
      `backend/tests/test_enrichment.py` (23 tests); the manual UI scenario is
      step 2.
- [x] The complete global quality gate remains green and blocking — step 0.

## Notes and limits

- `scores.title` is NOT NULL in the schema, so the title action is practically
  always `overwrite` (confirmation required) or `same` — the « fill » path
  applies to `composer` (nullable). This follows the milestone rule « never
  overwrites a non-empty field without explicit confirmation » literally.
- The throttle is process-wide (per API process): several users enriching
  simultaneously share the 1 req/s budget, as MusicBrainz rates per IP. The
  response cache (default TTL 1 h) absorbs repeat consultations; it is
  per-process and in-memory, so an API restart clears it.
- Audit of outbound calls: MusicBrainz is only contacted by the enrichment
  endpoints (search / preview / apply) — no worker, no CLI, no polling. The
  other outbound HTTP calls are OIDC (to the configured IdP) and the custom
  thumbnail URL fetch (user-provided URLs); neither touches MusicBrainz.
- Translations of the new UI strings are AI-generated, like the rest of the
  dictionaries, and need review.
