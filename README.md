# FHIR patients: import, API and viewer

This repo imports `Patient` and their `Observation` resources from the public HAPI FHIR R4 sandbox. It stores them in a simplified internal model (Django + SQLite), serves them over a small REST API and shows them in a Vue 3 + TypeScript page.

The migration plan for ~50k patients is in **[Plan.md](Plan.md)**.

> **Data:** only synthetic data from `https://hapi.fhir.org/baseR4`. The sandbox tags these resources as `synthetic-identity`. Test fixtures are hand-made synthetic JSON. No real PHI is used anywhere.

## Run with Docker (recommended)

```bash
docker compose up --build
# in another terminal: load 20 patients with their observations
docker compose exec backend python manage.py import_fhir --limit 20
```

- UI: http://localhost:5173
- API: http://localhost:8000/api/patients/

If ports 8000 or 5173 are busy, run `BACKEND_PORT=8010 FRONTEND_PORT=5180 docker compose up --build`.

## Run without Docker

Requires Python 3.12+ with [uv](https://docs.astral.sh/uv/), and Node 22+.

```bash
cd backend
uv sync
uv run python manage.py migrate
uv run python manage.py import_fhir --limit 20
uv run python manage.py runserver          # http://127.0.0.1:8000

cd frontend                                # second terminal
npm install
npm run dev                                # http://localhost:5173 (proxies /api to :8000)
```

## Tests and lint

```bash
cd backend
uv run pytest            # 50 tests, no network needed
uv run ruff check . && uv run ruff format --check .
```

In Docker: `docker compose exec backend pytest`.

Frontend type check (Vue + TypeScript, `vue-tsc`, also runs as part of `npm run build`):

```bash
cd frontend
npm run typecheck
```

## API

| Method | Path | Response |
|---|---|---|
| GET | `/api/patients/` | 200, list of patients with `observation_count` |
| GET | `/api/patients/<id>/` | 200, patient with `observations` (newest first); 404 if unknown |

The API is read-only: other methods return 405. There is no auth and no pagination; both are out of scope for this task.

## Architecture

```
backend/patients/
  fhir/client.py     HTTP client: GET + retry/backoff, Bundle paging via link[next]
  fhir/mappers.py    pure functions: FHIR dict -> PatientRecord / ObservationRecord
  importer.py        fetch -> map -> upsert, one transaction per patient
  management/commands/import_fhir.py   CLI entry point
  models.py, serializers.py, views.py, urls.py   storage + REST API
frontend/src/
  types.ts           API response types (mirror the DRF serializers)
  api.ts             typed fetch wrapper
  App.vue, components/PatientList.vue, components/PatientObservations.vue
```

**Import flow**
1. `GET Patient?_count=N&_revinclude=Observation:patient` returns one Bundle per page, with the patients and their observations together.
2. Each resource goes through a mapper.
3. Each patient and its observations are upserted by `fhir_id` in one transaction.
4. The next page is fetched via the `next` link, until `--limit` patients are imported.

## Decisions and trade-offs

The full list, with the reason and the cost of each decision, is in **[docs/decisions.md](docs/decisions.md)**. In short:

- **Django + DRF and Vue 3 + TypeScript**: the client's stack.
- **All FHIR knowledge in pure mapper functions**, unit-tested on edge cases.
- **A deliberately flat model**: 2 tables, and `value[x]` flattened to a number or text. Fields we do not need (address, telecom...) are dropped: less PHI to protect.
- **Reliable import**:
  - retries with backoff on timeouts, 429 and 5xx, but not on 4xx;
  - idempotent upsert by `fhir_id`;
  - one transaction per patient.
- **Bad data is counted, never silently lost**:
  - unmappable resources are `skipped`;
  - observations of unsaved patients are `orphaned`;
  - a database error on a patient counts as `failed`, and the command exits 1.
- **Simple on purpose**: a synchronous management command, SQLite, and no router. The production design is in Plan.md.
- **Responsible data handling**:
  - logs contain only resource type, id and counts;
  - models' `__str__` has no names;
  - only synthetic data is used, and the database file is git-ignored.

## How it was tested

**Automated** (`uv run pytest`, 50 passed; ruff clean; `npm run typecheck` clean):
- mappers: name variants, partial or invalid birth dates, every `value[x]` type including components and `dataAbsentReason`, `effective[x]` variants, invalid resources;
- client (mocked HTTP with respx): 5xx then success, timeout then success, 429 with `Retry-After`, 4xx not retried, giving up after max attempts, paging via `next`, refusing a foreign host in `next`;
- importer: saves patients and observations, skips a broken observation, re-import is idempotent and updates fields, `--limit` stops paging, a bad patient does not block the others, observations of unsaved patients are counted as orphaned, a database error on one patient does not stop the import, the command exits non-zero on failure or partial import;
- API: list with counts, detail with observations newest first, 404, read-only (405).

**Manual** (Docker, live sandbox):
- `import_fhir --limit 15` imported 15 patients and 435 observations. Running the same import again gave the same counts with no duplicates (checked locally with `--limit 7`: 7 / 203 both times).
- `curl` checks: `/api/patients/` returned 200 with 15 patients, `/api/patients/1/` returned 200, `/api/patients/99999/` returned 404, and `/api/patients/` through the Vite proxy returned 200.
- In the browser: the list shows the patients; clicking a patient shows the observation table; clicking another patient switches the table.
- With the backend stopped, the UI shows `Request failed (502)` instead of a blank page.
- With the FHIR server unreachable, there were 4 retry warnings with growing delays, then `CommandError: FHIR import failed: giving up after retries: ConnectError`, exit code 1.

## Known limitations

Conscious cuts for the ~3 hour timebox. Each one has a next step in [docs/decisions.md](docs/decisions.md) or Plan.md.

- Row-by-row upsert rewrites unchanged rows. This is fine for a demo, but slow at 50k scale.
- No stable order and no resume cursor: each run starts from the first page.
- Deletions in the source are not synced.
- `component[]` is stored as text, and only the first `coding` is kept.
- No auth, no pagination, and dev defaults (`DEBUG=1`, `runserver`). All of these are out of scope by the task and not for production.

## What I would do next with more time

- Fetch observations separately per patient batch, with their own paging, instead of `_revinclude`.
- Store raw resources in a staging table and add `migration_run_id`, as described in Plan.md.
- Add a child table for `component[]`; keep `category` and `interpretation` (high/low flags matter to doctors).
- Add pagination and filters to the API (by code, by date), and an OpenAPI schema.
- Add frontend tests (Vitest) and a CI workflow running pytest, ruff and the build.
- Add Postgres in compose, and a background task with a status endpoint instead of a CLI-only import.

## Where AI was used

The code was written almost entirely by **Claude Code** (Anthropic), working in my own workflow:

1. scope;
2. plan;
3. self-review of the plan through a "strict reviewer" checklist;
4. implementation in small commits;
5. tests and manual checks;
6. code review.

My part:
- **Decisions:** I set the scope and made the technical decisions and trade-offs (stack, data model, what to keep from FHIR, retry policy, what to cut).
- **Review:** I walked through the code with the AI file by file. That walkthrough found the two import issues listed at the end of docs/decisions.md, and they were fixed.
- **Verification:** I ran the checks in "How it was tested".
