"""FHIR R4 resource (dict) -> our flat records.

Pure functions, no Django and no I/O: all knowledge about FHIR's nested shape
lives here and is unit-tested in isolation.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation


class MappingError(ValueError):
    """Resource is unusable (missing id, wrong type, broken reference...)."""


@dataclass(frozen=True)
class PatientRecord:
    fhir_id: str
    family_name: str
    given_name: str
    gender: str
    birth_date: date | None
    source_updated_at: datetime | None


@dataclass(frozen=True)
class ObservationRecord:
    fhir_id: str
    patient_fhir_id: str
    status: str
    code_system: str
    code: str
    display: str
    value_numeric: Decimal | None
    value_text: str
    unit: str
    effective_at: datetime | None


GENDERS = {"male", "female", "other", "unknown"}


def map_patient(resource: dict) -> PatientRecord:
    _require_type(resource, "Patient")
    family, given = _pick_name(resource.get("name") or [])
    gender = resource.get("gender")
    return PatientRecord(
        fhir_id=_require_id(resource),
        family_name=family,
        given_name=given,
        gender=gender if gender in GENDERS else "unknown",
        birth_date=_parse_date(resource.get("birthDate")),
        source_updated_at=_parse_datetime((resource.get("meta") or {}).get("lastUpdated")),
    )


def map_observation(resource: dict) -> ObservationRecord:
    _require_type(resource, "Observation")
    code_system, code, display = _pick_coding(resource.get("code") or {})
    value_numeric, value_text, unit = _pick_value(resource)
    return ObservationRecord(
        fhir_id=_require_id(resource),
        patient_fhir_id=_patient_id_from_reference(resource),
        status=resource.get("status", ""),
        code_system=code_system,
        code=code,
        display=display,
        value_numeric=value_numeric,
        value_text=value_text,
        unit=unit,
        effective_at=_pick_effective(resource),
    )


# --- helpers ---------------------------------------------------------------


def _require_type(resource: dict, expected: str) -> None:
    if not isinstance(resource, dict) or resource.get("resourceType") != expected:
        raise MappingError(f"expected {expected}")


def _require_id(resource: dict) -> str:
    fhir_id = resource.get("id")
    if not fhir_id:
        raise MappingError("resource has no id")
    return fhir_id


def _pick_name(names: list[dict]) -> tuple[str, str]:
    """FHIR allows many names (official, nickname, maiden...). Prefer 'official'."""
    if not names:
        return "", ""
    name = next((n for n in names if n.get("use") == "official"), names[0])
    given = " ".join(name.get("given") or [])
    family = name.get("family") or ""
    if not family and not given:
        # Some systems only send the free-text form.
        return name.get("text", ""), ""
    return family, given


def _pick_coding(codeable: dict) -> tuple[str, str, str]:
    """CodeableConcept -> (system, code, display). First coding wins; fall back to text."""
    codings = codeable.get("coding") or []
    first = codings[0] if codings else {}
    display = first.get("display") or codeable.get("text", "")
    return first.get("system", ""), first.get("code", ""), display


def _pick_value(resource: dict) -> tuple[Decimal | None, str, str]:
    """value[x] is a choice type: exactly one of many keys may be present."""
    if "valueQuantity" in resource:
        q = resource["valueQuantity"]
        return _to_decimal(q.get("value")), "", q.get("unit") or q.get("code", "")
    if "valueString" in resource:
        return None, resource["valueString"], ""
    if "valueCodeableConcept" in resource:
        return None, _pick_coding(resource["valueCodeableConcept"])[2], ""
    if "valueBoolean" in resource:
        return None, "true" if resource["valueBoolean"] else "false", ""
    if "valueInteger" in resource:
        return _to_decimal(resource["valueInteger"]), "", ""
    if resource.get("component"):
        # e.g. blood pressure: systolic + diastolic. Lossy on purpose: shown as text.
        return None, _components_as_text(resource["component"]), ""
    if "dataAbsentReason" in resource:
        return None, _pick_coding(resource["dataAbsentReason"])[2], ""
    return None, "", ""


def _components_as_text(components: list[dict]) -> str:
    parts = []
    for c in components:
        q = c.get("valueQuantity")
        if not q or q.get("value") is None:
            continue
        label = _pick_coding(c.get("code") or {})[2]
        parts.append(f"{label}: {_format_number(q['value'])} {q.get('unit', '')}".strip())
    return "; ".join(parts)


def _pick_effective(resource: dict) -> datetime | None:
    if "effectiveDateTime" in resource:
        return _parse_datetime(resource["effectiveDateTime"])
    if "effectivePeriod" in resource:
        return _parse_datetime(resource["effectivePeriod"].get("start"))
    return _parse_datetime(resource.get("effectiveInstant"))


def _patient_id_from_reference(resource: dict) -> str:
    ref = (resource.get("subject") or {}).get("reference", "")
    kind, _, ref_id = ref.partition("/")
    if kind != "Patient" or not ref_id:
        raise MappingError("observation has no Patient subject")
    return ref_id


def _to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise MappingError("non-numeric value") from exc


def _format_number(value) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _parse_date(value: str | None) -> date | None:
    """FHIR dates may be partial ('1974' or '1974-03'). We keep only full dates."""
    if not value or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        # Date-only effective values ('2026-01-15') -> midnight UTC.
        parsed = parsed.replace(tzinfo=UTC)
    return parsed
