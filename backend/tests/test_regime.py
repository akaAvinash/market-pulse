from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from market_pulse_backend.regime import Bar, classify_regime

NOW = datetime(2030, 1, 8, 10, tzinfo=timezone.utc)
OPEN = NOW - timedelta(minutes=45)


def candles(count, minutes, value):
    return [
        Bar(NOW - timedelta(minutes=minutes * (count - i - 1)),
            value(i) + 1, value(i) - 1, value(i))
        for i in range(count)
    ]


def classify(short, long, **overrides):
    options = dict(as_of=NOW, session="OPEN", session_open=OPEN)
    return classify_regime(short, long, **(options | overrides))


def up(index):
    return 100 + index


@pytest.mark.parametrize(("direction", "expected"), [(1, "BULLISH"), (-1, "BEARISH")])
def test_direction_with_minimum_completed_history(direction, expected):
    def trend(index):
        return 100 + direction * index

    assert classify(candles(50, 5, trend), candles(20, 15, trend))["state"] == expected


def test_choppy_history_is_sideways():
    def chop(index):
        return 100 + (-1) ** index

    assert classify(candles(60, 5, chop), candles(24, 15, chop))["state"] == "SIDEWAYS"


def test_reversal_without_long_confirmation_is_sideways():
    def reversal(index):
        return 200 + min(index, 40) - 4 * max(index - 40, 0)

    short = candles(75, 5, reversal)
    assert classify(short, candles(32, 15, up))["state"] == "SIDEWAYS"
    assert classify(short, candles(32, 15, lambda i: 200 - i))["state"] == "BEARISH"


def test_future_candles_cannot_change_historical_snapshot():
    short = candles(50, 5, up)
    long = candles(20, 15, up)
    future = replace(short[-1], end=NOW + timedelta(minutes=1), close=float("nan"))
    assert classify(short + [future], long + [future]) == classify(short, long)
    assert classify(short[:-1] + [future], long)["state"] == "UNKNOWN"


def test_warmup_ends_at_exact_boundary():
    short, long = candles(50, 5, up), candles(20, 15, up)
    assert classify(short, long, session_open=NOW - timedelta(minutes=29))["reason"].startswith("WARMUP")
    assert classify(short, long, session_open=NOW - timedelta(minutes=30))["state"] == "BULLISH"


@pytest.mark.parametrize("session", ["CLOSED", "UNKNOWN"])
def test_requires_explicit_open_session(session):
    assert classify([], [], session=session)["state"] == "UNKNOWN"


def test_stale_completed_bar_boundary():
    short, long = candles(50, 5, up), candles(20, 15, up)
    assert classify(short, long, as_of=NOW + timedelta(minutes=10))["state"] == "BULLISH"
    assert classify(short, long, as_of=NOW + timedelta(minutes=10, seconds=1)) == {
        "state": "UNKNOWN", "strength": None, "reason": "Stale 5m candles",
    }


def test_duplicate_candle_end_is_rejected():
    short, long = candles(50, 5, up), candles(20, 15, up)
    assert classify(short + short[-1:], long)["reason"] == "Duplicate candle end time"
