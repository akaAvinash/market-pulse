"""Background Kite refresh and read-only snapshots for the loopback API."""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from random import uniform
from threading import Event, Lock, Thread
from uuid import uuid4

from .kite import (IST, SPOT_KEYS, KiteClient, KiteError, MarketRead, exchange_time,
                   normalize_market, normalize_option, prices, read_market)
from .ranking import rank
from .regime import OPENING_WARMUP, classify_regime

STALE_AFTER = timedelta(seconds=10)
UNKNOWN = {"state": "UNKNOWN", "strength": None, "reason": "Session or quote freshness unavailable"}


@dataclass(frozen=True)
class Sessions:
    """Only supplied, verified dates establish exchange state."""

    dates: dict[date, tuple[datetime, ...] | None]

    @classmethod
    def from_file(cls, path: Path | None):
        dates = {}
        if path is not None:
            entries = json.loads(path.read_text(encoding="utf-8"))
            for key, period in entries.items():
                day = date.fromisoformat(key)
                if period is None:
                    dates[day] = None
                    continue
                if not isinstance(period, list) or len(period) not in (2, 3):
                    raise ValueError("Expected session open, close and optional expiring-contract close.")
                times = tuple(datetime.fromisoformat(stamp) for stamp in period)
                start, end = times[:2]
                if (any(t.utcoffset() != IST.utcoffset(None) or t.date() != day for t in times)
                        or start >= end or len(times) == 3 and not start < times[2] <= end):
                    raise ValueError("Session periods must be ordered and use the dated IST offset.")
                dates[day] = times
        return cls(dates)

    def state(self, now: datetime, expiry: date | None = None):
        if now.date() not in self.dates:
            return "UNKNOWN", None
        period = self.dates[now.date()]
        if period is not None:
            close = period[2] if expiry == now.date() and len(period) == 3 else period[1]
            if period[0] <= now < close:
                return "OPEN", period[0]
        return "CLOSED", None


class LiveFeed:
    @classmethod
    def for_kite(cls, key, access_token, sessions):
        from .stream import QuoteStream
        return cls(KiteClient(key, access_token), sessions, stream=QuoteStream(key, access_token))

    def __init__(self, client: KiteClient, sessions: Sessions, *, now=lambda: datetime.now(IST), stream=None):
        self.client = client
        self.stream = stream
        self.scopes = {}
        self.spot_tokens = {}
        self.stream_cache = {}
        self.sessions = sessions
        self.now = now
        self.session_id = str(uuid4())
        self.lock = Lock()
        self.stop = Event()
        self.thread = Thread(target=self._run, name="kite-refresh")
        self.options = ()
        self.master_day = None
        self.master_as_of = None
        self.reload_master = False
        self.selected = {}
        self.snapshots = {}
        self.histories = {}
        self.previous_session = {}
        self.previous_oi = {}
        self.next_oi_attempt = {}
        self.sequence = 0
        self.failed = set()
        self.denied = False

    def start(self):
        if self.stream:
            self.stream.start()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.client.stop.set()
        self.thread.join()
        if self.stream:
            self.stream.close()
        self.client.close()

    def _run(self):
        delay = 1.0
        while not self.stop.is_set():
            try:
                complete = self.refresh()
            except KiteError as exc:
                self._mark_failure(exc)
                if not exc.retryable:
                    return
                complete = False
            if complete:
                delay = 1.0
                self.stop.wait(delay)
            else:
                self.stop.wait(delay + uniform(0, delay / 4))
                delay = min(delay * 2, 30.0)

    def _mark_failure(self, exc: KiteError, underlying: str | None = None):
        with self.lock:
            if not exc.retryable:
                self.denied = True
                self.snapshots.clear()
            self.failed.update(SPOT_KEYS if underlying is None else (underlying,))
            self.reload_master = self.reload_master or exc.reload_master

    def _dates(self, underlying: str, day: date):
        return tuple(sorted({option.expiry for option in self.options
                             if option.underlying == underlying and option.expiry >= day}))

    def expiries(self, underlying: str):
        now = self.now()
        day = now.date()
        with self.lock:
            if self.denied or self.master_day != day:
                return None
            state, _ = self.sessions.state(now, self.selected.get(underlying))
            snapshot = self.snapshots.get(underlying)
            if state == "CLOSED":
                mode = "CLOSED"
            elif snapshot is None or snapshot["mode"] == "UNAVAILABLE":
                mode = "UNAVAILABLE"
            else:
                age = now - datetime.fromisoformat(snapshot["as_of"])
                mode = ("LIVE" if state == "OPEN" and underlying not in self.failed
                        and snapshot["mode"] == "LIVE" and age <= STALE_AFTER else "STALE")
            return self.master_as_of, self._dates(underlying, day), mode

    def snapshot(self, underlying: str, requested: date | None):
        now = self.now()
        with self.lock:
            if self.denied or self.master_day != now.date():
                return 503, None
            dates = self._dates(underlying, now.date())
            if requested is not None and requested not in dates:
                return 404, None
            if not dates:
                return 503, None
            expiry = requested or dates[0]
            self.selected[underlying] = expiry
            snapshot = self.snapshots.get(underlying)
            if snapshot is None or snapshot["expiry"] != expiry.isoformat():
                return 503, None
            if self.stream:
                snapshot = self._stream_snapshot(underlying, expiry, snapshot, now)
            data = dict(snapshot)
            failed = underlying in self.failed
            if self.previous_oi:
                data["chain"] = self._with_oi_change(data["chain"], now.date())
        state, _ = self.sessions.state(now, expiry)
        as_of = datetime.fromisoformat(data["as_of"])
        data.update(rank(data["chain"], spot=data["spot"], expiry=expiry, regime=data["regime"],
                         as_of=now, market_session=state if data["mode"] == "LIVE" else "UNKNOWN"))
        if data["mode"] == "UNAVAILABLE":
            data["market_session"] = state
        elif failed or state == "UNKNOWN" or (state == "OPEN" and now - as_of > STALE_AFTER):
            self._suppress(data, "STALE", state, "Freshness or exchange session could not be verified")
        elif state == "CLOSED":
            self._suppress(data, "CLOSED", state, "Verified exchange session is closed")
        elif data["market_session"] != state:
            self._suppress(data, "STALE", state, "Waiting for a new quote after session transition")
        return 200, data

    @staticmethod
    def _suppress(data, mode, session, reason):
        data.update(mode=mode, market_session=session, regime=UNKNOWN,
                    best_ce=None, best_pe=None, no_trade=True,
                    warnings=[*data["warnings"], reason])

    def refresh(self) -> bool:
        now = self.now()
        if self.master_day != now.date() or self.reload_master:
            options = self.client.options(now.date())
            with self.lock:
                if self.master_day != now.date() or self.options != options:
                    self.snapshots.clear()
                    self.histories.clear()
                    self.previous_session.clear()
                    self.previous_oi.clear()
                    self.next_oi_attempt.clear()
                    self.scopes.clear()
                    self.spot_tokens.clear()
                    self.stream_cache.clear()
                    if self.stream:
                        self.stream.subscribe({})
                self.options = options
                self.master_day = now.date()
                self.master_as_of = self.now().isoformat()
                self.reload_master = False
        complete = True
        pending = []
        if self.stream:
            self._subscribe_scopes(now)
        for underlying in SPOT_KEYS:
            if self.stop.is_set():
                break
            with self.lock:
                dates = self._dates(underlying, now.date())
                if not dates:
                    continue
                expiry = self.selected.get(underlying)
                if expiry not in dates:
                    expiry = dates[0]
                    self.selected[underlying] = expiry
            try:
                market = read_market(self.client, self.options, underlying, expiry, now=self.now)
                pending.append((underlying, expiry, market))
            except ValueError:
                complete = False
                continue
            except KiteError as exc:
                self._mark_failure(exc, underlying)
                if not exc.retryable:
                    raise
                complete = False
                continue
        # Both subscriptions and initial snapshots are ready before any candle requests.
        for underlying, expiry, market in pending:
            snapshot = self._build(market, underlying, expiry)
            with self.lock:
                if self.selected[underlying] == expiry:
                    self.sequence += 1
                    self.snapshots[underlying] = {**snapshot, "sequence": self.sequence}
                    self.failed.discard(underlying)
        if self.stream:
            for underlying, expiry, market in pending:
                if not self.stop.is_set():
                    self._backfill_oi(underlying, market)
        return complete

    def _subscribe_scopes(self, now):
        with self.lock:
            selected = {}
            for name in SPOT_KEYS:
                dates = self._dates(name, now.date())
                if dates:
                    expiry = self.selected.get(name)
                    selected[name] = expiry if expiry in dates else dates[0]
                    self.selected[name] = selected[name]
            if (self.spot_tokens.keys() == SPOT_KEYS.keys() and
                    all(self.scopes.get(name) and self.scopes[name][0].expiry == expiry
                        for name, expiry in selected.items())):
                return
        # Discover spot tokens with a small request before waiting for any full-chain REST batch.
        seeds = self.client.quotes(SPOT_KEYS.values())
        received = self.now()
        with self.lock:
            for name, expiry in selected.items():
                if self.selected[name] != expiry:
                    continue
                options = tuple(o for o in self.options if o.underlying == name and o.expiry == expiry)
                self.scopes[name] = options
                market = normalize_market(options, seeds, received)
                self.spot_tokens.update(market.spot_tokens)
                if name not in self.snapshots or self.snapshots[name]["expiry"] != expiry.isoformat():
                    snapshot = self._build(market, name, expiry, cached_only=True)
                    self.sequence += 1
                    self.snapshots[name] = {**snapshot, "sequence": self.sequence}
            symbols = {token: SPOT_KEYS[name] for name, token in self.spot_tokens.items()}
            symbols.update({o.token: o.quote_key for scope in self.scopes.values() for o in scope})
            self.stream.subscribe(symbols)

    def _backfill_oi(self, underlying, market):
        now = market.received_at
        token = market.spot_tokens.get(underlying)
        spot = next(index["spot"] for index in market.indices if index["underlying"] == underlying)
        if not token or spot is None or now < self.next_oi_attempt.get(underlying, now):
            return
        try:
            if underlying not in self.previous_session:
                days = self.client.daily_records(token, now.date() - timedelta(days=15),
                                                 now.date() - timedelta(days=1))
                previous = max(days, default=None)
                if previous is None:
                    self.next_oi_attempt[underlying] = now + timedelta(minutes=5)
                    return
                self.previous_session[underlying] = previous
            previous = self.previous_session[underlying]
            pending = (opt for opt in self.scopes.get(underlying, ()) if opt.symbol not in self.previous_oi)
            option = min(pending, key=lambda opt: abs(opt.strike - spot), default=None)
            if option:
                records = self.client.daily_records(option.token, previous, previous, with_oi=True)
                with self.lock:
                    self.previous_oi[option.symbol] = records.get(previous)
        except KiteError:
            self.next_oi_attempt[underlying] = now + timedelta(minutes=1)

    def _with_oi_change(self, chain, day):
        def with_change(side):
            if not side or side["oi"] is None or exchange_time(side["as_of"]).date() != day:
                return side
            baseline = self.previous_oi.get(side["symbol"])
            return side if baseline is None else {**side, "oi_change": side["oi"] - baseline}

        return [{**row, "ce": with_change(row["ce"]), "pe": with_change(row["pe"])} for row in chain]

    def _stream_snapshot(self, underlying, expiry, base, now):
        revision, ticks = self.stream.latest()
        key = (base["sequence"], revision)
        cached = self.stream_cache.get(underlying)
        if cached and cached[0] == key:
            return cached[1]
        if not ticks:
            return base
        indices = []
        received = datetime.fromisoformat(base["received_at"])
        used = False
        for original in base["indices"]:
            index = dict(original)
            tick = ticks.get(self.spot_tokens.get(index["underlying"]))
            if tick and (not index["as_of"] or tick[0]["timestamp"] >= index["as_of"]):
                raw, arrived = tick
                spot, change, percent = prices(raw)
                index.update(spot=spot, change=change, pct_change=percent, as_of=raw["timestamp"])
                received = max(received, arrived)
                used = True
            indices.append(index)
        rows = {row["strike"]: dict(row) for row in base["chain"]}
        for option in self.scopes.get(underlying, ()):
            if option.expiry != expiry:
                continue
            row = rows.setdefault(option.strike, {"strike": option.strike, "ce": None, "pe": None})
            side = option.right.lower()
            tick = ticks.get(option.token)
            old = row[side]
            if tick and (not old or tick[0]["timestamp"] >= old["as_of"]):
                raw, arrived = tick
                row[side] = normalize_option(option, raw, arrived)
                received = max(received, arrived)
                used = True
        if not used:
            return base
        market = MarketRead(received, indices, [rows[strike] for strike in sorted(rows)], self.spot_tokens)
        result = self._build(market, underlying, expiry, cached_only=True, evaluate_at=now)
        self.sequence += 1
        result["sequence"] = self.sequence
        result["warnings"].append("Kite WebSocket price updates")
        self.stream_cache[underlying] = (key, result)
        return result

    def _history(self, underlying, token, quote_at):
        if token is None:
            return (), ()
        bucket = quote_at.replace(minute=quote_at.minute // 5 * 5, second=0, microsecond=0)
        key = token, bucket
        previous = self.histories.get(underlying)
        if previous and previous[0] == key:
            return previous[1]
        begin = quote_at - timedelta(days=10)
        bars = tuple(self.client.candles(token, minutes, begin, quote_at) for minutes in (5, 15))
        self.histories[underlying] = (key, bars)
        return bars

    def _build(self, market: MarketRead, underlying: str, expiry: date, *, cached_only=False, evaluate_at=None):
        now = evaluate_at or market.received_at
        state, opened_at = self.sessions.state(now, expiry)
        index = next(quote for quote in market.indices if quote["underlying"] == underlying)
        spot = index["spot"]
        quote_at = exchange_time(index["as_of"]) if spot is not None else None
        sides = [row[side] for row in market.chain for side in ("ce", "pe") if row[side]]
        side_times = [datetime.fromisoformat(side["as_of"]) for side in sides
                      if side["ltp"] is not None]
        newest_option = max(side_times, default=None)
        watermark = min(quote_at, newest_option) if quote_at and newest_option else (
            quote_at or newest_option or now
        )
        mode = "UNAVAILABLE"
        if newest_option and not quote_at:
            mode = "STALE" if state != "CLOSED" else "CLOSED"
        if quote_at and newest_option:
            if state == "CLOSED":
                mode = "CLOSED"
            elif state == "OPEN" and opened_at <= watermark <= now and now - watermark <= STALE_AFTER:
                mode = "LIVE"
            else:
                mode = "STALE"
        regime = UNKNOWN
        warnings = []
        if mode == "LIVE":
            try:
                if cached_only or quote_at - opened_at < OPENING_WARMUP:
                    history = self.histories.get(underlying)
                    bars_5m, bars_15m = history[1] if history else ((), ())
                else:
                    bars_5m, bars_15m = self._history(underlying, market.spot_tokens.get(underlying), quote_at)
                regime = classify_regime(bars_5m, bars_15m, as_of=quote_at, session=state,
                                         session_open=opened_at)
                index["sparkline"] = [bar.close for bar in bars_5m[-20:] if bar.end <= quote_at]
            except KiteError:
                warnings.append("Kite candle history is unavailable")
        rankings = rank(market.chain, spot=spot, expiry=expiry, regime=regime, as_of=now,
                        market_session=state if mode == "LIVE" else "UNKNOWN")
        if state == "UNKNOWN":
            warnings.append("Exchange session is unverified")
        elif mode == "STALE":
            warnings.append("Exchange quotes are stale")
        if mode == "UNAVAILABLE":
            warnings.append("Usable spot or option prices are unavailable")
        elif rankings["coverage"] < 1:
            warnings.append("Option quotes are incomplete or stale")
        chain = market.chain if mode != "UNAVAILABLE" else []
        atm = min((row["strike"] for row in chain), key=lambda strike: (abs(strike - spot), strike),
                  default=None) if spot is not None else None
        return {
            "api_version": "1.0", "session_id": self.session_id, "source": "kite",
            "mode": mode, "market_session": state, "underlying": underlying,
            "expiry": expiry.isoformat(), "as_of": watermark.isoformat(),
            "received_at": market.received_at.isoformat(), "indices": market.indices,
            "spot": spot, "atm_strike": atm, "chain": chain, "regime": regime,
            "warnings": warnings, **rankings,
        }
