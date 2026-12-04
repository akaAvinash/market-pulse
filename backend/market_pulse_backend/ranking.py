"""Coverage and same-side percentile ranking for one option expiry."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Mapping, Sequence


@dataclass(frozen=True)
class RankingConfig:
    stale_after: timedelta = timedelta(seconds=10)
    max_relative_spread: float = 0.05
    min_volume: int = 1
    min_coverage: float = 0.8
    min_score: float = 60
    otm_only: bool = True


@dataclass(frozen=True)
class _Quote:
    strike: float
    symbol: str
    spread: float
    volume: int
    oi: int


def _finite_number(value: object) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _quote(row: Mapping, side: str, as_of: datetime, stale_after: timedelta) -> _Quote | None:
    quote = row.get(side)
    strike = row.get("strike")
    if not isinstance(quote, Mapping) or not _finite_number(strike) or strike <= 0:
        return None
    bid, ask, ltp = (quote.get(key) for key in ("bid", "ask", "ltp"))
    if not all(_finite_number(value) and value > 0 for value in (bid, ask, ltp)):
        return None
    if ask < bid:
        return None
    volume, oi, lot = (quote.get(key) for key in ("volume", "oi", "lot_size"))
    if any(type(value) is not int or value < 0 for value in (volume, oi, lot)) or lot == 0:
        return None
    symbol, timestamp = quote.get("symbol"), quote.get("as_of")
    if not isinstance(symbol, str) or not symbol.strip() or not isinstance(timestamp, str):
        return None
    try:
        quote_time = datetime.fromisoformat(timestamp)
    except ValueError:
        return None
    if quote_time.utcoffset() is None or not timedelta(0) <= as_of - quote_time <= stale_after:
        return None
    spread = (ask - bid) / (bid / 2 + ask / 2)
    return _Quote(strike, symbol, spread, volume, oi)


def _percentile(values: Sequence[float]) -> list[float]:
    if len(values) == 1:
        return [50.0]
    ordered = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * len(values)
    first = 0
    while first < len(ordered):
        end = first + 1
        while end < len(ordered) and ordered[end][1] == ordered[first][1]:
            end += 1
        average = 100 * (first + end - 1) / (2 * (len(values) - 1))
        for i in range(first, end):
            ranks[ordered[i][0]] = average
        first = end
    return ranks


def _best(quotes: list[_Quote], *, spot: float, side: str, expiry: str,
          directional_side: str | None, config: RankingConfig, simulated: bool) -> dict | None:
    eligible = [
        quote for quote in quotes
        if quote.volume >= config.min_volume
        and quote.spread <= config.max_relative_spread
        and (not config.otm_only or (quote.strike > spot if side == "ce" else quote.strike < spot))
    ]
    if not eligible:
        return None
    components = (
        _percentile([-quote.spread for quote in eligible]),
        _percentile([quote.volume for quote in eligible]),
        _percentile([quote.oi for quote in eligible]),
        _percentile([-abs(quote.strike - spot) for quote in eligible]),
    )
    scores = [
        round(sum(rank * weight for rank, weight in zip(ranks, (35, 25, 20, 20))) / 100, 12)
        for ranks in zip(*components)
    ]
    quote, score = min(zip(eligible, scores), key=lambda pair: (-pair[1], pair[0].spread, pair[0].strike))
    directional = side == directional_side and score >= config.min_score
    reasons = [
        "Same-side percentile weights: 35% tight spread, 25% volume, 20% OI, 20% spot proximity",
        f"Relative spread {quote.spread:.2%}; volume {quote.volume}; OI {quote.oi}",
        "OTM strikes only" if config.otm_only else "All moneyness eligible",
    ]
    if simulated:
        reasons.insert(0, "Simulated research ranking")
    return {
        "strike": quote.strike,
        "right": side.upper(),
        "symbol": quote.symbol,
        "expiry": expiry,
        "score": score,
        "label": "DIRECTIONAL" if directional else "WATCH_ONLY",
        "reasons": reasons,
    }


def rank(chain: Sequence[Mapping], *, spot: float | None, expiry: str | date,
         regime: str | Mapping, as_of: datetime, market_session: str = "OPEN",
         simulated: bool = False, config: RankingConfig = RankingConfig()) -> dict:
    """Score one expiry's v1 rows at an aware snapshot timestamp.

    Coverage divides fresh usable quotes by the CE and PE slots across all listed
    strikes. The volume, spread, and moneyness filters apply after coverage.
    """
    if as_of.utcoffset() is None:
        raise ValueError("Ranking requires a timezone-aware snapshot timestamp.")

    applicable = {
        side: [quote for row in chain if (quote := _quote(row, side, as_of, config.stale_after))]
        for side in ("ce", "pe")
    }
    coverage = sum(map(len, applicable.values())) / (2 * len(chain)) if chain else 0.0
    result = {"coverage": coverage, "best_ce": None, "best_pe": None, "no_trade": True}
    state = regime.get("state") if isinstance(regime, Mapping) else regime
    directional_side = {"BULLISH": "ce", "BEARISH": "pe"}.get(state)
    if market_session != "OPEN" or not _finite_number(spot) or spot <= 0:
        return result
    if coverage < config.min_coverage:
        directional_side = None

    for side, quotes in applicable.items():
        result[f"best_{side}"] = _best(
            quotes, spot=spot, side=side, expiry=str(expiry),
            directional_side=directional_side, config=config, simulated=simulated,
        )
    result["no_trade"] = not any(
        candidate and candidate["label"] == "DIRECTIONAL"
        for candidate in (result["best_ce"], result["best_pe"])
    )
    return result
