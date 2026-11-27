from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from patients.fhir.client import FhirClient, FhirClientError
from patients.importer import import_patients


class Command(BaseCommand):
    help = "Import Patients and their Observations from a FHIR R4 server."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20, help="max patients to import")
        parser.add_argument("--base-url", default=settings.FHIR_BASE_URL)

    def handle(self, *args, limit: int, base_url: str, **options):
        if limit < 1:
            raise CommandError("--limit must be >= 1")
        client = FhirClient(base_url)
        try:
            stats = import_patients(client, limit=limit)
        except FhirClientError as exc:
            # Already-imported patients stay (per-patient transactions); rerun is safe.
            raise CommandError(f"FHIR import failed: {exc}") from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {stats.patients} patients, {stats.observations} observations, "
                f"skipped {stats.skipped}"
            )
        )
