from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from patients.fhir.mappers import MappingError, map_observation, map_patient


def obs(**fields):
    base = {"resourceType": "Observation", "id": "o1", "subject": {"reference": "Patient/p1"}}
    return base | fields


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        ([{"use": "official", "family": "Doe", "given": ["Jane", "A"]}], ("Doe", "Jane A")),
        ([{"use": "nickname", "given": ["JJ"]}, {"use": "official", "family": "Doe"}], ("Doe", "")),
        ([{"given": ["Only"]}], ("", "Only")),
        ([{"text": "Jane Doe"}], ("Jane Doe", "")),
        ([], ("", "")),
    ],
    ids=["official", "official-wins-over-first", "no-family", "text-only", "no-name"],
)
def test_patient_name(names, expected):
    p = map_patient({"resourceType": "Patient", "id": "p1", "name": names})
    assert (p.family_name, p.given_name) == expected


@pytest.mark.parametrize(
    ("birth_date", "expected"),
    [("1974-03-10", date(1974, 3, 10)), ("1974", None), ("garbage", None), (None, None)],
)
def test_patient_birth_date_partial_or_invalid_is_none(birth_date, expected):
    p = map_patient({"resourceType": "Patient", "id": "p1", "birthDate": birth_date})
    assert p.birth_date == expected


def test_patient_unknown_gender_normalized():
    assert map_patient({"resourceType": "Patient", "id": "p1", "gender": "x"}).gender == "unknown"


@pytest.mark.parametrize(
    "resource",
    [{"resourceType": "Patient"}, {"resourceType": "Observation", "id": "p1"}, "not a dict"],
    ids=["no-id", "wrong-type", "not-dict"],
)
def test_patient_invalid_raises(resource):
    with pytest.raises(MappingError):
        map_patient(resource)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"valueQuantity": {"value": 5.4, "unit": "mmol/L"}}, (Decimal("5.4"), "", "mmol/L")),
        ({"valueQuantity": {"value": 1, "code": "mg"}}, (Decimal("1"), "", "mg")),
        ({"valueString": "positive"}, (None, "positive", "")),
        ({"valueCodeableConcept": {"coding": [{"display": "Negative"}]}}, (None, "Negative", "")),
        ({"valueBoolean": False}, (None, "false", "")),
        ({"valueInteger": 3}, (Decimal("3"), "", "")),
        (
            {
                "component": [
                    {"code": {"text": "Sys"}, "valueQuantity": {"value": 120.0, "unit": "mmHg"}},
                    {"code": {"text": "Dia"}, "valueQuantity": {"value": 80, "unit": "mmHg"}},
                ]
            },
            (None, "Sys: 120 mmHg; Dia: 80 mmHg", ""),
        ),
        ({"dataAbsentReason": {"text": "Patient refused"}}, (None, "Patient refused", "")),
        ({}, (None, "", "")),
    ],
    ids=[
        "quantity",
        "quantity-code-as-unit",
        "string",
        "codeable",
        "boolean",
        "integer",
        "components",
        "absent",
        "no-value",
    ],
)
def test_observation_value_x(fields, expected):
    o = map_observation(obs(**fields))
    assert (o.value_numeric, o.value_text, o.unit) == expected


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"effectiveDateTime": "2026-01-15T09:00:00Z"}, datetime(2026, 1, 15, 9, tzinfo=UTC)),
        ({"effectiveDateTime": "2026-01-15"}, datetime(2026, 1, 15, tzinfo=UTC)),
        (
            {"effectivePeriod": {"start": "2026-01-15T09:00:00Z"}},
            datetime(2026, 1, 15, 9, tzinfo=UTC),
        ),
        ({}, None),
    ],
    ids=["datetime", "date-only", "period", "missing"],
)
def test_observation_effective_x(fields, expected):
    assert map_observation(obs(**fields)).effective_at == expected


def test_observation_code_falls_back_to_text():
    o = map_observation(obs(code={"text": "Glucose"}))
    assert (o.code_system, o.code, o.display) == ("", "", "Glucose")


@pytest.mark.parametrize("subject", [{"reference": "Group/1"}, {"reference": "Patient/"}, None])
def test_observation_without_patient_subject_raises(subject):
    with pytest.raises(MappingError):
        map_observation(obs(subject=subject))
