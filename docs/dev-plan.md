# Dev plan (internal, can be removed before submit)

## Repo layout
```
backend/
  pyproject.toml            # uv, deps: django, djangorestframework, httpx, tenacity; dev: pytest, pytest-django, respx, ruff
  manage.py
  config/settings.py, urls.py
  patients/
    models.py               # Patient, Observation
    fhir/client.py          # FhirClient: httpx + tenacity, paging via Bundle "next"
    fhir/mappers.py         # pure functions: FHIR dict -> dataclass (no Django)
    importer.py             # import_patients(client, limit) -> ImportStats; upsert in transaction per patient
    management/commands/import_fhir.py
    serializers.py, views.py, urls.py
    tests/fixtures/*.json   # synthetic bundles captured from sandbox
    tests/test_mappers.py, test_client.py, test_importer.py, test_api.py
  Dockerfile
frontend/
  package.json (vue 3, vite), vite.config.js (proxy /api -> backend)
  src/App.vue, components/PatientList.vue, components/PatientObservations.vue
  Dockerfile
docker-compose.yml          # backend (migrate + runserver), frontend (vite dev)
Plan.md, README.md
```

## Data model
- `Patient`: `fhir_id` unique, `family_name`, `given_name`, `gender`, `birth_date` null, `source_updated_at` null, `imported_at` auto.
- `Observation`: `fhir_id` unique, `patient` FK (CASCADE, related_name=observations), `status`, `code`, `code_system`, `display`, `value_numeric` Decimal null, `value_text`, `unit`, `effective_at` null, `imported_at`.
- Index: `(patient, effective_at)`. Ordering of observations: `-effective_at`.

## Mapping rules (mappers.py)
- Name: `use=official` first, else first; `given` joined by space; missing -> "".
- Gender: as is (`male|female|other|unknown`), missing -> "unknown".
- Observation code: first `coding`; display falls back to `code.text`.
- `value[x]`: `valueQuantity` -> numeric + unit; `valueString` -> text; `valueCodeableConcept` -> text/display; `valueBoolean`/`valueInteger` -> handled; `component[]` -> text "120/80 mmHg"; nothing -> empty (dataAbsentReason shown as text if present).
- `effective[x]`: `effectiveDateTime`, else `effectivePeriod.start`, else null.
- Patient ref: `subject.reference` "Patient/<id>"; Observation whose patient is not in this batch -> skipped + counted.
- Invalid resource -> `MappingError`, logged by `fhir_id`, skipped. Never log names/values.

## Fetch strategy
- `GET Patient?_count=<page>&_revinclude=Observation:patient` (checked on sandbox: 5 patients + 145 observations in one bundle).
- Follow `link[next]` until `limit` patients collected.
- Retry (tenacity): exponential backoff + jitter, 5 attempts, on timeout/connect errors, 429, 5xx; honour `Retry-After`. 4xx -> `FhirClientError`, no retry. Explicit timeout 10s.

## Import
- `manage.py import_fhir --limit 20`.
- Per patient: `transaction.atomic` + `update_or_create` by `fhir_id` for patient and its observations -> rerun is idempotent.
- Output `ImportStats` (patients, observations, skipped, errors) printed + logged.
- Exit code != 0 if fetch fails after retries.

## API (DRF)
- `GET /api/patients/` -> list (id, fhir_id, name, gender, birth_date, observation_count).
- `GET /api/patients/<id>/` -> patient + observations; 404 if not found.
- Read-only viewsets, no pagination (out of scope), CORS not needed (Vite proxy).

## Frontend
- `PatientList` fetches list, emits selected id; `PatientObservations` fetches detail. Loading / error / empty states.

## Tests
- mappers (parametrized): official vs first name, no name, no birthDate, valueQuantity / valueString / CodeableConcept / component / no value, effectivePeriod.
- client (respx): 503 -> 503 -> 200 succeeds; 404 raises without retry; 429 with Retry-After retried.
- importer: fixture bundle -> correct counts; second run -> no duplicates, updated field overwritten; bad resource skipped.
- api: list 200, detail with observations, unknown id 404.

## ADR notes
1. **Django + DRF** over FastAPI: client stack, admin for free, ORM upsert. Trade-off: heavier for 2 endpoints.
2. **`_revinclude`** over N+1 per-patient Observation queries: 1 request per page vs 1+N. Risk: server may cap included resources per page; for real migration (Plan.md) fetch Observations separately by `_lastUpdated`.
3. **Mappers as pure functions** without Django: easy to test, the "FHIR understanding" lives in one file.
4. **Upsert by `fhir_id`** = idempotency; no separate staging tables (enough for test task, Plan.md has staging/`migration_run_id`).
5. **Flat `value_numeric`/`value_text`** instead of JSON blob: queryable, simple UI. Components flattened to text (lossy, documented).
6. **Sync management command**, not Celery: no broker needed; Celery/Temporal described in Plan.md.
7. **SQLite** in a docker volume: zero setup.
8. **Fixtures, not live sandbox in tests**: sandbox resets, tests must be deterministic.

## Self-review (CTO lens) -> changes applied
- Simplification: dropped separate `services/` package, DRF viewsets vs generic views -> 2 `RetrieveAPIView/ListAPIView`; no frontend router/state lib; no Postgres in compose.
- Reusability: one `FhirClient.iter_bundles()` used by importer; mappers reused in tests.
- Reliability: per-patient transaction so one bad record doesn't roll back all; timeout explicit; retry only idempotent GETs; `limit` guards against endless paging; duplicate entries in bundle handled by upsert.
- Security/PHI: logs only ids + counts; `.gitignore` for `db.sqlite3`; DEBUG via env; fixtures are synthetic (sandbox tag `synthetic-identity`); no auth = documented as out of scope.
- Rollout: `docker compose up` runs `migrate`; import is explicit command (`docker compose exec backend python manage.py import_fhir`), README also shows no-Docker path.
- Observability: structured `logging` with stats line, per-retry warning (`before_sleep` log), non-zero exit code.
- Open risk: sandbox down during review -> README says `--limit` and that tests do not need network.
