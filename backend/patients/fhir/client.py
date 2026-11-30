"""Thin FHIR R4 HTTP client: GET with retry/backoff + Bundle paging.

Only GET is used, so retrying is always safe (idempotent requests).
"""

import logging
import time
from collections.abc import Iterator
from urllib.parse import urlsplit

import httpx
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

logger = logging.getLogger(__name__)

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 30


class FhirClientError(Exception):
    """Request failed for good (4xx, or retries exhausted)."""


class RetryableError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


_backoff = wait_exponential_jitter(initial=1, max=20)


def _wait(state: RetryCallState) -> float:
    """Honour Retry-After from the server when present, else exponential backoff + jitter."""
    exc = state.outcome.exception() if state.outcome else None
    if isinstance(exc, RetryableError) and exc.retry_after is not None:
        return min(exc.retry_after, MAX_RETRY_AFTER_SECONDS)
    return _backoff(state)


def _log_retry(state: RetryCallState) -> None:
    exc = state.outcome.exception() if state.outcome else None
    logger.warning("FHIR request failed (attempt %s): %s; retrying", state.attempt_number, exc)


class FhirClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 10.0,
        max_attempts: int = 5,
        http: httpx.Client | None = None,
        sleep=time.sleep,
    ):
        self.base_url = base_url.rstrip("/")
        self._host = urlsplit(self.base_url).netloc
        # Close only a connection pool we created; an injected client belongs to the caller.
        self._owns_http = http is None
        self._http = http or httpx.Client(
            timeout=timeout, headers={"Accept": "application/fhir+json"}
        )
        # Retry policy is built per instance so tests can pass max_attempts and a no-op sleep.
        self._get_json = retry(
            retry=retry_if_exception_type(RetryableError),
            stop=stop_after_attempt(max_attempts),
            wait=_wait,
            before_sleep=_log_retry,
            sleep=sleep,
            reraise=True,
        )(self._get_json_once)

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "FhirClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def get_json(self, url: str, params: dict | None = None) -> dict:
        try:
            return self._get_json(url, params)
        except RetryableError as exc:
            raise FhirClientError(f"giving up after retries: {exc}") from exc

    def iter_bundles(self, resource_type: str, params: dict) -> Iterator[dict]:
        """Yield search Bundles page by page, following link[relation=next]."""
        url: str | None = f"{self.base_url}/{resource_type}"
        page_params: dict | None = params
        while url:
            bundle = self.get_json(url, page_params)
            if bundle.get("resourceType") != "Bundle":
                raise FhirClientError("expected a Bundle")
            yield bundle
            url = self._next_link(bundle)
            page_params = None  # the next link already carries all query params

    def _get_json_once(self, url: str, params: dict | None) -> dict:
        try:
            response = self._http.get(url, params=params)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise RetryableError(f"{type(exc).__name__}") from exc

        if response.status_code in RETRYABLE_STATUSES:
            raise RetryableError(
                f"HTTP {response.status_code}",
                retry_after=_parse_retry_after(response.headers.get("Retry-After")),
            )
        if response.is_error:
            # 4xx: our request is wrong, retrying will not help.
            raise FhirClientError(f"HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise FhirClientError("response is not JSON") from exc

    def _next_link(self, bundle: dict) -> str | None:
        for link in bundle.get("link") or []:
            if link.get("relation") == "next":
                url = link.get("url")
                # Never follow a paging link to a different host.
                if url and urlsplit(url).netloc != self._host:
                    raise FhirClientError("next link points to another host")
                return url
        return None


def _parse_retry_after(value: str | None) -> float | None:
    # Only the delta-seconds form; HTTP-date form falls back to normal backoff.
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None
