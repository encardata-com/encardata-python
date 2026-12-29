"""Client for the encardata.com Encar API (https://api.encardata.com/v1)."""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, Iterator, List, Optional, Union

from . import __version__
from .errors import EncardataError, RateLimitError, error_for

DEFAULT_BASE_URL = "https://api.encardata.com/v1"

Params = Dict[str, Any]


def _clean(params: Optional[Params]) -> Dict[str, str]:
    """Drop None values and encode booleans and lists the way the API expects."""
    out: Dict[str, str] = {}
    for key, value in (params or {}).items():
        if value is None:
            continue
        if isinstance(value, bool):
            out[key] = "true" if value else "false"
        elif isinstance(value, (list, tuple, set)):
            out[key] = ",".join(str(v) for v in value)
        else:
            out[key] = str(value)
    return out


class Encardata:
    """Encar.com car listings as JSON.

    >>> from encardata import Encardata
    >>> client = Encardata()  # reads ENCARDATA_API_KEY
    >>> page = client.search_cars(q="sorento", year_from=2020, per_page=5)
    >>> for car in page["data"]:
    ...     print(car["title"], car["price"]["eur"])

    Paged endpoints (``search_cars``, ``inspections``, ``changes``) return the
    whole response (``data``, ``meta``, ``links``); single resources and
    dictionaries return the unwrapped ``data``. The ``iter_*`` helpers walk
    every page for you.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        user_agent: Optional[str] = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("ENCARDATA_API_KEY")
        self.base_url = (base_url or os.environ.get("ENCARDATA_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.user_agent = user_agent or f"encardata-python/{__version__}"
        #: Rate-limit headers of the last response (``limit``, ``remaining``,
        #: ``quota_limit``, ``quota_remaining``, ``quota_reset``).
        self.rate_limit: Dict[str, Optional[str]] = {}

    # ------------------------------------------------------------------ core

    def request(
        self,
        method: str,
        path: str,
        params: Optional[Params] = None,
        body: Optional[Any] = None,
    ) -> Any:
        """Send one request and return the decoded JSON body.

        Retries network errors, 5xx and per-minute 429s (honouring
        ``Retry-After``) up to ``max_retries`` times. A daily quota error is
        raised at once.
        """
        url = self.base_url + "/" + path.lstrip("/")
        query = _clean(params)
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if data is not None:
            headers["Content-Type"] = "application/json"

        attempt = 0
        while True:
            req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    self._remember_limits(resp.headers)
                    raw = resp.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as exc:
                self._remember_limits(exc.headers)
                try:
                    raw = exc.read()
                finally:
                    exc.close()
                try:
                    payload: Any = json.loads(raw) if raw else None
                except ValueError:
                    payload = raw.decode("utf-8", "replace")
                retry_after = _retry_after(exc.headers.get("Retry-After") if exc.headers else None)
                err = error_for(exc.code, payload, retry_after)
                retryable = exc.code >= 500 or (isinstance(err, RateLimitError) and err.code != "daily_quota_exceeded")
                if retryable and attempt < self.max_retries:
                    attempt += 1
                    time.sleep(min(retry_after or _backoff(attempt), 60.0))
                    continue
                raise err from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt < self.max_retries:
                    attempt += 1
                    time.sleep(_backoff(attempt))
                    continue
                raise EncardataError(f"network error: {getattr(exc, 'reason', exc)}", code="network_error") from exc

    def _remember_limits(self, headers: Any) -> None:
        if not headers:
            return
        self.rate_limit = {
            "limit": headers.get("X-RateLimit-Limit"),
            "remaining": headers.get("X-RateLimit-Remaining"),
            "quota_limit": headers.get("X-Quota-Limit"),
            "quota_remaining": headers.get("X-Quota-Remaining"),
            "quota_reset": headers.get("X-Quota-Reset"),
        }

    def _get_data(self, path: str, params: Optional[Params] = None) -> Any:
        payload = self.request("GET", path, params)
        return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload

    def _iter_pages(self, path: str, params: Params, max_items: Optional[int]) -> Iterator[Dict[str, Any]]:
        page = int(params.pop("page", 1) or 1)
        seen = 0
        while True:
            payload = self.request("GET", path, {**params, "page": page})
            items = payload.get("data") or []
            for item in items:
                yield item
                seen += 1
                if max_items is not None and seen >= max_items:
                    return
            meta = payload.get("meta") or {}
            links = payload.get("links") or {}
            total_pages = meta.get("total_pages")
            if not items or not links.get("next") or (total_pages is not None and page >= int(total_pages)):
                return
            page += 1

    # ------------------------------------------------------------------ cars

    def search_cars(self, **filters: Any) -> Dict[str, Any]:
        """``GET /cars``: one page of listings.

        Filters: ``q``, ``manufacturer_id``, ``model_id``, ``generation_id``,
        ``year_from``/``year_to``, ``price_krw_from``/``_to``,
        ``price_eur_from``/``_to``, ``mileage_from``/``_to``, ``fuel``,
        ``transmission``, ``body_type``, ``drive``, ``color`` (strings or
        lists), ``accident_free``, ``inspected``, ``status`` (``sale``/``sold``),
        ``vin``, ``updated_after``, ``first_seen_after``, ``sort``
        (``newest``, ``price_asc``, ``mileage_asc``, ``year_desc``, ...),
        ``page``, ``per_page`` (max 100).
        """
        return self.request("GET", "/cars", filters)

    def iter_cars(self, *, max_items: Optional[int] = None, per_page: int = 100, **filters: Any) -> Iterator[Dict[str, Any]]:
        """Yield every car matching ``filters``, page after page."""
        return self._iter_pages("/cars", {**filters, "per_page": per_page}, max_items)

    def get_car(self, car_id: Union[int, str]) -> Dict[str, Any]:
        """``GET /cars/{id}``: full detail (options, inspection, insurance history...)."""
        return self._get_data(f"/cars/{_seg(car_id)}")

    def get_car_by_encar_id(self, encar_id: Union[int, str]) -> Dict[str, Any]:
        """``GET /cars/by-encar-id/{encarId}``: look a car up by its Encar listing id."""
        return self._get_data(f"/cars/by-encar-id/{_seg(encar_id)}")

    def get_car_by_vin(self, vin: str) -> Dict[str, Any]:
        """``GET /cars/by-vin/{vin}``."""
        return self._get_data(f"/cars/by-vin/{_seg(vin)}")

    # ----------------------------------------------------------- inspections

    def inspections(self, **filters: Any) -> Dict[str, Any]:
        """``GET /inspections``: cars checked on site, newest report first."""
        return self.request("GET", "/inspections", filters)

    def iter_inspections(self, *, max_items: Optional[int] = None, per_page: int = 100, **filters: Any) -> Iterator[Dict[str, Any]]:
        return self._iter_pages("/inspections", {**filters, "per_page": per_page}, max_items)

    def get_inspection(self, car_id: Union[int, str]) -> Dict[str, Any]:
        """``GET /cars/{id}/inspection``: the full on-site inspection report."""
        return self._get_data(f"/cars/{_seg(car_id)}/inspection")

    # --------------------------------------------------------------- catalog

    def manufacturers(self) -> List[Dict[str, Any]]:
        return self._get_data("/manufacturers")

    def models(self, manufacturer_id: Union[int, str]) -> List[Dict[str, Any]]:
        return self._get_data("/models", {"manufacturer_id": manufacturer_id})

    def generations(self, model_id: Union[int, str]) -> List[Dict[str, Any]]:
        return self._get_data("/generations", {"model_id": model_id})

    def options(self) -> Any:
        """Option code dictionary (sunroof, HUD, heated seats ...)."""
        return self._get_data("/options")

    def vocabulary(self) -> Any:
        """Accepted values for enum filters (fuel, body_type, color ...)."""
        return self._get_data("/vocabulary")

    # ------------------------------------------------------- changes (Pro+)

    def changes(
        self,
        *,
        after: Optional[int] = None,
        since: Optional[str] = None,
        types: Optional[Union[str, Iterable[str]]] = None,
        limit: Optional[int] = None,
        only_catalog: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """``GET /changes``: ``car.added`` / ``car.changed`` / ``car.removed`` events.

        Start with ``since=<ISO instant>`` or ``after=0`` and then pass
        ``meta['next_cursor']``.
        """
        if isinstance(types, str):
            types = [types]
        return self.request(
            "GET",
            "/changes",
            {"after": after, "since": since, "types": list(types) if types else None, "limit": limit, "only_catalog": only_catalog},
        )

    def iter_changes(
        self,
        *,
        after: Optional[int] = None,
        since: Optional[str] = None,
        types: Optional[Union[str, Iterable[str]]] = None,
        only_catalog: Optional[bool] = None,
        follow: bool = False,
        poll_interval: float = 60.0,
    ) -> Iterator[Dict[str, Any]]:
        """Yield change events in order. With ``follow=True`` it keeps polling.

        Save ``event['cursor']`` of the last event you handled and pass it as
        ``after`` when you restart.
        """
        cursor = after
        first = True
        while True:
            page = self.changes(
                after=cursor,
                since=since if first and cursor is None else None,
                types=types,
                limit=500,
                only_catalog=only_catalog,
            )
            first = False
            for event in page.get("data") or []:
                yield event
            meta = page.get("meta") or {}
            if meta.get("next_cursor") is not None:
                cursor = int(meta["next_cursor"])
            if meta.get("has_more"):
                continue
            if not follow:
                return
            time.sleep(poll_interval)

    # ------------------------------------------------------- dumps (Enterprise)

    def dumps(self) -> List[Dict[str, Any]]:
        """``GET /dumps``: nightly catalog dumps (jsonl and csv, gzipped)."""
        return self._get_data("/dumps")

    def download_dump(self, name: str, path: str, sha256: Optional[str] = None, chunk_size: int = 1 << 20) -> str:
        """Download one dump file to ``path`` and check its SHA-256 when given."""
        url = f"{self.base_url}/dumps/{_seg(name)}"
        headers = {"User-Agent": self.user_agent}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        digest = hashlib.sha256()
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 300)) as resp, open(path, "wb") as fh:
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    digest.update(chunk)
                    fh.write(chunk)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            finally:
                exc.close()
            try:
                payload: Any = json.loads(raw)
            except ValueError:
                payload = None
            raise error_for(exc.code, payload) from None
        if sha256 and digest.hexdigest() != sha256.lower():
            raise EncardataError(f"checksum mismatch for {name}", code="checksum_mismatch")
        return path

    # ----------------------------------------------------- webhooks (Pro+)

    def list_webhooks(self) -> List[Dict[str, Any]]:
        return self._get_data("/webhooks")

    def create_webhook(self, url: str, *, events: Optional[Iterable[str]] = None, start: Optional[str] = None) -> Dict[str, Any]:
        """Create a webhook. The returned ``secret`` is shown only once: store it."""
        body: Dict[str, Any] = {"url": url}
        if events is not None:
            body["events"] = list(events)
        if start is not None:
            body["start"] = start
        payload = self.request("POST", "/webhooks", body=body)
        return payload.get("data", payload) if isinstance(payload, dict) else payload

    def delete_webhook(self, webhook_id: Union[int, str]) -> Any:
        return self.request("DELETE", f"/webhooks/{_seg(webhook_id)}")

    def enable_webhook(self, webhook_id: Union[int, str]) -> Any:
        return self.request("POST", f"/webhooks/{_seg(webhook_id)}/enable")

    def test_webhook(self, webhook_id: Union[int, str]) -> Any:
        return self.request("POST", f"/webhooks/{_seg(webhook_id)}/test")

    def webhook_deliveries(self, webhook_id: Union[int, str]) -> List[Dict[str, Any]]:
        return self._get_data(f"/webhooks/{_seg(webhook_id)}/deliveries")

    # ---------------------------------------------------------------- account

    def me(self) -> Dict[str, Any]:
        """Your plan, limits and usage."""
        return self._get_data("/me")

    def stats(self) -> Dict[str, Any]:
        """Live dataset numbers (no key needed)."""
        return self._get_data("/stats")

    def status(self) -> Dict[str, Any]:
        """Service status of the crawl, change feed, API and webhooks (no key needed)."""
        return self._get_data("/status")

    def plans(self) -> Any:
        """Price list (no key needed)."""
        return self._get_data("/billing/plans")


def _seg(value: Union[int, str]) -> str:
    return urllib.parse.quote(str(value), safe="")


def _retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _backoff(attempt: int) -> float:
    return min(0.5 * (2 ** (attempt - 1)) + random.uniform(0, 0.25), 10.0)
