import pytest
from rest_framework.test import APIClient

from patients.importer import import_patients
from patients.models import Patient

pytestmark = pytest.mark.django_db


@pytest.fixture
def api(fake_client):
    import_patients(fake_client, limit=10)
    return APIClient()


def test_list_patients(api):
    response = api.get("/api/patients/")

    assert response.status_code == 200
    by_fhir_id = {p["fhir_id"]: p for p in response.json()}
    assert by_fhir_id["synthetic-1"]["observation_count"] == 2
    assert by_fhir_id["synthetic-2"]["observation_count"] == 0


def test_patient_detail_includes_observations_newest_first(api):
    patient = Patient.objects.get(fhir_id="synthetic-1")
    response = api.get(f"/api/patients/{patient.pk}/")

    assert response.status_code == 200
    body = response.json()
    assert [o["fhir_id"] for o in body["observations"]] == ["obs-platelets", "obs-bp"]
    assert body["observations"][0]["value_numeric"] == "324.000000"
    assert body["observations"][1]["value_text"] == "Systolic: 120 mmHg; Diastolic: 80 mmHg"


def test_unknown_patient_is_404(api):
    assert api.get("/api/patients/999999/").status_code == 404


def test_read_only(api):
    assert api.post("/api/patients/", {}).status_code == 405
