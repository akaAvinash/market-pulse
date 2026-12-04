import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from market_pulse_backend.api import create_app
from market_pulse_backend.config import Config
from market_pulse_backend.provider import SyntheticProvider

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Draft202012Validator(
    json.loads((ROOT / "contracts/snapshot.schema.json").read_text(encoding="utf-8")),
    format_checker=FormatChecker(),
)
BASE = "/api/v1"


@pytest.fixture
def client():
    return TestClient(create_app())


def test_health(client):
    response = client.get(f"{BASE}/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "1.0", "mode": "MOCK"}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("underlying", ["NIFTY", "BANKNIFTY"])
def test_snapshots_for_all_expiries(client, underlying):
    response = client.get(f"{BASE}/expiries", params={"underlying": underlying})
    expiries = response.json()["expiries"]
    assert len(expiries) >= 2
    assert expiries == sorted(set(expiries))
    path = f"{BASE}/snapshot"
    default = client.get(path, params={"underlying": underlying}).json()
    assert default["expiry"] == expiries[0]
    assert default["as_of"] == response.json()["as_of"]
    symbols = set()
    for expiry in expiries:
        response = client.get(path, params={"underlying": underlying, "expiry": expiry})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        SCHEMA.validate(data)
        assert data["mode"] == "MOCK"
        assert data["expiry"] == expiry
        assert data["underlying"] == underlying
        assert data["session_id"] == default["session_id"]
        assert data["sequence"] == default["sequence"]
        for row in data["chain"]:
            for right in ("ce", "pe"):
                quote = row[right]
                if quote is not None:
                    assert quote["symbol"] not in symbols
                    symbols.add(quote["symbol"])
        for side in ("ce", "pe"):
            candidate = data[f"best_{side}"]
            if candidate:
                row = next(row for row in data["chain"] if row["strike"] == candidate["strike"])
                assert row[side]["symbol"] == candidate["symbol"]


@pytest.mark.parametrize(("params", "status", "code"), [
    ({}, 400, "INVALID_QUERY"),
    ({"underlying": "OTHER"}, 400, "INVALID_QUERY"),
    ({"underlying": "NIFTY", "expiry": "2030-W02-2"}, 400, "INVALID_QUERY"),
    ({"underlying": "NIFTY", "expiry": "2030-1-8"}, 400, "INVALID_QUERY"),
    ({"underlying": "NIFTY", "expiry": "1990-01-01"}, 404, "UNKNOWN_EXPIRY"),
])
def test_query_errors(client, params, status, code):
    response = client.get(f"{BASE}/snapshot", params=params)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["cache-control"] == "no-store"


def test_backend_remains_healthy_when_feed_fails_and_recovers():
    class TemporaryFailure(SyntheticProvider):
        attempts = 0

        def expiries(self, underlying):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("private upstream detail")
            return super().expiries(underlying)

    client = TestClient(create_app(TemporaryFailure()))
    response = client.get(f"{BASE}/snapshot?underlying=NIFTY")
    assert response.status_code == 503
    assert response.json()["error"]["retryable"]
    assert "private upstream detail" not in response.text
    assert client.get(f"{BASE}/health").status_code == 200
    assert client.get(f"{BASE}/snapshot?underlying=NIFTY").status_code == 200


def test_valid_expiry_empty_chain():
    class EmptyChain(SyntheticProvider):
        def snapshot(self, underlying, expiry):
            data = super().snapshot(underlying, expiry)
            return {**data, "chain": [], "atm_strike": None}

    client = TestClient(create_app(EmptyChain()))
    response = client.get(f"{BASE}/snapshot?underlying=NIFTY")
    assert response.status_code == 200
    data = response.json()
    SCHEMA.validate(data)
    assert data["mode"] == "UNAVAILABLE"
    assert data["chain"] == []
    assert data["no_trade"]


def test_concurrent_first_reads_share_generation(client):
    def request(underlying):
        return client.get(f"{BASE}/snapshot", params={"underlying": underlying}).json()

    with ThreadPoolExecutor(max_workers=4) as workers:
        responses = list(workers.map(request, ["NIFTY", "BANKNIFTY"] * 4))
    assert len({(data["session_id"], data["sequence"]) for data in responses}) == 1
    assert {data["underlying"] for data in responses} == {"NIFTY", "BANKNIFTY"}


def test_default_bind_and_reject_live_mode(monkeypatch):
    monkeypatch.delenv("MARKET_PULSE_MODE", raising=False)
    monkeypatch.delenv("MARKET_PULSE_PORT", raising=False)
    assert Config.from_environment() == Config(host="127.0.0.1", port=8765)
    monkeypatch.setenv("MARKET_PULSE_MODE", "LIVE")
    monkeypatch.delenv("KITE_API_KEY", raising=False)
    monkeypatch.delenv("KITE_ACCESS_TOKEN", raising=False)
    with pytest.raises(ValueError, match="LIVE mode requires"):
        Config.from_environment()
