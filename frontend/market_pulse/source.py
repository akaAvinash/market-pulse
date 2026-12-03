import json
from pathlib import Path
from typing import Literal, Protocol

Underlying = Literal["NIFTY", "BANKNIFTY"]
FIXTURE = Path(__file__).with_name("reference.mock.json")


class SnapshotSource(Protocol):
    def expiries(self, underlying: Underlying) -> tuple[str, ...]: ...
    def snapshot(self, underlying: Underlying, expiry: str | None) -> dict: ...


class FixtureSource:
    def __init__(self, path: Path = FIXTURE):
        self.data = json.loads(path.read_text(encoding="utf-8"))
        if self.data["mode"] != "MOCK":
            raise ValueError("The desktop demo requires a mock fixture.")

    def expiries(self, underlying: Underlying) -> tuple[str, ...]:
        return (self.data["expiry"],) if underlying == self.data["underlying"] else ()

    def snapshot(self, underlying: Underlying, expiry: str | None) -> dict:
        if expiry in self.expiries(underlying):
            return self.data

        index = next((quote for quote in self.data["indices"]
                      if quote["underlying"] == underlying), {})
        return {
            **self.data, "underlying": underlying, "expiry": None,
            "spot": index.get("spot"), "atm_strike": None, "coverage": 0,
            "regime": {"state": "UNKNOWN", "strength": None, "reason": "No mock chain"},
            "chain": [], "best_ce": None, "best_pe": None, "no_trade": True,
        }
