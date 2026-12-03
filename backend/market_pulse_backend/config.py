import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 8765

    @classmethod
    def from_environment(cls) -> "Config":
        port = int(os.getenv("MARKET_PULSE_PORT", "8765"))
        if not 1 <= port <= 65535:
            raise ValueError("MARKET_PULSE_PORT must be between 1 and 65535.")
        if os.getenv("MARKET_PULSE_MODE", "MOCK") != "MOCK":
            raise ValueError("Only MOCK mode is supported by this backend milestone.")
        return cls(port=port)
