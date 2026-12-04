from datetime import timedelta
from struct import pack, pack_into

from market_pulse_backend.kite import KiteError, SPOT_KEYS
from market_pulse_backend.live import Sessions
from market_pulse_backend.stream import decode_frame
from test_kite import AS_OF, quote
from test_live import KiteDouble


def packet(token, price, at, size):
    data = bytearray(size)
    pack_into(">II", data, 0, token, price)
    if size == 32:
        pack_into(">I", data, 20, 90000)
        pack_into(">I", data, 28, int(at.timestamp()))
    else:
        for offset, value in ((16, 23), (40, 8000), (48, 700), (60, int(at.timestamp())),
                              (64, 2), (68, 9900), (124, 8), (128, 10100)):
            pack_into(">I", data, offset, value)
    return pack(">H", size) + data


def test_full_frame_uses_exchange_clock_and_book_offsets():
    frame = pack(">H", 2) + packet(10, 100000, AS_OF, 32) + packet(71, 10000, AS_OF, 184)
    result = decode_frame(frame, AS_OF)
    assert result[10]["last_price"] == 1000
    assert result[10]["ohlc"]["close"] == 900
    option = result[71]
    assert option["timestamp"] == AS_OF.isoformat()
    assert (option["volume"], option["oi"], option["ohlc"]["close"]) == (23, 700, 80)
    assert option["depth"] == {"buy": [{"price": 99}], "sell": [{"price": 101}]}
    assert decode_frame(frame[:-2], AS_OF) == {}
    assert decode_frame(frame, AS_OF - timedelta(seconds=1)) == {}
    assert decode_frame(b"x", AS_OF) == {}


class StreamDouble:
    def __init__(self):
        self.ticks = {}
        self.symbols = {}

    def subscribe(self, symbols):
        self.symbols = symbols

    def latest(self):
        return len(self.ticks), self.ticks.copy()


def test_opening_ticks_for_both_indices_and_premiums_before_first_candle():
    upstream = KiteDouble()
    feed = upstream.feed()
    feed.stream = StreamDouble()
    opening = AS_OF.replace(hour=9, minute=15)
    feed.sessions = Sessions({opening.date(): (opening, opening + timedelta(hours=6))})
    upstream.now = opening
    try:
        assert feed.refresh()
        assert set(feed.stream.symbols) == {10, 11, 71, 72, 73}
        assert feed.snapshot("NIFTY", None)[1]["mode"] == "STALE"  # pre-open seed
        for token in feed.stream.symbols:
            at = opening.isoformat()
            feed.stream.ticks[token] = (quote(token, timestamp=at, last_price=token+100), opening)
        for name, token, option in (("NIFTY", 10, 71), ("BANKNIFTY", 11, 73)):
            status, data = feed.snapshot(name, None)
            assert status == 200 and data["mode"] == "LIVE"
            assert data["as_of"] == opening.isoformat()
            assert data["spot"] == token+100 and data["chain"][0]["ce"]["ltp"] == option+100
            assert data["regime"]["reason"].startswith("WARMUP")
            assert data["no_trade"] and data["best_ce"]["label"] == "WATCH_ONLY"
            assert data["best_pe"] is None
        upstream.now += timedelta(seconds=11)
        assert feed.snapshot("NIFTY", None)[1]["mode"] == "STALE"
    finally:
        feed.client.close()


def test_oi_uses_same_contract_previous_session_close_and_keeps_missing_null():
    upstream = KiteDouble()
    feed = upstream.feed()
    feed.stream = StreamDouble()
    yesterday = AS_OF.date() - timedelta(days=1)
    def daily(token, start, end, *, with_oi=False):
        if not with_oi:
            return {yesterday: None}
        assert start == end == yesterday
        return {yesterday: 25} if token == 71 else {}
    feed.client.daily_records = daily
    try:
        assert feed.refresh()
        row = feed.snapshot("NIFTY", None)[1]["chain"][0]
        assert row["ce"]["oi_change"] == row["ce"]["oi"] - 25
        assert row["pe"]["oi_change"] is None
    finally:
        feed.client.close()


def test_denied_candle_history_does_not_hide_prices():
    upstream = KiteDouble()
    feed = upstream.feed()
    def denied(*args):
        raise KiteError("Unavailable history", retryable=False)
    feed.client.candles = denied
    try:
        assert feed.refresh()
        for name in SPOT_KEYS:
            status, data = feed.snapshot(name, None)
            assert status == 200 and data["mode"] == "LIVE" and data["spot"] is not None
            assert data["regime"]["state"] == "UNKNOWN" and data["no_trade"]
    finally:
        feed.client.close()


def test_cached_ranking_drops_when_other_quotes_expire():
    upstream = KiteDouble()
    feed = upstream.feed()
    try:
        assert feed.refresh()
        base = feed.snapshots["NIFTY"]
        base["regime"] = {"state": "BULLISH", "strength": 90, "reason": "Synthetic test regime"}
        side = base["chain"][0]["pe"]
        side["as_of"] = (upstream.now - timedelta(seconds=9)).isoformat()
        upstream.now += timedelta(seconds=2)
        _, result = feed.snapshot("NIFTY", None)
        assert result["mode"] == "LIVE" and result["coverage"] == .5
        assert result["best_ce"] is result["best_pe"] is None and result["no_trade"]
    finally:
        feed.client.close()
