# Plan: migrating ~50,000 patients and their observations from a FHIR R4 API

## 1. Approach

The migration is a resumable batch job in three stages: **extract → stage → load**. On top of that comes a short **delta + cutover** phase.

```
legacy FHIR API ──(paged GETs, rate limited)──► raw_resources (staging, JSON as received)
                                                     │  map + validate (pure functions)
                                                     ▼
                                     patients / observations (internal model)
                                                     │
                                   parity checks ──► report ──► cutover (feature flag)
```

**1. Extract**
- Page through `Patient?_count=200&_lastUpdated=le<T0>&_sort=_id`.
- Fetch observations separately, by patient batch: `Observation?patient=<id1,id2,...>`. In the demo I use `_revinclude`, but at this scale servers cap the number of included resources per page, so it is not safe here.
- Store every resource **raw** in `raw_resources(resource_type, fhir_id, version_id, payload, run_id, fetched_at)`. If a mapping bug shows up later, we re-run the transform from staging and do not hit the legacy API again.

**2. Load**
- Workers read staging and map resources with the same pure mappers as in the demo.
- They upsert by `fhir_id` (natural key, unique index), so every step is **idempotent**: a re-run or a duplicated message never creates duplicates.
- Each patient and its observations are written in one transaction.

**3. Delta + cutover**
- After the backfill, pull everything with `_lastUpdated > T0` until the lag is small.
- Then freeze writes to legacy, do a final delta, and switch reads with a feature flag.

**Orchestration**
- A Celery chain of chunk tasks per page cursor, with a `migration_runs` table that stores the run state and the last cursor.
- On a crash we resume from the cursor and do not start from zero.
- The client already uses Temporal. A Temporal workflow fits this well: it gives durable state, retries and resume for free. I would use it if the team already runs it.

**API limits and reliability**
- A token-bucket rate limit, shared by all workers, set below the legacy quota.
- Bounded concurrency: 4 to 8 workers.
- Retries with exponential backoff and jitter on timeouts, 429 and 5xx, honouring `Retry-After`. A 4xx is not retried; it goes to a dead-letter table.
- Explicit timeouts and a circuit breaker: if the legacy API is down, pause the run instead of burning retries.
- A resource that cannot be mapped goes to `migration_errors(run_id, fhir_id, reason)`. It does not stop the batch.

**Observability**
- Structured logs with `run_id` and `fhir_id`. Never names or values.
- Metrics: fetched, loaded and failed per minute; retry and 429 rate; lag vs. legacy; ETA.
- Alerts when the error rate is above X % or the run has stalled.
- A dashboard per run and a final report.

**Rough sizing.** 50k patients × ~30 observations ≈ 1.5M resources. At 200 per page and ~5 requests/s this is about 30 minutes of fetching, so a backfill finishes in hours. That leaves room for a dry run first.

## 2. Data mapping (FHIR → internal model)

| Internal field | FHIR source | Rule |
|---|---|---|
| `patient.fhir_id` | `Patient.id` | natural key, unique |
| `family_name`, `given_name` | `Patient.name[]` | `use=official` first, else first; `given[]` joined; fallback `name.text` |
| `gender` | `Patient.gender` | `male/female/other/unknown`, anything else → `unknown` |
| `birth_date` | `Patient.birthDate` | full date only; partial (`1974`, `1974-03`) → null + flagged |
| `observation.fhir_id` | `Observation.id` | natural key, unique |
| `patient_id` | `Observation.subject.reference` | must be `Patient/<id>`; otherwise → error table |
| `code_system`, `code`, `display` | `Observation.code.coding[0]` | fallback `code.text` |
| `value_numeric` + `unit` | `valueQuantity`, `valueInteger` | Decimal, never float |
| `value_text` | `valueString`, `valueCodeableConcept`, `valueBoolean`, `component[]`, `dataAbsentReason` | flattened to text |
| `effective_at` | `effectiveDateTime` / `effectivePeriod.start` / `effectiveInstant` | UTC |

What we drop on purpose: `meta`, `extension`, `text` narrative, addresses and telecom (less PHI to protect). The raw payload is still in staging if we need it later.

In a real system I would not flatten `component[]` to text. Blood pressure would go to a child table `observation_components`.

## 3. Validation: how we know it worked

This is the same approach I used for money parity between a legacy system and a new one on my current project.

- **Counts.** For each resource type, compare the source total (`_summary=count`, also per `_lastUpdated` window) with staging and with the target table. Any gap must be explained by rows in `migration_errors`.
- **Field-level parity.** Take a deterministic sample (e.g. `hash(fhir_id) % 100 == 0`) and a full check on critical fields. Re-fetch from the source, map again, and compare with the target. Mismatches go into a diff report.
- **Integrity checks in SQL.** No orphan observations. No duplicate `fhir_id`. Every patient that has observations in the source has them in the target. No `effective_at` in the future.
- **Business checks.** The distribution per LOINC code and per year matches the source within tolerance.
- **Dry run.** First on a copy or a small tenant. Then a shadow-read period: read both systems, log differences, before the feature flag moves traffic.

## 4. Security: PHI in the real version

- **Least data.** Migrate only the fields we need. Use synthetic data in dev, staging and tests (like this repo). Never copy production data down.
- **Encryption.** TLS to the legacy API. Encryption at rest for the database, the staging table and backups. Staging is purged after sign-off and has a short retention period.
- **Access.** A dedicated service account with read-only scope on legacy. Least-privilege database roles. Engineers work through read-only users and do not get raw table access in production.
- **Secrets.** Kept in a secret manager (e.g. GCP Secret Manager). Never in env files or in the repo.
- **Logs and errors.** Only ids and counts. No names, birth dates or values in logs, Sentry or the error table. `__str__` of models is safe on purpose.
- **Audit.** Who ran which migration and when. Access to PHI is logged.
- **Compliance.** HIPAA: BAA with the cloud provider and any vendor. PHI stays in approved regions and services.

## 5. Rollback

- **Legacy stays the source of truth** until cutover. Until then, rolling back means turning the feature flag off. Nothing in legacy has changed.
- **Every row has a `migration_run_id`.** Rolling back a bad run is `DELETE ... WHERE migration_run_id = X`, done in batches. Then we fix and re-run. The run is idempotent, so a partial run can also simply be resumed.
- **Failure mid-run.** Per-patient transactions mean no half-written patient. The cursor in `migration_runs` lets us resume. Failed resources are re-tried from `migration_errors` after a fix.
- **After cutover.** Keep legacy read-only for an agreed window. If needed, a reverse sync for changes written after cutover, prepared before go-live. Take a database snapshot right before cutover.

## 6. Open questions I would ask before starting

- Does the legacy API have a rate limit or quota, and is there a bulk `$export` endpoint? Bulk export (NDJSON) would replace most of the paging.
- Is the legacy system still written to during the migration? This decides how long the delta phase lasts.
- Which observation types and fields do the doctors actually use? This decides what we can drop.
