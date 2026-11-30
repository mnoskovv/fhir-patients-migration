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
uv run pytest            # 46 tests, no network needed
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

- **Django + DRF.** The client uses this stack, and the ORM upsert and generic views keep the code short. It is heavier than FastAPI for 2 endpoints, but it is the right base for the real product.
- **Mappers are pure functions** with no Django and no I/O. All knowledge about FHIR's nested shape is in one file and is unit-tested with many edge cases.
- **Simplified model.**
  - One `Patient` and one `Observation` table.
  - `value[x]` is flattened into `value_numeric` (Decimal, so it can be queried) or `value_text`.
  - `component[]` (e.g. blood pressure) becomes text such as `Systolic: 120 mmHg; Diastolic: 80 mmHg`. This is a known loss of structure; Plan.md describes the real fix.
  - Partial birth dates (`1974`) become null.
  - Addresses, telecom, extensions and identifiers are dropped on purpose: less PHI to protect.
- **Error handling for the external API.**
  - Timeouts, connection errors, 429 and 5xx are retried with exponential backoff + jitter, up to 5 attempts. `Retry-After` is honoured.
  - A 4xx fails at once, because retrying will not help.
  - All calls are GET, so retrying is safe.
  - The command exits non-zero with a clear message when the server is down.
  - A paging link that points to another host is refused.
- **Bad data does not stop the import.** A resource that cannot be mapped (no id, observation without a Patient subject...) is skipped and logged by id only. The final line shows the counts: `Imported X patients, Y observations, skipped Z`.
- **Idempotent.** Upsert by the unique `fhir_id`, so running the import again updates rows and never duplicates them.
- **`_revinclude`** gives 1 request per page instead of 1 + N. The risk is that servers may cap included resources per page. It is fine for a demo; for 50k patients Plan.md fetches observations separately.
- **Synchronous management command**, not Celery: no broker for a demo. Plan.md covers the queue/workflow version.
- **Responsible data handling.** Logs contain resource type, id and counts only. `__str__` of the models has no names. Only synthetic data is used, and the SQLite file is git-ignored.

## How it was tested

**Automated** (`uv run pytest`, 46 passed; ruff clean):
- mappers: name variants, partial or invalid birth dates, every `value[x]` type including components and `dataAbsentReason`, `effective[x]` variants, invalid resources;
- client (mocked HTTP with respx): 5xx then success, timeout then success, 429 with `Retry-After`, 4xx not retried, giving up after max attempts, paging via `next`, refusing a foreign host in `next`;
- importer: saves patients and observations, skips a broken observation, re-import is idempotent and updates fields, `--limit` stops paging, a bad patient does not block the others, the command reports a failure;
- API: list with counts, detail with observations newest first, 404, read-only (405).

**Manual** (Docker, live sandbox):
- `import_fhir --limit 15` imported 15 patients and 435 observations. Running the same import again gave the same counts with no duplicates (checked locally with `--limit 7`: 7 / 203 both times).
- `curl` checks: `/api/patients/` returned 200 with 15 patients, `/api/patients/1/` returned 200, `/api/patients/99999/` returned 404, and `/api/patients/` through the Vite proxy returned 200.
- In the browser: the list shows the patients; clicking a patient shows the observation table; clicking another patient switches the table.
- With the backend stopped, the UI shows `Request failed (502)` instead of a blank page.
- With the FHIR server unreachable, there were 4 retry warnings with growing delays, then `CommandError: FHIR import failed: giving up after retries: ConnectError`, exit code 1.

## What I would do next with more time

- Fetch observations separately per patient batch, with their own paging, instead of `_revinclude`.
- Store raw resources in a staging table and add `migration_run_id`, as described in Plan.md.
- Add a child table for `component[]`; keep `category` and `interpretation` (high/low flags matter to doctors).
- Add pagination and filters to the API (by code, by date), and an OpenAPI schema.
- Add frontend tests (Vitest) and a CI workflow running pytest, ruff and the build.
- Add Postgres in compose, and a background task with a status endpoint instead of a CLI-only import.

## Where AI was used

I built this with **Claude Code** (Anthropic) in my usual workflow: scope → plan → self-review of the plan → code → tests → manual checks.

- **AI helped with:** reading the FHIR structure from sandbox responses, drafting the plan and Plan.md, writing code and tests, and the Docker setup.
- **I decided:** the stack, the data model, what to keep and drop from FHIR, the retry policy, the scope cuts and the trade-offs above.
- **I reviewed:** every line, and I ran the checks listed in "How it was tested".
