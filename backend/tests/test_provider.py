from datetime import date, timedelta
from decimal import Decimal

import pytest

from market_pulse_backend.provider import SyntheticProvider


@pytest.mark.parametrize("underlying", ("NIFTY", "BANKNIFTY"))
def test_replay_has_distinct_valid_instruments_for_each_expiry(underlying):
    provider = SyntheticProvider()
    expiries = provider.expiries(underlying)
    assert len(expiries) >= 2
    assert tuple(sorted(set(expiries))) == expiries
    assert all(expiry >= provider.as_of.date() for expiry in expiries)
    symbols = set()
    prices = []
    for expiry in expiries:
        snapshot = provider.snapshot(underlying, expiry)
        assert snapshot == provider.snapshot(underlying, expiry) == (
            SyntheticProvider().snapshot(underlying, expiry)
        )
        assert snapshot["mode"] == "MOCK"
        assert snapshot["expiry"] == expiry.isoformat()
        assert {index["underlying"] for index in snapshot["indices"]} == {"NIFTY", "BANKNIFTY"}
        strikes = [row["strike"] for row in snapshot["chain"]]
        assert strikes == sorted(set(strikes))
        assert snapshot["atm_strike"] == min(
            strikes, key=lambda strike: (abs(strike - snapshot["spot"]), strike)
        )
        for row in snapshot["chain"]:
            for right in ("ce", "pe"):
                quote = row[right]
                assert quote["symbol"] == (
                    f"DEMO-{underlying}-{expiry:%Y%m%d}-{row['strike']}-{right.upper()}"
                )
                assert quote["symbol"] not in symbols
                symbols.add(quote["symbol"])
                assert quote["lot_size"] > 0
                assert quote["as_of"] == provider.as_of.isoformat()
                assert quote["bid"] <= quote["ltp"] <= quote["ask"]
                assert Decimal(str(quote["ltp"])) % Decimal(str(quote["tick_size"])) == 0
        prices.append(next(row["ce"]["ltp"] for row in snapshot["chain"]
                           if row["strike"] == snapshot["atm_strike"]))
    assert len(set(prices)) == len(prices)


def test_snapshots_return_independent_quote_objects():
    provider = SyntheticProvider()
    expiry = provider.expiries("NIFTY")[0]
    expected = provider.snapshot("NIFTY", expiry)
    result = provider.snapshot("NIFTY", expiry)
    result["chain"][0]["ce"]["ltp"] = None
    result["indices"][0]["sparkline"].clear()
    result["warnings"].clear()
    assert provider.snapshot("NIFTY", expiry) == expected


def test_provider_rejects_unknown_instruments():
    provider = SyntheticProvider()
    with pytest.raises(KeyError):
        provider.expiries("UNKNOWN")
    with pytest.raises(ValueError, match="Unsupported"):
        provider.snapshot("NIFTY", date(2030, 1, 1))


@pytest.mark.parametrize("underlying", ("NIFTY", "BANKNIFTY"))
def test_confirmation_bars_aggregate_completed_5_minute_bars(underlying):
    provider = SyntheticProvider()
    fast = provider.candles(underlying, 5)
    slow = provider.candles(underlying, 15)
    assert len(fast) >= 50 and len(slow) >= 20
    assert fast[-1].end == slow[-1].end == provider.as_of
    assert provider.as_of - provider.session_open == timedelta(minutes=45)
    for bar, group in zip(slow, zip(fast[::3], fast[1::3], fast[2::3], strict=True), strict=True):
        assert group[2].end - group[0].end == timedelta(minutes=10)
        assert bar.end == group[2].end
        assert bar.close == group[2].close
        assert bar.high == max(base.high for base in group)
        assert bar.low == min(base.low for base in group)
    with pytest.raises(ValueError, match="interval"):
        provider.candles(underlying, 10)
