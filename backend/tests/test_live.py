import json
from datetime import datetime, timedelta
from threading import Event

import httpx
from fastapi.testclient import TestClient

from market_pulse_backend.api import create_app
from market_pulse_backend.kite import IST, KiteClient, KiteError
from market_pulse_backend.live import LiveFeed, Sessions
from test_api import SCHEMA
from test_kite import AS_OF, ROWS, master, quote

NIFTY = "/api/v1/snapshot?underlying=NIFTY"
BANK = "/api/v1/snapshot?underlying=BANKNIFTY"
ROWS = [*ROWS, "81,NIFTY30FEB24850CE,NIFTY,2030-02-28,24850,0.05,50,CE,NFO-OPT,NFO"]


class KiteDouble:
    failure = None
    missing = False

    def __init__(self):
        self.now = AS_OF
        self.instrument_reads = 0
        self.quote_reads = []
        self.candle_reads = 0

    def respond(self, request):
        path = request.url.path
        if self.failure:
            return httpx.Response(self.failure, json={"message": "Do not expose this"})
        if path == "/instruments/NFO":
            self.instrument_reads += 1
            return httpx.Response(200, text=master(ROWS))
        if path.startswith("/instruments/historical/"):
            self.candle_reads += 1
            return httpx.Response(200, json={"status": "success", "data": {"candles": []}})
        keys = request.url.params.get_list("i")
        self.quote_reads.append(keys)
        timestamp = (self.now - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
        tokens = {
            "NSE:NIFTY 50": (10, 24857),
            "NSE:NIFTY BANK": (11, 53248),
            "NFO:NIFTY30JAN24850CE": (71, 60),
            "NFO:NIFTY30JAN24850PE": (72, 65),
            "NFO:BANKNIFTY30JAN53200CE": (73, 130),
            "NFO:NIFTY30FEB24850CE": (81, 90),
        }
        data = {key: quote(tokens[key][0], last_price=tokens[key][1], timestamp=timestamp)
                for key in keys if not self.missing or key.startswith("NSE:")}
        return httpx.Response(200, json={"status": "success", "data": data})

    def feed(self, sessions=True):
        dates = {AS_OF.date(): (AS_OF - timedelta(hours=1), AS_OF + timedelta(hours=5))}
        client = KiteClient("ExampleKey", "ExampleToken",
                            transport=httpx.MockTransport(self.respond), pause=lambda _: None)
        return LiveFeed(client, Sessions(dates if sessions else {}), now=lambda: self.now)


def test_loopback_reads_only_cache_and_supports_expiry_switching():
    upstream = KiteDouble()
    feed = upstream.feed()
    try:
        http = TestClient(create_app(live=feed))
        assert http.get("/api/v1/health").json()["mode"] == "LIVE"
        assert http.get(NIFTY).status_code == 503
        assert feed.refresh()
        first = http.get(NIFTY)
        assert first.headers["cache-control"] == "no-store"
        first = first.json()
        bank = http.get(BANK).json()
        for result in (first, bank):
            SCHEMA.validate(result)
            assert result["mode"] == "LIVE"
            assert result["source"] == "kite"
        assert bank["session_id"] == first["session_id"]
        assert bank["sequence"] > first["sequence"]
        expiries = http.get("/api/v1/expiries?underlying=NIFTY").json()
        assert expiries["expiries"] == ["2030-01-31", "2030-02-28"]
        assert expiries["mode"] == "LIVE"
        assert http.get(NIFTY + "&expiry=2030-03-01").status_code == 404
        assert http.get(NIFTY + "&expiry=2030-02-28").status_code == 503
        assert len(upstream.quote_reads) == 2
        assert feed.refresh()
        result = http.get(NIFTY + "&expiry=2030-02-28").json()
        SCHEMA.validate(result)
        assert result["chain"][0]["ce"]["ltp"] == 90
        assert result["sequence"] > bank["sequence"]
        assert upstream.instrument_reads == 1
        assert upstream.candle_reads == 4
    finally:
        feed.client.close()


def test_stale_retention_and_recovery():
    upstream = KiteDouble()
    feed = upstream.feed()
    try:
        assert feed.refresh()
        _, before = feed.snapshot("NIFTY", None)
        upstream.now += timedelta(seconds=11)
        _, aged = feed.snapshot("NIFTY", None)
        assert aged["mode"] == "STALE"
        assert aged["no_trade"]
        upstream.failure = 502
        assert not feed.refresh()
        _, stale = feed.snapshot("NIFTY", None)
        assert stale["chain"] == before["chain"]
        assert stale["as_of"] == before["as_of"]
        assert stale["received_at"] == before["received_at"]
        SCHEMA.validate(stale)
        upstream.failure = None
        assert feed.refresh()
        _, recovered = feed.snapshot("NIFTY", None)
        assert recovered["mode"] == "LIVE"
        assert recovered["sequence"] > stale["sequence"]
    finally:
        feed.client.close()


def test_unknown_session_and_unavailable_snapshot():
    upstream = KiteDouble()
    feed = upstream.feed(sessions=False)
    try:
        assert feed.refresh()
        _, data = feed.snapshot("NIFTY", None)
        assert (data["mode"], data["market_session"], data["no_trade"]) == ("STALE", "UNKNOWN", True)
        assert upstream.candle_reads == 0
        upstream.missing = True
        assert feed.refresh()
        _, data = feed.snapshot("NIFTY", None)
        assert data["mode"] == "UNAVAILABLE"
        assert data["chain"] == []
        SCHEMA.validate(data)
    finally:
        feed.client.close()


def test_closed_and_denied_feed_states():
    upstream = KiteDouble()
    feed = upstream.feed()
    try:
        assert feed.refresh()
        upstream.now += timedelta(hours=6)
        _, data = feed.snapshot("NIFTY", None)
        assert (data["mode"], data["market_session"], data["no_trade"]) == ("CLOSED", "CLOSED", True)
        upstream.failure = 403
        try:
            feed.refresh()
        except KiteError:
            pass
        http = TestClient(create_app(live=feed))
        response = http.get(NIFTY)
        assert response.status_code == 503
        assert not response.json()["error"]["retryable"]
        assert "Do not expose" not in response.text
        assert http.get("/api/v1/health").status_code == 200
    finally:
        feed.client.close()


def test_app_lifespan_refreshes_and_stops_thread():
    upstream = KiteDouble()
    feed = upstream.feed()
    completed = Event()
    refresh = feed.refresh

    def record_refresh():
        result = refresh()
        completed.set()
        return result

    feed.refresh = record_refresh
    with TestClient(create_app(live=feed)) as http:
        assert completed.wait(3)
        assert http.get(NIFTY).json()["mode"] == "LIVE"
    assert not feed.thread.is_alive()


def test_session_file_only_applies_to_verified_dates(tmp_path):
    path = tmp_path / "sessions.json"
    path.write_text(json.dumps({"2030-01-08": [
        "2030-01-08T09:15:00+05:30", "2030-01-08T15:30:00+05:30"
    ], "2030-01-09": None}))
    sessions = Sessions.from_file(path)
    assert sessions.state(AS_OF)[0] == "OPEN"
    assert sessions.state(AS_OF + timedelta(days=1))[0] == "CLOSED"
    assert sessions.state(AS_OF + timedelta(days=2))[0] == "UNKNOWN"
