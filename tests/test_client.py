"""Tests against a local fake of the API, plus opt-in live checks.

Run: python -m unittest discover -s tests
Live public endpoints: ENCARDATA_LIVE=1 python -m unittest discover -s tests
Live keyed endpoints: also set ENCARDATA_API_KEY.
"""

from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import unittest
import urllib.parse
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from encardata import (  # noqa: E402
    AuthenticationError,
    CursorExpiredError,
    Encardata,
    NotFoundError,
    PlanError,
    RateLimitError,
    SignatureError,
    parse_webhook,
    verify_signature,
)
from encardata.__main__ import main as cli_main  # noqa: E402
from encardata.webhooks import sign  # noqa: E402

KEY = "ed_test_abc"
CARS = [{"id": i, "encar_id": str(1000 + i), "title": f"Kia Sorento {i}", "price": {"krw": 20_000_000 + i, "eur": 14_000 + i}} for i in range(1, 8)]


class FakeApi(BaseHTTPRequestHandler):
    calls: list = []
    flaky = {"n": 0}

    def log_message(self, *args):  # silence
        pass

    def _send(self, status, payload, headers=None):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-RateLimit-Limit", "60")
        self.send_header("X-RateLimit-Remaining", "59")
        self.send_header("X-Quota-Remaining", "499")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _err(self, status, code, headers=None):
        self._send(status, {"error": {"code": code, "message": code.replace("_", " "), "docs": "https://api.encardata.com/v1/docs"}}, headers)

    def _handle(self, method):
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        FakeApi.calls.append({"method": method, "path": url.path, "query": q, "auth": self.headers.get("Authorization"), "body": body, "ua": self.headers.get("User-Agent")})
        path = url.path[3:] if url.path.startswith("/v1") else url.path

        if path == "/stats":
            return self._send(200, {"data": {"listings_live": 135000}})
        if path == "/flaky":
            FakeApi.flaky["n"] += 1
            if FakeApi.flaky["n"] < 3:
                return self._err(429, "rate_limited", {"Retry-After": "0"})
            return self._send(200, {"data": {"ok": True}})
        if path == "/server-error":
            return self._err(503, "unavailable")
        if path == "/quota":
            return self._err(429, "daily_quota_exceeded", {"Retry-After": "3600"})
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self._err(401, "invalid_api_key")
        if path == "/cars":
            page, per = int(q.get("page", 1)), int(q.get("per_page", 20))
            if q.get("status") == "sold":
                return self._err(403, "plan_upgrade_required")
            chunk = CARS[(page - 1) * per: page * per]
            total_pages = (len(CARS) + per - 1) // per
            return self._send(200, {"data": chunk, "meta": {"page": page, "per_page": per, "total": len(CARS), "total_pages": total_pages}, "links": {"next": f"/cars?page={page + 1}" if page < total_pages else None}})
        if path.startswith("/cars/by-vin/"):
            return self._send(200, {"data": {"vin": urllib.parse.unquote(path.split("/")[-1])}})
        if path.startswith("/cars/"):
            cid = path.split("/")[2]
            car = next((c for c in CARS if str(c["id"]) == cid), None)
            return self._send(200, {"data": car}) if car else self._err(404, "not_found")
        if path == "/changes":
            after = int(q.get("after", 0))
            if after == 999:
                return self._err(410, "cursor_expired")
            events = [{"cursor": c, "type": "car.added", "encar_id": str(c)} for c in range(after + 1, min(after + 3, 6) + 1)]
            nxt = events[-1]["cursor"] if events else after
            return self._send(200, {"data": events, "meta": {"next_cursor": nxt, "has_more": nxt < 6}})
        if path == "/webhooks" and method == "POST":
            return self._send(201, {"data": {"id": 7, "url": body["url"], "secret": "whsec_x"}})
        return self._err(404, "not_found")

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeApi.calls.clear()
        FakeApi.flaky["n"] = 0
        self.c = Encardata(KEY, base_url=self.base, max_retries=2)

    def test_search_encodes_filters(self):
        page = self.c.search_cars(q="sorento", fuel=["diesel", "hybrid"], accident_free=True, year_to=None, per_page=3)
        self.assertEqual(len(page["data"]), 3)
        call = FakeApi.calls[-1]
        self.assertEqual(call["auth"], f"Bearer {KEY}")
        self.assertEqual(call["query"]["fuel"], "diesel,hybrid")
        self.assertEqual(call["query"]["accident_free"], "true")
        self.assertNotIn("year_to", call["query"])
        self.assertTrue(call["ua"].startswith("encardata-python/"))
        self.assertEqual(self.c.rate_limit["remaining"], "59")

    def test_iter_cars_walks_pages_and_stops(self):
        self.assertEqual([c["id"] for c in self.c.iter_cars(per_page=3)], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(len([c for c in self.c.iter_cars(per_page=3, max_items=4)]), 4)

    def test_detail_unwraps_data(self):
        self.assertEqual(self.c.get_car(2)["title"], "Kia Sorento 2")
        self.assertEqual(self.c.get_car_by_vin("KNA/12 3")["vin"], "KNA/12 3")

    def test_errors_map_to_classes(self):
        with self.assertRaises(NotFoundError) as e:
            self.c.get_car(404)
        self.assertEqual(e.exception.status, 404)
        with self.assertRaises(AuthenticationError):
            Encardata("wrong", base_url=self.base).search_cars()
        with self.assertRaises(PlanError):
            self.c.search_cars(status="sold")
        with self.assertRaises(CursorExpiredError):
            self.c.changes(after=999)

    def test_no_key_sends_no_auth_header(self):
        c = Encardata(api_key="", base_url=self.base)
        self.assertEqual(c.stats()["listings_live"], 135000)
        self.assertIsNone(FakeApi.calls[-1]["auth"])

    def test_retries_rate_limit_then_succeeds(self):
        self.assertEqual(self.c.request("GET", "/flaky")["data"]["ok"], True)
        self.assertEqual(FakeApi.flaky["n"], 3)

    def test_daily_quota_is_not_retried(self):
        with self.assertRaises(RateLimitError) as e:
            self.c.request("GET", "/quota")
        self.assertEqual(e.exception.code, "daily_quota_exceeded")
        self.assertEqual(e.exception.retry_after, 3600)
        self.assertEqual(len(FakeApi.calls), 1)

    def test_server_error_retries_then_raises(self):
        c = Encardata(KEY, base_url=self.base, max_retries=1)
        with self.assertRaises(Exception):
            c.request("GET", "/server-error")
        self.assertEqual(len(FakeApi.calls), 2)

    def test_iter_changes_follows_cursor(self):
        self.assertEqual([e["cursor"] for e in self.c.iter_changes(after=0)], [1, 2, 3, 4, 5, 6])

    def test_create_webhook_posts_json(self):
        hook = self.c.create_webhook("https://example.com/h", events=["car.added"])
        self.assertEqual(hook["secret"], "whsec_x")
        self.assertEqual(FakeApi.calls[-1]["body"], {"url": "https://example.com/h", "events": ["car.added"]})

    def test_network_error(self):
        c = Encardata(KEY, base_url="http://127.0.0.1:9/v1", max_retries=0, timeout=2)
        with self.assertRaises(Exception) as e:
            c.stats()
        self.assertEqual(getattr(e.exception, "code", None), "network_error")

    def test_cli_cars(self):
        out = io.StringIO()
        with redirect_stdout(out):
            os.environ["ENCARDATA_BASE_URL"] = self.base
            try:
                rc = cli_main(["--api-key", KEY, "cars", "--q", "sorento", "--per-page", "2"])
            finally:
                del os.environ["ENCARDATA_BASE_URL"]
        self.assertEqual(rc, 0)
        self.assertEqual(len(json.loads(out.getvalue())["data"]), 2)


class WebhookTests(unittest.TestCase):
    def test_roundtrip(self):
        body = b'{"type":"car.batch","events":[]}'
        header = sign("s3cret", body)
        self.assertTrue(verify_signature("s3cret", body, header))
        self.assertEqual(parse_webhook("s3cret", body, header)["type"], "car.batch")

    def test_rejects_tampering_staleness_and_garbage(self):
        body = b'{"a":1}'
        header = sign("s3cret", body)
        self.assertFalse(verify_signature("other", body, header))
        self.assertFalse(verify_signature("s3cret", b'{"a":2}', header))
        self.assertFalse(verify_signature("s3cret", body, sign("s3cret", body, timestamp=int(time.time()) - 3600)))
        self.assertFalse(verify_signature("s3cret", body, "nonsense"))
        self.assertFalse(verify_signature("s3cret", body, None))
        with self.assertRaises(SignatureError):
            parse_webhook("other", body, header)

    def test_matches_server_format(self):
        # Same computation as WebhookSigner::sign on the server (PHP hash_hmac sha256).
        import hashlib
        import hmac
        expected = hmac.new(b"k", b"1700000000.{}", hashlib.sha256).hexdigest()
        self.assertEqual(sign("k", "{}", timestamp=1700000000), f"t=1700000000,v1={expected}")


@unittest.skipUnless(os.environ.get("ENCARDATA_LIVE"), "set ENCARDATA_LIVE=1 to call api.encardata.com")
class LiveTests(unittest.TestCase):
    def test_public_endpoints(self):
        c = Encardata(api_key="")
        self.assertGreater(c.stats()["listings_live"], 1000)
        self.assertIn(c.status()["status"], ("operational", "degraded", "down"))

    def test_missing_key_is_auth_error(self):
        with self.assertRaises(AuthenticationError) as e:
            Encardata(api_key="").search_cars(per_page=1)
        self.assertEqual(e.exception.code, "missing_api_key")

    def test_bad_key_is_auth_error(self):
        with self.assertRaises(AuthenticationError) as e:
            Encardata(api_key="ed_live_not_a_real_key").search_cars(per_page=1)
        self.assertEqual(e.exception.status, 401)

    @unittest.skipUnless(os.environ.get("ENCARDATA_API_KEY"), "needs ENCARDATA_API_KEY")
    def test_keyed_search_and_detail(self):
        c = Encardata()
        page = c.search_cars(per_page=2)
        self.assertTrue(page["data"])
        car = c.get_car(page["data"][0]["id"])
        self.assertEqual(car["id"], page["data"][0]["id"])
        self.assertTrue(c.manufacturers())
        self.assertIn("plan", c.me())


if __name__ == "__main__":
    unittest.main()
