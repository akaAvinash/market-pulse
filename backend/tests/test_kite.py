from datetime import date, datetime, timedelta

import httpx
import pytest

from market_pulse_backend.kite import (
    IST, KiteClient, KiteError, normalize_option, parse_options, read_market,
)

HEADER = "instrument_token,tradingsymbol,name,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange"
ROWS = [
    "71,NIFTY30JAN24850CE,NIFTY,2030-01-31,24850,0.05,50,CE,NFO-OPT,NFO",
    "72,NIFTY30JAN24850PE,,2030-01-31,24850,0.05,50,PE,NFO-OPT,NFO",
    "73,BANKNIFTY30JAN53200CE,BANKNIFTY,2030-01-31,53200,0.05,30,CE,NFO-OPT,NFO",
    "74,NIFTYNXT5030JAN5000CE,NIFTYNXT50,2030-01-31,5000,0.05,5,CE,NFO-OPT,NFO",
    "75,NIFTY29DEC24850CE,NIFTY,2029-12-31,24850,0.05,50,CE,NFO-OPT,NFO",
]
AS_OF = datetime(2030, 1, 8, 10, 0, tzinfo=IST)


def master(rows=ROWS):
    return "\n".join([HEADER, *rows])


def test_master_keeps_authoritative_metadata_and_filters_expired():
    options = parse_options(master(), AS_OF.date())
    assert {option.token for option in options} == {71, 72, 73}
    bank = next(option for option in options if option.underlying == "BANKNIFTY")
    assert (bank.expiry, bank.strike, bank.tick_size, bank.lot_size) == (
        date(2030, 1, 31), 53200, 0.05, 30,
    )


def test_master_rejects_conflicting_identity():
    with pytest.raises(KiteError, match="duplicate"):
        parse_options(master([ROWS[0], ROWS[0].replace("71,", "76,")]), AS_OF.date())


def quote(token, **overrides):
    return {
        "instrument_token": token, "timestamp": "2030-01-08 09:59:59",
        "last_price": 60, "volume": 100, "oi": 200, "ohlc": {"close": 50},
        "depth": {"buy": [{"price": 59}], "sell": [{"price": 61}]}, **overrides,
    }


def test_batch_read_retains_missing_side_and_does_not_invent_oi_change():
    responses = {
        "NSE:NIFTY 50": quote(1, last_price=24855),
        "NFO:NIFTY30JAN24850CE": quote(71),
    }
    asked = []

    def handler(request):
        assert request.method == "GET"
        assert request.headers["X-Kite-Version"] == "3"
        assert request.headers["Authorization"] == "token DemoKey:DemoToken"
        if request.url.path == "/instruments/NFO":
            return httpx.Response(200, text=master())
        asked.extend(request.url.params.get_list("i"))
        return httpx.Response(200, json={"status": "success", "data": responses})

    client = KiteClient("DemoKey", "DemoToken", transport=httpx.MockTransport(handler),
                        pause=lambda _: None)
    try:
        options = client.options(AS_OF.date())
        result = read_market(client, options, "NIFTY", date(2030, 1, 31), now=lambda: AS_OF)
    finally:
        client.close()
    assert set(asked) == {"NSE:NIFTY 50", "NSE:NIFTY BANK", "NFO:NIFTY30JAN24850CE",
                          "NFO:NIFTY30JAN24850PE"}
    assert result.indices[0]["spot"] == 24855
    assert result.indices[1]["spot"] is None
    assert result.chain[0]["pe"] is None
    ce = result.chain[0]["ce"]
    assert (ce["lot_size"], ce["pct_change"], ce["oi_change"]) == (50, 20, None)
    assert ce["as_of"].endswith("+05:30")


@pytest.mark.parametrize("bad_quote", [
    quote(99), quote(71, timestamp="2030-01-08 10:00:01"),
    quote(71, timestamp=None), quote(71, timestamp="2030-01-08"),
])
def test_normalization_rejects_unverifiable_quotes(bad_quote):
    option = next(option for option in parse_options(master(), AS_OF.date()) if option.token == 71)
    assert normalize_option(option, bad_quote, AS_OF) is None


def test_batch_sizes_and_rate_spacing():
    current = [0.0]
    counts = []

    def pause(seconds):
        current[0] += seconds

    def handler(request):
        counts.append((current[0], len(request.url.params.get_list("i"))))
        return httpx.Response(200, json={"status": "success", "data": {}})

    client = KiteClient("DemoKey", "DemoToken", transport=httpx.MockTransport(handler),
                        clock=lambda: current[0], pause=pause)
    try:
        client.quotes([f"NFO:DEMO{i}" for i in range(501)])
    finally:
        client.close()
    assert counts == [(0, 200), (1, 200), (2, 101)]


def test_entitlement_failure_discards_upstream_details():
    client = KiteClient("DemoKey", "DemoToken", transport=httpx.MockTransport(
        lambda _: httpx.Response(403, json={"message": "private upstream detail"}),
    ))
    try:
        with pytest.raises(KiteError, match="entitlement") as info:
            client.quotes(["NSE:NIFTY 50"])
        assert not info.value.retryable
        assert "private" not in str(info.value)
    finally:
        client.close()


def test_historical_uses_completed_candle_end_and_ist_window():
    def handler(request):
        assert request.url.path == "/instruments/historical/7/5minute"
        assert request.url.params["to"] == "2030-01-08 10:00:00"
        return httpx.Response(200, json={"status": "success", "data": {"candles": [
            ["2030-01-08T09:55:00+0530", 100, 103, 99, 102, 0],
            ["2030-01-08T10:00:00+0530", 102, 106, 101, 104, 0],
        ]}})

    client = KiteClient("DemoKey", "DemoToken", transport=httpx.MockTransport(handler))
    try:
        bars = client.candles(7, 5, AS_OF - timedelta(hours=1), AS_OF)
    finally:
        client.close()
    assert [(bar.end, bar.close) for bar in bars] == [(AS_OF, 102)]


def test_rate_limit_delays_next_request_without_exposing_body():
    current = [0.0]
    attempts = []

    def handler(_request):
        attempts.append(current[0])
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "4"},
                                  json={"message": "private upstream detail"})
        return httpx.Response(200, json={"status": "success", "data": {}})

    def pause(seconds):
        current[0] += seconds

    client = KiteClient("DemoKey", "DemoToken", transport=httpx.MockTransport(handler),
                        clock=lambda: current[0], pause=pause)
    try:
        with pytest.raises(KiteError, match="request failed") as info:
            client.quotes(["NSE:NIFTY 50"])
        assert info.value.retryable
        assert "private" not in str(info.value)
        assert client.quotes(["NSE:NIFTY 50"]) == {}
    finally:
        client.close()
    assert attempts == [0, 4]
