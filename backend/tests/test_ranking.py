from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from market_pulse_backend.ranking import RankingConfig, _percentile, rank


NOW = datetime(2030, 1, 8, 4, 30, tzinfo=timezone.utc)
EXPIRY = "2030-01-08"


def chain():
    return [
        {
            "strike": strike,
            **{
                right: {
                    "symbol": f"DEMO-{strike}-{right.upper()}",
                    "bid": 99.0,
                    "ask": 101.0,
                    "ltp": 100.0,
                    "oi": 100,
                    "volume": 100,
                    "lot_size": 50,
                    "as_of": NOW.isoformat(),
                }
                for right in ("ce", "pe")
            },
        }
        for strike in (90, 95, 100, 105, 110)
    ]


def evaluate(rows, **overrides):
    kwargs = {"spot": 100, "expiry": EXPIRY, "regime": "BULLISH", "as_of": NOW}
    return rank(rows, **(kwargs | overrides))


def test_ranks_each_side_and_preserves_input():
    rows = chain()
    before = deepcopy(rows)
    result = evaluate(rows, simulated=True)
    assert rows == before
    assert result["coverage"] == 1
    assert result["no_trade"] is False
    assert result["best_ce"]["strike"] == 105
    assert result["best_ce"]["score"] == 60
    assert result["best_ce"]["expiry"] == EXPIRY
    assert result["best_ce"]["label"] == "DIRECTIONAL"
    assert result["best_ce"]["reasons"][0] == "Simulated research ranking"
    assert result["best_pe"]["strike"] == 95
    assert result["best_pe"]["label"] == "WATCH_ONLY"


@pytest.mark.parametrize("state,session", [
    ("BULLISH", "CLOSED"), ("BEARISH", "UNKNOWN"),
])
def test_wrong_regime_or_session_suppresses_candidates(state, session):
    result = evaluate(chain(), regime={"state": state}, market_session=session)
    assert result == {"coverage": 1, "best_ce": None, "best_pe": None, "no_trade": True}


@pytest.mark.parametrize("state", ["SIDEWAYS", "UNKNOWN"])
def test_open_session_without_direction_shows_both_watch_candidates(state):
    result = evaluate(chain(), regime={"state": state})
    assert result["no_trade"]
    assert result["best_ce"]["label"] == result["best_pe"]["label"] == "WATCH_ONLY"


def test_inadequate_coverage_suppresses_directional_candidates():
    rows = chain()
    for row in rows[:3]:
        row["ce"] = None
    result = evaluate(rows)
    assert result["coverage"] == 0.7 and result["no_trade"]
    assert result["best_pe"]["label"] == "WATCH_ONLY"


@pytest.mark.parametrize("field,value,coverage", [
    ("volume", 0, 1),
    ("ask", 110, 1),
    ("lot_size", None, 0.9),
    ("lot_size", True, 0.9),
    ("oi", -1, 0.9),
    ("bid", 102, 0.9),
    ("ltp", float("nan"), 0.9),
    ("as_of", (NOW - timedelta(seconds=10, microseconds=1)).isoformat(), 0.9),
    ("as_of", (NOW + timedelta(microseconds=1)).isoformat(), 0.9),
    ("as_of", "2030-01-08T04:30:00", 0.9),
])
def test_ineligible_quote_prevents_directional_rank_with_single_survivor(field, value, coverage):
    rows = chain()
    rows[3]["ce"][field] = value
    result = evaluate(rows)
    assert result["coverage"] == coverage
    assert result["no_trade"] is True
    assert result["best_ce"]["label"] == "WATCH_ONLY"
    assert result["best_pe"]["label"] == "WATCH_ONLY"


def test_age_and_spread_boundary_are_inclusive():
    rows = chain()
    rows[3]["ce"].update(bid=97.5, ask=102.5, as_of=(NOW - timedelta(seconds=10)).isoformat())
    rows[4]["ce"].update(bid=97.5, ask=102.5)
    assert evaluate(rows)["best_ce"]["strike"] == 105


def test_equal_scores_break_ties_by_lower_spread_then_ascending_strike():
    rows = chain()
    lower, higher, further = rows[1], rows[3], rows[4]
    config = RankingConfig(otm_only=False, min_score=50)
    result = evaluate([higher, lower], config=config)
    assert result["best_ce"]["score"] == 50
    assert result["best_ce"]["strike"] == 95

    # Higher and lower both score 60. The spread advantage offsets volume and OI.
    higher["ce"].update(bid=99.5, ask=100.5, volume=100, oi=200)
    lower["ce"].update(bid=98.5, ask=101.5, volume=300, oi=300)
    further["ce"].update(volume=200, oi=100)
    result = evaluate([lower, higher, further], config=config)
    assert result["best_ce"]["score"] == 60
    assert result["best_ce"]["strike"] == 105


def test_percentile_averages_tied_ranks():
    assert _percentile([1, 3, 1, 8, 8]) == [12.5, 50, 12.5, 87.5, 87.5]
    assert _percentile([9]) == [50]
