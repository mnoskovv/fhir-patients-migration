"""Fetch Patients (+ their Observations) from FHIR and upsert them locally.

Idempotent: records are keyed by fhir_id, so running the import twice
updates rows instead of duplicating them.
"""

import logging
from collections import defaultdict
from dataclasses import asdict, dataclass

from django.db import DatabaseError, transaction

from patients.fhir.client import FhirClient
from patients.fhir.mappers import MappingError, ObservationRecord, map_observation, map_patient
from patients.models import Observation, Patient

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 50


@dataclass
class ImportStats:
    patients: int = 0
    observations: int = 0
    skipped: int = 0  # resources we could not map (logged by id)
    orphaned: int = 0  # observations not saved because their patient was not saved
    failed: int = 0  # patients the database refused to save (logged by id)


def import_patients(client: FhirClient, limit: int) -> ImportStats:
    stats = ImportStats()
    params = {
        "_count": min(limit, MAX_PAGE_SIZE),
        # One request per page returns the patients AND their observations
        # (instead of 1 + N requests).
        "_revinclude": "Observation:patient",
    }
    for bundle in client.iter_bundles("Patient", params):
        remaining = limit - stats.patients
        _import_bundle(bundle, remaining, stats)
        if stats.patients >= limit:
            break
    logger.info("FHIR import finished: %s", asdict(stats))
    return stats


def _import_bundle(bundle: dict, remaining: int, stats: ImportStats) -> None:
    patients, observations_by_patient = _split_bundle(bundle, stats)
    saved: set[str] = set()
    for resource in patients[:remaining]:
        try:
            record = map_patient(resource)
        except MappingError as exc:
            _skip(resource, exc, stats)
            continue
        observations = observations_by_patient.get(record.fhir_id, [])
        try:
            _save_patient(record, observations)
        except DatabaseError as exc:
            # The patient's transaction is rolled back; keep importing the others.
            # Only the exception type is logged: DB messages can contain row values.
            stats.failed += 1
            logger.error("Failed to save Patient/%s: %s", record.fhir_id, type(exc).__name__)
            continue
        saved.add(record.fhir_id)
        stats.patients += 1
        stats.observations += len(observations)

    # Never lose data silently: count observations whose patient was not saved
    # (cut by --limit, unmappable, failed to save, or not on this page).
    orphaned = sum(len(obs) for pid, obs in observations_by_patient.items() if pid not in saved)
    if orphaned:
        stats.orphaned += orphaned
        logger.warning("%s observations not saved: their patient was not imported", orphaned)


def _split_bundle(
    bundle: dict, stats: ImportStats
) -> tuple[list[dict], dict[str, list[ObservationRecord]]]:
    patients: list[dict] = []
    observations: dict[str, list[ObservationRecord]] = defaultdict(list)
    for entry in bundle.get("entry") or []:
        resource = entry.get("resource") or {}
        kind = resource.get("resourceType")
        if kind == "Patient":
            patients.append(resource)
        elif kind == "Observation":
            try:
                record = map_observation(resource)
            except MappingError as exc:
                _skip(resource, exc, stats)
                continue
            observations[record.patient_fhir_id].append(record)
        # Anything else (e.g. OperationOutcome) is ignored on purpose.
    return patients, observations


@transaction.atomic
def _save_patient(record, observations: list[ObservationRecord]) -> None:
    """One transaction per patient: a failure never leaves a half-saved patient,
    and one bad patient does not roll back the ones already imported."""
    patient, _ = Patient.objects.update_or_create(
        fhir_id=record.fhir_id,
        defaults={
            "family_name": record.family_name,
            "given_name": record.given_name,
            "gender": record.gender,
            "birth_date": record.birth_date,
            "source_updated_at": record.source_updated_at,
        },
    )
    for obs in observations:
        Observation.objects.update_or_create(
            fhir_id=obs.fhir_id,
            defaults={
                "patient": patient,
                "status": obs.status,
                "code_system": obs.code_system,
                "code": obs.code,
                "display": obs.display,
                "value_numeric": obs.value_numeric,
                "value_text": obs.value_text,
                "unit": obs.unit,
                "effective_at": obs.effective_at,
            },
        )


def _skip(resource: dict, exc: Exception, stats: ImportStats) -> None:
    stats.skipped += 1
    # Only type + id: never log resource content (it is PHI in a real system).
    logger.warning("Skipped %s/%s: %s", resource.get("resourceType"), resource.get("id", "?"), exc)
