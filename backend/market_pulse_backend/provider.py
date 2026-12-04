"""Deterministic, in-memory replay for the M1 service."""

from copy import deepcopy
from datetime import date, datetime, timedelta
import json
import sys
from pathlib import Path
from typing import Protocol

from .regime import Bar


_REPLAY_FIXTURE = (
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    / "contracts" / "fixtures" / "snapshot.mock.json"
)


class MarketDataProvider(Protocol):
    """Data needed to build the current backend snapshot."""

    @property
    def as_of(self) -> datetime: ...

    @property
    def session_open(self) -> datetime: ...

    def expiries(self, underlying: str) -> tuple[date, ...]: ...

    def snapshot(self, underlying: str, expiry: date) -> dict: ...

    def candles(self, underlying: str, minutes: int) -> tuple[Bar, ...]: ...


class SyntheticProvider:
    """Replay the shared NIFTY fixture and generate additional demo contracts."""

    def __init__(self) -> None:
        fixture = json.loads(_REPLAY_FIXTURE.read_text(encoding="utf-8"))
        self._as_of = datetime.fromisoformat(fixture["as_of"])
        self._session_open = self._as_of - timedelta(minutes=45)
        self._reference_expiry = date.fromisoformat(fixture["expiry"])
        self._reference_chain = fixture["chain"]
        self._indices = {quote["underlying"]: quote for quote in fixture["indices"]}
        self._warnings = fixture["warnings"]
        self._expiry_dates = {
            "NIFTY": (self._reference_expiry, self._reference_expiry + timedelta(days=7)),
            "BANKNIFTY": (
                self._reference_expiry + timedelta(days=16),
                self._reference_expiry + timedelta(days=44),
            ),
        }

    @property
    def as_of(self) -> datetime:
        return self._as_of

    @property
    def session_open(self) -> datetime:
        return self._session_open

    def expiries(self, underlying: str) -> tuple[date, ...]:
        return self._expiry_dates[underlying]

    def snapshot(self, underlying: str, expiry: date) -> dict:
        if expiry not in self.expiries(underlying):
            raise ValueError("Unsupported synthetic expiry")

        spot = self._indices[underlying]["spot"]
        if underlying == "NIFTY" and expiry == self._reference_expiry:
            chain = deepcopy(self._reference_chain)
        else:
            chain = self._generate_chain(underlying, expiry, spot)
        timestamp = self.as_of.isoformat()
        return {
            "api_version": "1.0",
            "source": "synthetic",
            "mode": "MOCK",
            "market_session": "OPEN",
            "as_of": timestamp,
            "received_at": timestamp,
            "underlying": underlying,
            "expiry": expiry.isoformat(),
            "indices": deepcopy(list(self._indices.values())),
            "spot": spot,
            "atm_strike": min(
                (row["strike"] for row in chain), key=lambda strike: (abs(strike - spot), strike)
            ),
            "chain": chain,
            "warnings": list(self._warnings),
        }

    def _generate_chain(self, underlying: str, expiry: date, spot: float) -> list[dict]:
        # These strike intervals and lot sizes only apply to the mock instruments.
        strike_interval, lot_size = (50, 50) if underlying == "NIFTY" else (100, 30)
        first_strike = (int(spot) // strike_interval - 4) * strike_interval
        days_to_expiry = (expiry - self.as_of.date()).days
        return [
            {
                "strike": strike,
                "ce": self._quote(underlying, expiry, strike, "CE", spot, lot_size, days_to_expiry),
                "pe": self._quote(underlying, expiry, strike, "PE", spot, lot_size, days_to_expiry),
            }
            for strike in range(first_strike, first_strike + 9 * strike_interval, strike_interval)
        ]

    def _quote(
        self,
        underlying: str,
        expiry: date,
        strike: int,
        right: str,
        spot: float,
        lot_size: int,
        days_to_expiry: int,
    ) -> dict:
        distance = spot - strike
        intrinsic = max(0, distance if right == "CE" else -distance)
        time_value = (70 + days_to_expiry * 2) / (1 + abs(distance) / 120)
        ticks = round((intrinsic + time_value) * 20)
        spread_ticks = min(5, 1 + int(abs(distance) // 100))
        return {
            "symbol": f"DEMO-{underlying}-{expiry:%Y%m%d}-{strike}-{right}",
            "lot_size": lot_size,
            "tick_size": 0.05,
            "ltp": ticks / 20,
            "oi": max(100, 236_000 - int(abs(distance) * 130)),
            "oi_change": 4_200 - int(abs(distance) * 11),
            "volume": max(1, 16_000 - int(abs(distance) * 29)),
            "pct_change": round((1 if right == "CE" else -1) * (2.5 + abs(distance) / 100), 2),
            "bid": (ticks - spread_ticks) / 20,
            "ask": (ticks + spread_ticks) / 20,
            "as_of": self.as_of.isoformat(),
        }

    def candles(self, underlying: str, minutes: int) -> tuple[Bar, ...]:
        if minutes not in (5, 15):
            raise ValueError("Synthetic candle interval must be 5 or 15 minutes")

        index = self._indices[underlying]
        interval = timedelta(minutes=5)
        previous_close = index["spot"] - index["change"]
        previous_open = self.session_open - timedelta(days=1)
        # 75 prior-session bars and nine current bars give both intervals enough
        # history without windows crossing the overnight gap.
        bars = (
            *self._session_bars(previous_open, interval, 75, previous_close - index["change"],
                                previous_close),
            *self._session_bars(self.session_open, interval, 9, previous_close, index["spot"]),
        )
        if minutes == 5:
            return bars

        return tuple(
            Bar(
                end=bars[i + 2].end,
                high=max(bar.high for bar in bars[i:i + 3]),
                low=min(bar.low for bar in bars[i:i + 3]),
                close=bars[i + 2].close,
            )
            for i in range(0, len(bars), 3)
        )

    @staticmethod
    def _session_bars(
        start: datetime, interval: timedelta, count: int, first: float, last: float
    ) -> tuple[Bar, ...]:
        close = first
        pad = max(0.1, abs(last - first) / count / 3)
        bars = []
        for step in range(1, count + 1):
            previous = close
            close = first + (last - first) * step / count if step < count else last
            bars.append(Bar(
                end=start + interval * step,
                high=max(previous, close) + pad,
                low=min(previous, close) - pad,
                close=close,
            ))
        return tuple(bars)
