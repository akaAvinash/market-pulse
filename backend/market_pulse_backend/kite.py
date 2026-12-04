"""Read-only Kite Connect v3 transport and market-data normalization."""

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from math import isfinite
import re
from threading import Event, Lock
from time import monotonic, sleep

import httpx

from .regime import Bar

KITE_URL = "https://api.kite.trade"
IST = timezone(timedelta(hours=5, minutes=30), "IST")
SPOT_KEYS = {"NIFTY": "NSE:NIFTY 50", "BANKNIFTY": "NSE:NIFTY BANK"}
OPTION_SYMBOL = re.compile(r"(BANKNIFTY|NIFTY)\d[A-Z0-9]*?(CE|PE)")
# Keep encoded quote URLs short even when option symbols are long.
QUOTE_BATCH_SIZE = 200


class KiteError(Exception):
    """Provider error with a public-safe message."""

    def __init__(self, message: str, *, retryable: bool, reload_master: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.reload_master = reload_master


@dataclass(frozen=True)
class Option:
    underlying: str
    expiry: date
    strike: float
    right: str
    symbol: str
    token: int
    lot_size: int
    tick_size: float

    @property
    def quote_key(self) -> str:
        return f"NFO:{self.symbol}"


def parse_options(body: str, as_of: date) -> tuple[Option, ...]:
    options = {}
    for row in csv.DictReader(StringIO(body)):
        if row.get("exchange") != "NFO" or row.get("segment") != "NFO-OPT":
            continue
        symbol = row.get("tradingsymbol") or ""
        identity = OPTION_SYMBOL.fullmatch(symbol)
        if not identity:
            continue
        underlying, right = identity.groups()
        if row.get("instrument_type") != right or row.get("name") not in ("", underlying):
            raise KiteError("Kite returned inconsistent option metadata.", retryable=False)
        try:
            expiry = date.fromisoformat(row["expiry"])
            if expiry < as_of:
                continue
            strike, tick_size = float(row["strike"]), float(row["tick_size"])
            lot_size, token = int(row["lot_size"]), int(row["instrument_token"])
            if not all(isfinite(value) and value > 0 for value in (strike, tick_size)):
                raise ValueError
            if lot_size < 1 or token < 1:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise KiteError("Kite returned invalid option metadata.", retryable=False) from None
        key = underlying, expiry, strike, right
        option = Option(*key, symbol, token, lot_size, tick_size)
        if key in options and options[key] != option:
            raise KiteError("Kite returned duplicate option identities.", retryable=False)
        options[key] = option
    if not options:
        raise KiteError("Kite returned no supported option instruments.", retryable=True)
    return tuple(options[key] for key in sorted(options))


def exchange_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if "T" not in value and " " not in value:
        return None
    return timestamp.replace(tzinfo=IST) if timestamp.tzinfo is None else timestamp.astimezone(IST)


def number(value: object, *, positive: bool = False) -> int | float | None:
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        return None
    return None if positive and value == 0 else value


def quantity(value: object) -> int | None:
    value = number(value)
    return int(value) if value is not None and int(value) == value else None


def book_price(depth: dict, side: str) -> float | None:
    entries = depth.get(side)
    if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
        return None
    return number(entries[0].get("price"), positive=True)


def prices(quote: dict) -> tuple[float | None, float | None, float | None]:
    ohlc = quote.get("ohlc")
    previous = number(ohlc.get("close"), positive=True) if isinstance(ohlc, dict) else None
    last = number(quote.get("last_price"), positive=True)
    if last is None or previous is None:
        return last, None, None
    return last, round(last - previous, 8), round((last - previous) / previous * 100, 8)


def normalize_option(option: Option, quote: object, received_at: datetime) -> dict | None:
    if not isinstance(quote, dict) or quote.get("instrument_token") != option.token:
        return None
    timestamp = exchange_time(quote.get("timestamp"))
    if timestamp is None or timestamp > received_at:
        return None
    ltp, _, pct_change = prices(quote)
    depth = quote.get("depth")
    depth = depth if isinstance(depth, dict) else {}
    return {
        "symbol": option.symbol,
        "lot_size": option.lot_size,
        "tick_size": option.tick_size,
        "ltp": ltp,
        "oi": quantity(quote.get("oi")),
        "oi_change": None,
        "volume": quantity(quote.get("volume")),
        "pct_change": pct_change,
        "bid": book_price(depth, "buy"),
        "ask": book_price(depth, "sell"),
        "as_of": timestamp.isoformat(),
    }


class KiteClient:
    """Use an owner-provisioned Kite v3 session for read-only market requests."""

    def __init__(self, api_key: str, access_token: str, *, transport=None,
                 clock=monotonic, pause=sleep):
        if not all(value and value.isascii() and value.isalnum()
                   for value in (api_key, access_token)):
            raise ValueError("Supply a valid Kite API key and access token.")
        self._clock = clock
        self._pause = pause
        self._next_request = 0.0
        self._gate = Lock()
        self.stop = Event()
        self._client = httpx.Client(
            base_url=KITE_URL,
            headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"},
            timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False,
            trust_env=False, transport=transport,
        )

    def close(self):
        self.stop.set()
        self._client.close()

    def _get(self, path: str, params=()) -> httpx.Response:
        with self._gate:
            delay = self._next_request - self._clock()
            if delay > 0:
                if self._pause is sleep:
                    self.stop.wait(delay)
                else:
                    self._pause(delay)
            if self.stop.is_set():
                raise KiteError("Kite refresh is stopping.", retryable=True)
            self._next_request = self._clock() + 1.0
            try:
                response = self._client.get(path, params=params)
            except httpx.HTTPError:
                raise KiteError("Kite market data could not be reached.", retryable=True,
                                reload_master=True) from None
            if response.status_code == 429:
                header = response.headers.get("Retry-After", "")
                retry_after = int(header) if header.isascii() and header.isdigit() and len(header) < 10 else 2
                self._next_request = max(self._next_request, self._clock() + retry_after)
        if response.status_code in (401, 403):
            raise KiteError("Kite authorization or market data entitlement is unavailable.",
                            retryable=False)
        if response.status_code != 200:
            raise KiteError("Kite market data request failed.",
                            retryable=response.status_code == 429 or response.status_code >= 500)
        return response

    def _data(self, path: str, params=()) -> dict:
        try:
            envelope = self._get(path, params).json()
        except ValueError:
            raise KiteError("Kite returned invalid JSON.", retryable=True) from None
        if not isinstance(envelope, dict) or envelope.get("status") != "success":
            raise KiteError("Kite did not return market data.", retryable=False)
        data = envelope.get("data")
        if not isinstance(data, dict):
            raise KiteError("Kite returned an invalid market-data object.", retryable=True)
        return data

    def options(self, as_of: date) -> tuple[Option, ...]:
        return parse_options(self._get("/instruments/NFO").text, as_of)

    def quotes(self, keys) -> dict:
        keys = tuple(dict.fromkeys(keys))
        quotes = {}
        for offset in range(0, len(keys), QUOTE_BATCH_SIZE):
            batch = keys[offset:offset + QUOTE_BATCH_SIZE]
            data = self._data("/quote", [("i", key) for key in batch])
            quotes.update({key: data[key] for key in batch if key in data})
        return quotes

    def candles(self, token: int, minutes: int, start: datetime, end: datetime) -> tuple[Bar, ...]:
        if type(token) is not int or token <= 0 or minutes not in (5, 15):
            raise ValueError("Use a valid instrument token and a 5- or 15-minute interval.")
        if start.utcoffset() is None or end.utcoffset() is None or end < start:
            raise ValueError("Supply an ordered, timezone-aware candle range.")
        params = {"from": start.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                  "to": end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")}
        data = self._data(f"/instruments/historical/{token}/{minutes}minute", params)
        records = data.get("candles")
        if not isinstance(records, list):
            raise KiteError("Kite returned invalid candle data.", retryable=True)
        bars = {}
        for record in records:
            if not isinstance(record, list) or len(record) < 5:
                continue
            opened_at = exchange_time(record[0])
            high, low, close = (number(value, positive=True) for value in record[2:5])
            if opened_at is None or None in (high, low, close) or not low <= close <= high:
                continue
            closed_at = opened_at + timedelta(minutes=minutes)
            if opened_at >= start and closed_at <= end:
                bar = Bar(closed_at, high, low, close)
                if closed_at in bars and bars[closed_at] != bar:
                    raise KiteError("Kite returned inconsistent candles.", retryable=True)
                bars[closed_at] = bar
        return tuple(bars[key] for key in sorted(bars))

    def daily_records(self, token: int, first: date, last: date, *, with_oi=False):
        data = self._data(f"/instruments/historical/{token}/day", {
            "from": f"{first} 00:00:00", "to": f"{last} 23:59:59", "oi": int(with_oi),
        })
        records = data.get("candles")
        if not isinstance(records, list):
            raise KiteError("Kite daily history is unavailable.", retryable=True)
        days = {}
        for row in records:
            if not isinstance(row, list) or len(row) < 6:
                continue
            stamp = exchange_time(row[0])
            if stamp and first <= stamp.date() <= last and number(row[4], positive=True):
                days[stamp.date()] = quantity(row[6]) if len(row) > 6 else None
        return days

@dataclass(frozen=True)
class MarketRead:
    """One batch-complete read for the live cache to publish."""

    received_at: datetime
    indices: list[dict]
    chain: list[dict]
    spot_tokens: dict[str, int]


def read_market(client: KiteClient, options: tuple[Option, ...], underlying: str,
                expiry: date, *, now=lambda: datetime.now(IST)) -> MarketRead:
    selected = [option for option in options
                if option.underlying == underlying and option.expiry == expiry]
    if not selected or expiry < now().astimezone(IST).date():
        raise ValueError("The selected instrument expiry is unavailable.")
    keys = [*SPOT_KEYS.values(), *(option.quote_key for option in selected)]
    quotes = client.quotes(keys)
    received_at = now().astimezone(IST)
    if expiry < received_at.date():
        raise ValueError("The selected instrument expiry is unavailable.")
    return normalize_market(selected, quotes, received_at)


def normalize_market(selected, quotes, received_at):
    indices = []
    spot_tokens = {}
    for name, key in SPOT_KEYS.items():
        raw = quotes.get(key)
        raw = raw if isinstance(raw, dict) else {}
        timestamp = exchange_time(raw.get("timestamp"))
        valid = timestamp is not None and timestamp <= received_at
        spot, change, percent = prices(raw) if valid else (None, None, None)
        token = quantity(raw.get("instrument_token"))
        if valid and token:
            spot_tokens[name] = token
        indices.append({
            "underlying": name, "spot": spot, "change": change, "pct_change": percent,
            "sparkline": [], "as_of": timestamp.isoformat() if valid else None,
        })
    rows = {}
    for option in selected:
        row = rows.setdefault(option.strike, {"strike": option.strike, "ce": None, "pe": None})
        row[option.right.lower()] = normalize_option(
            option, quotes.get(option.quote_key), received_at,
        )
    return MarketRead(received_at, indices, [rows[strike] for strike in sorted(rows)], spot_tokens)
