import copy
import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class FakeFhirClient:
    """Stands in for FhirClient: returns canned Bundles, no network."""

    def __init__(self, bundles):
        self.bundles = bundles
        self.calls = []

    def iter_bundles(self, resource_type, params):
        self.calls.append((resource_type, params))
        yield from copy.deepcopy(self.bundles)


@pytest.fixture
def patients_page():
    return json.loads((FIXTURES / "patients_page.json").read_text())


@pytest.fixture
def fake_client(patients_page):
    return FakeFhirClient([patients_page])
