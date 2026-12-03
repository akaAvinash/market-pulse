import json
from dataclasses import dataclass
from datetime import date
from threading import Lock
from types import MappingProxyType
from typing import Annotated, Literal, Mapping
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator
from starlette.exceptions import HTTPException

from .provider import MarketDataProvider, SyntheticProvider
from .ranking import rank
from .regime import classify_regime

Underlying = Literal["NIFTY", "BANKNIFTY"]
UNDERLYINGS: tuple[Underlying, ...] = ("NIFTY", "BANKNIFTY")
NO_STORE = {"Cache-Control": "no-store"}


def parse_expiry(value: str) -> date:
    expiry = date.fromisoformat(value)
    if expiry.isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return expiry


ExpiryDate = Annotated[date, BeforeValidator(parse_expiry)]


class ProviderUnavailable(Exception):
    """The replay generation could not be loaded."""


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: Literal["1.0"] = "1.0"
    mode: Literal["MOCK"] = "MOCK"


class Expiries(BaseModel):
    underlying: Underlying
    expiries: tuple[date, ...]
    as_of: str
    source: Literal["synthetic"] = "synthetic"
    mode: Literal["MOCK"] = "MOCK"


@dataclass(frozen=True)
class Replay:
    as_of: str
    expiries: Mapping[Underlying, tuple[date, ...]]
    snapshots: Mapping[tuple[Underlying, date], bytes]


class ReplayCache:
    """Publish a complete, immutable replay generation per backend session."""

    def __init__(self, provider: MarketDataProvider):
        self.provider = provider
        self.session_id = str(uuid4())
        self.replay: Replay | None = None
        self.lock = Lock()

    def get(self) -> Replay:
        with self.lock:
            if self.replay is None:
                self.replay = self.build()
            return self.replay

    def build(self) -> Replay:
        as_of = self.provider.as_of
        expiries = {}
        snapshots = {}
        for underlying in UNDERLYINGS:
            expiry_dates = tuple(sorted({expiry for expiry in self.provider.expiries(underlying)
                                         if expiry >= as_of.date()}))
            expiries[underlying] = expiry_dates
            bars_5m = self.provider.candles(underlying, 5)
            bars_15m = self.provider.candles(underlying, 15)
            for expiry in expiry_dates:
                snapshot = self.provider.snapshot(underlying, expiry)
                regime = classify_regime(
                    bars_5m, bars_15m, as_of=as_of, session=snapshot["market_session"],
                    session_open=self.provider.session_open,
                )
                ranking = rank(snapshot["chain"], spot=snapshot["spot"], expiry=expiry,
                               regime=regime["state"], as_of=as_of,
                               market_session=snapshot["market_session"], simulated=True)
                empty = not snapshot["chain"] or all(
                    row["ce"] is None and row["pe"] is None for row in snapshot["chain"]
                )
                if empty:
                    snapshot = {**snapshot, "chain": [], "atm_strike": None}
                snapshots[underlying, expiry] = json.dumps(
                    {**snapshot, **ranking, "mode": "UNAVAILABLE" if empty else "MOCK",
                     "regime": regime, "session_id": self.session_id, "sequence": 1},
                    allow_nan=False,
                ).encode()
        return Replay(as_of.isoformat(), MappingProxyType(expiries), MappingProxyType(snapshots))


def error(status: int, code: str, message: str, *, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "retryable": retryable}},
        status_code=status, headers=NO_STORE,
    )


def create_app(provider: MarketDataProvider | None = None) -> FastAPI:
    app = FastAPI(title="Market Pulse", version="1.0", docs_url=None,
                  redoc_url=None, openapi_url=None)
    cache = ReplayCache(provider if provider is not None else SyntheticProvider())

    @app.exception_handler(RequestValidationError)
    async def invalid_query(_request: Request, _exc: RequestValidationError):
        return error(400, "INVALID_QUERY", "Specify a supported underlying and an ISO expiry date.")

    @app.exception_handler(HTTPException)
    async def invalid_route(_request: Request, exc: HTTPException):
        return error(exc.status_code, "HTTP_ERROR", "The requested operation is unavailable.")

    @app.get("/api/v1/health")
    def health(response: Response) -> Health:
        response.headers.update(NO_STORE)
        return Health()

    @app.get("/api/v1/expiries")
    def expiries(underlying: Underlying, response: Response) -> Expiries:
        replay = load_replay()
        response.headers.update(NO_STORE)
        return Expiries(underlying=underlying, expiries=replay.expiries[underlying],
                        as_of=replay.as_of)

    def load_replay() -> Replay:
        try:
            return cache.get()
        except Exception as exc:
            raise ProviderUnavailable from exc

    @app.exception_handler(ProviderUnavailable)
    async def provider_unavailable(_request: Request, _exc: Exception):
        return error(503, "PROVIDER_UNAVAILABLE", "Synthetic feed temporarily unavailable.",
                     retryable=True)

    @app.get("/api/v1/snapshot", response_model=None)
    def snapshot(underlying: Underlying, expiry: ExpiryDate | None = None) -> Response:
        replay = load_replay()
        if expiry is not None and expiry not in replay.expiries[underlying]:
            return error(404, "UNKNOWN_EXPIRY", "The expiry is unavailable for this index.")
        if not replay.expiries[underlying]:
            return error(503, "PROVIDER_UNAVAILABLE", "No usable expiry is available.",
                         retryable=True)
        selected = expiry if expiry is not None else replay.expiries[underlying][0]
        return Response(replay.snapshots[underlying, selected], media_type="application/json",
                        headers=NO_STORE)

    return app
