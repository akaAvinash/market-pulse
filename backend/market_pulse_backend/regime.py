"""Market regime rules for completed candles at a snapshot watermark."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean
from typing import Literal, TypedDict

PERIOD = 14


@dataclass(frozen=True)
class Bar:
    """A completed candle with an exchange timestamp for its end."""

    end: datetime
    high: float
    low: float
    close: float


class Regime(TypedDict):
    state: Literal["BULLISH", "BEARISH", "SIDEWAYS", "UNKNOWN"]
    strength: int | None
    reason: str


def _unknown(reason: str) -> Regime:
    return {"state": "UNKNOWN", "strength": None, "reason": reason}


def _completed(bars: Iterable[Bar], as_of: datetime) -> list[Bar]:
    completed = {}
    for bar in bars:
        if bar.end.utcoffset() is None:
            raise ValueError("Candle timestamps require a timezone")
        if bar.end > as_of:
            continue
        if bar.end in completed:
            raise ValueError("Duplicate candle end time")
        if not (
            all(isfinite(value) for value in (bar.high, bar.low, bar.close))
            and 0 < bar.low <= bar.close <= bar.high
        ):
            raise ValueError("Invalid candle prices")
        completed[bar.end] = bar
    return [completed[end] for end in sorted(completed)]


def _smooth(values: Sequence[float], seed_count: int, decay: float) -> list[float]:
    """Seed at the mean of the initial observations and apply the smoothing factor."""
    smoothed = [mean(values[:seed_count])]
    for value in values[seed_count:]:
        previous = smoothed[-1]
        smoothed.append(previous + decay * (value - previous))
    return smoothed


def _rsi(bars: Sequence[Bar]) -> float:
    changes = [current.close - previous.close for previous, current in zip(bars, bars[1:])]
    gains = _smooth([max(change, 0) for change in changes], PERIOD, 1 / PERIOD)[-1]
    losses = _smooth([max(-change, 0) for change in changes], PERIOD, 1 / PERIOD)[-1]
    if not losses:
        return 100 if gains else 50
    return 100 - 100 / (1 + gains / losses)


def _adx(bars: Sequence[Bar]) -> float:
    true_ranges, positive_dm, negative_dm = [], [], []
    for previous, current in zip(bars, bars[1:]):
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        ))
        up = current.high - previous.high
        down = previous.low - current.low
        positive_dm.append(up if up > max(down, 0) else 0)
        negative_dm.append(down if down > max(up, 0) else 0)

    ranges = _smooth(true_ranges, PERIOD, 1 / PERIOD)
    positive = _smooth(positive_dm, PERIOD, 1 / PERIOD)
    negative = _smooth(negative_dm, PERIOD, 1 / PERIOD)
    dx = []
    for atr, up, down in zip(ranges, positive, negative, strict=True):
        pos_di, neg_di = (100 * up / atr, 100 * down / atr) if atr else (0, 0)
        total = pos_di + neg_di
        dx.append(100 * abs(pos_di - neg_di) / total if total else 0)
    return _smooth(dx, PERIOD, 1 / PERIOD)[-1]


OPENING_WARMUP = timedelta(minutes=30)


def classify_regime(
    bars_5m: Iterable[Bar],
    bars_15m: Iterable[Bar],
    *,
    as_of: datetime,
    session: str,
    session_open: datetime | None,
    warmup: timedelta = OPENING_WARMUP,
    stale_after: timedelta = timedelta(minutes=5),
) -> Regime:
    """Classify using only candles whose end is at or before the watermark.

    The freshness allowance is one candle interval plus stale_after. History
    may include prior sessions if both series also have a fresh candle.
    """
    if session != "OPEN":
        return _unknown("Market session is not open")
    if (
        session_open is None
        or session_open.utcoffset() is None
        or as_of.utcoffset() is None
        or as_of < session_open
    ):
        return _unknown("Session open time is unavailable at the snapshot watermark")
    if as_of - session_open < warmup:
        return _unknown("WARMUP: waiting for the opening observation period")

    try:
        short_bars = _completed(bars_5m, as_of)
        long_bars = _completed(bars_15m, as_of)
    except ValueError as error:
        return _unknown(str(error))
    if len(short_bars) < 50 or len(long_bars) < 20:
        return _unknown("Insufficient completed 5m or 15m candles")
    for bars, minutes in ((short_bars, 5), (long_bars, 15)):
        if (
            bars[-1].end <= session_open
            or as_of - bars[-1].end > timedelta(minutes=minutes) + stale_after
        ):
            return _unknown(f"Stale {minutes}m candles")

    short_closes = [bar.close for bar in short_bars]
    fast = _smooth(short_closes, 20, 2 / 21)[-1]
    slow = _smooth(short_closes, 50, 2 / 51)[-1]
    rsi = _rsi(short_bars)
    adx = _adx(short_bars)

    # Seed from the first completed close to make a three-point EMA slope
    # available as soon as the 20-candle history requirement is met.
    closes = [bar.close for bar in long_bars]
    confirmation = _smooth(closes, 1, 2 / 21)
    slope = confirmation[-1] - confirmation[-3]

    bullish = sum((fast > slow, rsi >= 55, adx >= 20, slope > 0))
    bearish = sum((fast < slow, rsi <= 45, adx >= 20, slope < 0))
    strength = 25 * max(bullish, bearish)
    if bullish == 4:
        return {"state": "BULLISH", "strength": strength, "reason": "All bullish regime rules agree"}
    if bearish == 4:
        return {"state": "BEARISH", "strength": strength, "reason": "All bearish regime rules agree"}
    return {"state": "SIDEWAYS", "strength": strength, "reason": "Directional regime rules disagree"}
