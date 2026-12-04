"""Background Kite refresh and read-only snapshots for the loopback API."""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from random import uniform
from threading import Event, Lock, Thread
from uuid import uuid4

from .kite import IST, SPOT_KEYS, KiteClient, KiteError, MarketRead, exchange_time, read_market
from .ranking import rank
from .regime import classify_regime

STALE_AFTER = timedelta(seconds=10)
UNKNOWN = {"state": "UNKNOWN", "strength": None, "reason": "Session or quote freshness unavailable"}


@dataclass(frozen=True)
class Sessions:
    """Only supplied, verified dates establish exchange state."""

    dates: dict[date, tuple[datetime, datetime] | None]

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
                start, end = (datetime.fromisoformat(stamp) for stamp in period)
                if (start.utcoffset() != IST.utcoffset(None)
                        or end.utcoffset() != IST.utcoffset(None)
                        or start.date() != day or end.date() != day or start >= end):
                    raise ValueError("Session periods must be ordered and use the dated IST offset.")
                dates[day] = (start, end)
        return cls(dates)

    def state(self, now: datetime):
        if now.date() not in self.dates:
            return "UNKNOWN", None
        period = self.dates[now.date()]
        if period is not None and period[0] <= now < period[1]:
            return "OPEN", period[0]
        return "CLOSED", None


class LiveFeed:
    def __init__(self, client: KiteClient, sessions: Sessions, *, now=lambda: datetime.now(IST)):
        self.client = client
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
        self.sequence = 0
        self.failed = set()
        self.denied = False

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.client.stop.set()
        self.thread.join()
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
            state, _ = self.sessions.state(now)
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
            data = dict(snapshot)
            failed = underlying in self.failed
        state, _ = self.sessions.state(now)
        as_of = datetime.fromisoformat(data["as_of"])
        for right in ("ce", "pe"):
            candidate = data[f"best_{right}"]
            if candidate:
                quote = next(row[right] for row in data["chain"]
                             if row["strike"] == candidate["strike"])
                if now - datetime.fromisoformat(quote["as_of"]) > STALE_AFTER:
                    data[f"best_{right}"] = None
        data["no_trade"] = all(
            candidate is None or candidate["label"] != "DIRECTIONAL"
            for candidate in (data["best_ce"], data["best_pe"])
        )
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
                self.options = options
                self.master_day = now.date()
                self.master_as_of = self.now().isoformat()
                self.reload_master = False
        complete = True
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
                snapshot = self._build(market, underlying, expiry)
            except ValueError:
                complete = False
                continue
            except KiteError as exc:
                self._mark_failure(exc, underlying)
                if not exc.retryable:
                    raise
                complete = False
                continue
            with self.lock:
                if self.selected[underlying] == expiry:
                    self.sequence += 1
                    self.snapshots[underlying] = {**snapshot, "sequence": self.sequence}
                    self.failed.discard(underlying)
        return complete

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

    def _build(self, market: MarketRead, underlying: str, expiry: date):
        now = market.received_at
        state, opened_at = self.sessions.state(now)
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
        if quote_at and newest_option:
            if state == "CLOSED":
                mode = "CLOSED"
            elif state == "OPEN" and now - watermark <= STALE_AFTER:
                mode = "LIVE"
            else:
                mode = "STALE"
        regime = UNKNOWN
        warnings = []
        if mode == "LIVE":
            try:
                bars_5m, bars_15m = self._history(underlying, market.spot_tokens.get(underlying), quote_at)
                regime = classify_regime(bars_5m, bars_15m, as_of=quote_at, session=state,
                                         session_open=opened_at)
                index["sparkline"] = [bar.close for bar in bars_5m[-20:] if bar.end <= quote_at]
            except KiteError as exc:
                if not exc.retryable:
                    raise
                warnings.append("Kite candle history is temporarily unavailable")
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
            "received_at": now.isoformat(), "indices": market.indices,
            "spot": spot, "atm_strike": atm, "chain": chain, "regime": regime,
            "warnings": warnings, **rankings,
        }
