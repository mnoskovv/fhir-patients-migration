# Decisions (ADR-style)

Short records of the key technical decisions: what was chosen, why, and what it costs.
The 50k migration design is in [../Plan.md](../Plan.md); this file covers the demo code.

| # | Decision | Why | Cost / when to revisit |
|---|---|---|---|
| 1 | **Django + DRF** | Client's stack; ORM upsert, generic views and test client keep the code short | Heavier than FastAPI for 2 endpoints |
| 2 | **FHIR mapping in pure functions** (`fhir/mappers.py`, no Django, no I/O) | All knowledge of FHIR's nested shape in one file; unit-tested with parametrized edge cases | None for this size |
| 3 | **Flat internal model:** `Patient` + `Observation`; `value[x]` -> `value_numeric` (Decimal) or `value_text` | Simple to query and render; Decimal keeps lab values exact | `component[]` (e.g. blood pressure) is stored as text; only `coding[0]` is kept; partial birth dates -> null |
| 4 | **Drop fields we do not need** (address, telecom, identifiers, extensions) | Less PHI to store and protect | Must be re-fetched if a feature needs them |
| 5 | **`Patient?_revinclude=Observation:patient`** | 1 request per page instead of 1 + N | Servers may cap included resources per page; for 50k fetch observations separately (Plan.md) |
| 6 | **Idempotent upsert by `fhir_id`** (`update_or_create`, unique index) | Re-running the import never duplicates rows | Row by row: 2+ queries per record and unchanged rows are rewritten; at scale use bulk upsert + skip unchanged `versionId` |
| 7 | **One transaction per patient** | A patient and its observations are saved together or not at all; one failure does not roll back the others | More commits than one big transaction |
| 8 | **Bad data is counted, never silently lost:** unmappable -> `skipped`, observations of unsaved patients -> `orphaned`, DB error -> `failed` (exit code 1) | In a medical migration a silent gap is the worst outcome | Counts only; no dead-letter table yet (Plan.md) |
| 9 | **Retry policy** (tenacity): timeouts, connection errors, 429, 5xx; exponential backoff + jitter, 5 attempts, honour `Retry-After`; 4xx not retried | Only GETs, so retrying is safe; 4xx means our request is wrong | Synchronous waits; no circuit breaker |
| 10 | **Synchronous management command**, no Celery/Temporal | No broker needed for a one-off demo import | No resume cursor, no stable order (`_sort`), no schedule |
| 11 | **SQLite** in a Docker volume | Zero setup | Single writer, no encryption at rest |
| 12 | **Tests use synthetic fixtures, no network** | The public sandbox resets and can be down; tests must be deterministic | Live API changes are caught only by the manual import |
| 13 | **Vue 3 + TypeScript, no router, no store** | Client's stack; 2 components with one shared `selectedId` | Selected patient is not in the URL |

## Self-review of the plan (before coding)

I reviewed the plan as a strict reviewer through these lenses, and changed it:

- **Simplification:** dropped Celery, Postgres, a separate `services/` layer, DRF ViewSets/router, and a frontend router/store.
- **Reliability:** added explicit timeouts, retries only for idempotent GETs, a `--limit` guard against endless paging, and per-patient transactions.
- **Security / PHI:** logs carry only resource type, id and counts; model `__str__` has no names; a paging link to another host is refused; the SQLite file is git-ignored.
- **Observability:** retry warnings, a summary line with counts, and a non-zero exit code on failure.

## Found in code review (after coding)

- Observations whose patient was not imported were dropped **silently**. Fixed: counted as `orphaned` and logged.
- A database error on one patient stopped the whole import. Fixed: that patient is rolled back and counted as `failed`, the import continues, and the command exits non-zero.
