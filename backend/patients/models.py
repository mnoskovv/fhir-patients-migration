"""Internal, simplified model. FHIR is the source format, not our storage format."""

from django.db import models


class Patient(models.Model):
    # Natural key from the source system. Unique -> re-import is an upsert, not a duplicate.
    fhir_id = models.CharField(max_length=64, unique=True)
    family_name = models.CharField(max_length=200, blank=True)
    given_name = models.CharField(max_length=200, blank=True)
    gender = models.CharField(max_length=16, default="unknown")
    birth_date = models.DateField(null=True, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    imported_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["family_name", "given_name", "id"]

    def __str__(self) -> str:
        # Deliberately no name here: __str__ ends up in logs and error reports.
        return f"Patient {self.fhir_id}"


class Observation(models.Model):
    fhir_id = models.CharField(max_length=64, unique=True)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="observations")
    status = models.CharField(max_length=32, blank=True)
    code_system = models.CharField(max_length=200, blank=True)
    code = models.CharField(max_length=64, blank=True)
    display = models.CharField(max_length=500, blank=True)
    # value[x] flattened: numeric values stay queryable, everything else is text.
    value_numeric = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    value_text = models.CharField(max_length=500, blank=True)
    unit = models.CharField(max_length=64, blank=True)
    effective_at = models.DateTimeField(null=True, blank=True)
    imported_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-effective_at", "code"]
        indexes = [models.Index(fields=["patient", "effective_at"])]

    def __str__(self) -> str:
        return f"Observation {self.fhir_id}"
