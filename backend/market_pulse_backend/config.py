import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 8765
    mode: str = "MOCK"
    key: str | None = field(default=None, repr=False)
    token: str | None = field(default=None, repr=False)
    session_file: Path | None = None

    @classmethod
    def from_environment(cls) -> "Config":
        port = int(os.getenv("MARKET_PULSE_PORT", "8765"))
        if not 1 <= port <= 65535:
            raise ValueError("MARKET_PULSE_PORT must be between 1 and 65535.")
        mode = os.getenv("MARKET_PULSE_MODE", "MOCK")
        if mode == "MOCK":
            return cls(port=port)
        if mode != "LIVE":
            raise ValueError("MARKET_PULSE_MODE must be MOCK or LIVE.")
        key = os.getenv("KITE_API_KEY")
        token = os.getenv("KITE_ACCESS_TOKEN")
        if not key or not token:
            raise ValueError("LIVE mode requires KITE_API_KEY and KITE_ACCESS_TOKEN.")
        sessions = os.getenv("MARKET_PULSE_SESSION_FILE")
        return cls(port=port, mode=mode, key=key, token=token,
                   session_file=Path(sessions) if sessions else None)
