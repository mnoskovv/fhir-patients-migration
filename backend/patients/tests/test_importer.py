import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from patients.fhir.client import FhirClientError
from patients.importer import import_patients
from patients.models import Observation, Patient
from patients.tests.conftest import FakeFhirClient

pytestmark = pytest.mark.django_db


def test_import_saves_patients_and_observations(fake_client):
    stats = import_patients(fake_client, limit=10)

    assert (stats.patients, stats.observations, stats.skipped) == (2, 2, 1)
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
