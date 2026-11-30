import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError

from patients import importer
from patients.fhir.client import FhirClientError
from patients.importer import ImportStats, import_patients
from patients.models import Observation, Patient
from patients.tests.conftest import FakeFhirClient

pytestmark = pytest.mark.django_db


def test_import_saves_patients_and_observations(fake_client):
    stats = import_patients(fake_client, limit=10)

    assert (stats.patients, stats.observations, stats.skipped) == (2, 2, 1)
    assert (stats.orphaned, stats.failed) == (1, 0)  # obs-orphan's patient is not on the page
    p = Patient.objects.get(fhir_id="synthetic-1")
    assert (p.family_name, p.given_name) == ("Underwood", "Desmond J")
    assert set(p.observations.values_list("fhir_id", flat=True)) == {"obs-platelets", "obs-bp"}
    assert Patient.objects.get(fhir_id="synthetic-2").observations.count() == 0
    # Broken observation is skipped, not saved.
    assert not Observation.objects.filter(fhir_id="obs-broken-subject").exists()
    assert fake_client.calls == [("Patient", {"_count": 10, "_revinclude": "Observation:patient"})]


def test_reimport_is_idempotent_and_updates(fake_client, patients_page):
    import_patients(fake_client, limit=10)

    patients_page["entry"][0]["resource"]["name"] = [{"family": "Renamed"}]
    import_patients(FakeFhirClient([patients_page]), limit=10)

    assert Patient.objects.count() == 2
    assert Observation.objects.count() == 2
    assert Patient.objects.get(fhir_id="synthetic-1").family_name == "Renamed"


def test_limit_stops_paging(patients_page):
    client = FakeFhirClient([patients_page, patients_page])
    stats = import_patients(client, limit=1)

    assert stats.patients == 1
    assert Patient.objects.count() == 1
    assert stats.orphaned == 1  # the observation of the patient beyond the limit is counted


def test_bad_patient_is_skipped_others_saved(patients_page):
    patients_page["entry"][1]["resource"].pop("id")
    stats = import_patients(FakeFhirClient([patients_page]), limit=10)

    assert stats.patients == 1
    assert stats.skipped == 2  # broken patient + broken observation
    assert Patient.objects.filter(fhir_id="synthetic-1").exists()


def test_command_reports_failure(monkeypatch):
    def boom(client, limit):
        raise FhirClientError("HTTP 503")

    monkeypatch.setattr("patients.management.commands.import_fhir.import_patients", boom)
    with pytest.raises(CommandError, match="FHIR import failed"):
        call_command("import_fhir", "--limit", "1")


def test_db_error_on_one_patient_does_not_stop_import(fake_client, monkeypatch):
    real_save = importer._save_patient

    def flaky_save(record, observations):
        if record.fhir_id == "synthetic-1":
            raise DatabaseError("simulated")
        return real_save(record, observations)

    monkeypatch.setattr(importer, "_save_patient", flaky_save)
    stats = import_patients(fake_client, limit=10)

    assert (stats.patients, stats.failed) == (1, 1)
    assert stats.orphaned == 3  # synthetic-1's 2 observations + obs-orphan
    assert list(Patient.objects.values_list("fhir_id", flat=True)) == ["synthetic-2"]


def test_command_fails_on_partial_import(monkeypatch):
    monkeypatch.setattr(
        "patients.management.commands.import_fhir.import_patients",
        lambda client, limit: ImportStats(patients=1, failed=1),
    )
    with pytest.raises(CommandError, match="1 patients failed to save"):
        call_command("import_fhir", "--limit", "1")
