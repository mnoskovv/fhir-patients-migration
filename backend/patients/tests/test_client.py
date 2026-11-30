import httpx
import pytest
import respx

from patients.fhir.client import FhirClient, FhirClientError

BASE = "https://fhir.test/baseR4"


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def client(sleeps):
    return FhirClient(BASE, max_attempts=3, sleep=sleeps.append)


@respx.mock
def test_retries_5xx_then_succeeds(client, sleeps):
    route = respx.get(f"{BASE}/Patient").mock(
        side_effect=[httpx.Response(503), httpx.Response(502), httpx.Response(200, json={"ok": 1})]
    )
    assert client.get_json(f"{BASE}/Patient") == {"ok": 1}
    assert route.call_count == 3
    assert len(sleeps) == 2


@respx.mock
def test_retries_timeout(client):
    respx.get(f"{BASE}/Patient").mock(
        side_effect=[httpx.ConnectTimeout("slow"), httpx.Response(200, json={})]
    )
    assert client.get_json(f"{BASE}/Patient") == {}


@respx.mock
def test_429_honours_retry_after(client, sleeps):
    respx.get(f"{BASE}/Patient").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json={}),
        ]
    )
    client.get_json(f"{BASE}/Patient")
    assert sleeps == [7.0]


@respx.mock
def test_4xx_is_not_retried(client):
    route = respx.get(f"{BASE}/Patient").mock(return_value=httpx.Response(404))
    with pytest.raises(FhirClientError, match="HTTP 404"):
        client.get_json(f"{BASE}/Patient")
    assert route.call_count == 1


@respx.mock
def test_gives_up_after_max_attempts(client):
    route = respx.get(f"{BASE}/Patient").mock(return_value=httpx.Response(500))
    with pytest.raises(FhirClientError, match="giving up"):
        client.get_json(f"{BASE}/Patient")
    assert route.call_count == 3


@respx.mock
def test_iter_bundles_follows_next_link(client):
    page2 = f"{BASE}?_getpages=abc&_getpagesoffset=1"
    respx.get(f"{BASE}/Patient").mock(
        return_value=httpx.Response(
            200, json={"resourceType": "Bundle", "link": [{"relation": "next", "url": page2}]}
        )
    )
    respx.get(page2).mock(return_value=httpx.Response(200, json={"resourceType": "Bundle"}))
    assert len(list(client.iter_bundles("Patient", {"_count": 1}))) == 2


@respx.mock
def test_refuses_next_link_to_other_host(client):
    respx.get(f"{BASE}/Patient").mock(
        return_value=httpx.Response(
            200,
            json={
                "resourceType": "Bundle",
                "link": [{"relation": "next", "url": "https://evil.test/x"}],
            },
        )
    )
    with pytest.raises(FhirClientError, match="another host"):
        list(client.iter_bundles("Patient", {}))


def test_context_manager_closes_own_http_client():
    with FhirClient(BASE) as client:
        http = client._http
    assert http.is_closed


def test_injected_http_client_is_left_open():
    http = httpx.Client()
    with FhirClient(BASE, http=http):
        pass
    assert not http.is_closed
    http.close()
