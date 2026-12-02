# Fixtures

Recorded inputs shared by tests, evals and demo mode. `postings/getonbrd/` holds 15 tech postings from the public
Get on Board API, captured in November 2026 for spike 1.5, as plain text. Contact data is removed with
`scripts/scrub_fixtures.py` and `tests/unit/test_fixtures_pii.py` fails if any email outside example.com or phone remains.

`sources/getonbrd/<category>/` holds every page of Get on Board's tech categories as the API returned them,
scrubbed (`make record-fixtures`): `programming` (289 jobs, November 2026) and the other eight (432 jobs, 2026-12-02).
The replay serves the categories a profile's roles ask for.

`sources/google_jobs/` holds real SerpApi Google Jobs answers recorded on 2026-11-30 (`make record-google-jobs` and a few
probes), with request metadata, the API key and pagination cursors removed: `search-1`, `-2`, `-5` (Argentina, `hl=es`),
`search-1-page-2` (page 2 of `search-1`), `search-3`, `-4`, `-6` (empty answers with `hl=en` in Argentina), `search-7`
(United States, `hl=en`) and `search-8` (`search-1`'s query with the "Última semana" date filter).
