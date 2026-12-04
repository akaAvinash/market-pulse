"""Kite login token exchange and Windows credential storage."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

LOGIN_URL = "https://kite.zerodha.com/connect/login"
TOKEN_URL = "https://api.kite.trade/session/token"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,256}")
SERVICE = "Market Pulse"
ACCOUNT = "Kite Connect"


@dataclass(frozen=True)
class KiteSession:
    key: str = field(repr=False)
    secret: str = field(repr=False)
    access_token: str = field(default="", repr=False)

    def __post_init__(self):
        for value in (self.key, self.secret, self.access_token or "empty"):
            if not TOKEN_PATTERN.fullmatch(value):
                raise ValueError("Invalid Kite credential format.")


def login_url(key: str) -> str:
    if not TOKEN_PATTERN.fullmatch(key):
        raise ValueError("Enter a valid Kite API key.")
    return f"{LOGIN_URL}?{urlencode({'v': 3, 'api_key': key})}"


def callback_token(redirect: str) -> str:
    pasted = redirect.strip()
    if TOKEN_PATTERN.fullmatch(pasted):
        return pasted
    try:
        url = urlsplit(pasted)
        query = parse_qs(url.query, max_num_fields=24)
    except ValueError:
        raise ValueError("Paste the request token or successful Kite redirect URL.") from None
    tokens = query.get("request_token", ())
    if (url.scheme not in ("http", "https") or not url.hostname
            or query.get("status") != ["success"]
            or len(tokens) != 1 or not TOKEN_PATTERN.fullmatch(tokens[0])):
        raise ValueError("Paste the request token or successful Kite redirect URL.")
    return tokens[0]


def exchange(session: KiteSession, redirect: str, *, transport=None) -> KiteSession:
    request_token = callback_token(redirect)
    checksum = hashlib.sha256(f"{session.key}{request_token}{session.secret}".encode()).hexdigest()
    try:
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False,
                          transport=transport) as client:
            response = client.post(TOKEN_URL, headers={"X-Kite-Version": "3"}, data={
                "api_key": session.key, "request_token": request_token, "checksum": checksum,
            })
            response.raise_for_status()
            payload = response.json()
        token = payload["data"]["access_token"]
        if payload["status"] != "success" or not token:
            raise ValueError
        return KiteSession(session.key, session.secret, token)
    except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError):
        raise ValueError("Kite rejected the exchange. Sign in again and use a fresh redirect URL.") from None


def import_session(path: Path) -> KiteSession:
    text = path.read_text(encoding="utf-8-sig")

    def read(label, default=""):
        matches = re.findall(r"(?im)^[^\S\r\n]*" + label
                             + r"[ \t:=–—-]+([A-Za-z0-9_-]+)[ \t]*$", text)
        return matches[-1] if matches else default

    return KiteSession(read(r"(?:kite[ _-]*)?api[ _-]*key"),
                       read(r"(?:kite[ _-]*)?api[ _-]*secret"),
                       read(r"(?:kite[ _-]*)?access[ _-]*token"))


class WindowsVault:
    def __init__(self):
        from keyring.backends.Windows import WinVaultKeyring

        self.vault = WinVaultKeyring()

    def load(self) -> KiteSession | None:
        saved = self.vault.get_password(SERVICE, ACCOUNT)
        return KiteSession(**json.loads(saved)) if saved else None

    def save(self, session: KiteSession):
        self.vault.set_password(SERVICE, ACCOUNT, json.dumps({
            "key": session.key, "secret": session.secret, "access_token": session.access_token,
        }))
