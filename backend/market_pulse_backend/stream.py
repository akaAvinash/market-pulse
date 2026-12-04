"""Kite full-mode quote stream. Only timestamped binary market packets enter the cache."""

import json
import logging
from datetime import datetime
from random import uniform
from struct import unpack_from
from threading import Event, Lock, Thread
from urllib.parse import urlencode

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from .kite import IST

# The handshake URL contains credentials. This logger never propagates websocket diagnostics.
_logger = logging.Logger("market_pulse.kite_socket", level=logging.CRITICAL + 1)
_logger.addHandler(logging.NullHandler())
_logger.propagate = False


def decode_frame(frame: bytes, received: datetime):
    if len(frame) < 2:
        return {}
    count = unpack_from(">H", frame)[0]
    offset = 2
    quotes = {}
    for _ in range(count):
        if offset + 2 > len(frame):
            return {}
        size = unpack_from(">H", frame, offset)[0]
        offset += 2
        end = offset + size
        if end > len(frame):
            return {}
        packet = memoryview(frame)[offset:end]
        offset = end
        if size not in (32, 184):
            continue
        token, price = unpack_from(">II", packet)
        index = size == 32
        stamp = unpack_from(">I", packet, 28 if index else 60)[0]
        if not (0 < stamp <= received.timestamp()) or not price:
            continue
        close = unpack_from(">I", packet, 20 if index else 40)[0]
        quote = {"instrument_token": token, "last_price": price / 100,
                 "ohlc": {"close": close / 100},
                 "timestamp": datetime.fromtimestamp(stamp, IST).isoformat()}
        if not index:
            bid_qty, bid = unpack_from(">II", packet, 64)
            ask_qty, ask = unpack_from(">II", packet, 124)
            quote.update(
                volume=unpack_from(">I", packet, 16)[0],
                oi=unpack_from(">I", packet, 48)[0],
                depth={"buy": [{"price": bid / 100}] if bid_qty else [],
                       "sell": [{"price": ask / 100}] if ask_qty else []},
            )
        if token not in quotes or quote["timestamp"] >= quotes[token]["timestamp"]:
            quotes[token] = quote
    return quotes if offset == len(frame) else {}


class QuoteStream:
    def __init__(self, key, access_token):
        self._url = "wss://ws.kite.trade/?" + urlencode({"api_key": key, "access_token": access_token})
        self._lock = Lock()
        self._stop = Event()
        self._symbols = {}
        self._quotes = {}
        self._revision = 0
        self._thread = Thread(target=self._run, name="kite-stream")

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()
        self._thread.join()

    def subscribe(self, symbols):
        with self._lock:
            if self._symbols == symbols:
                return
            self._quotes = {token: tick for token, tick in self._quotes.items()
                            if token in symbols and self._symbols.get(token) == symbols[token]}
            self._symbols = dict(symbols)
            self._revision += 1

    def latest(self):
        with self._lock:
            return self._revision, dict(self._quotes)

    def _run(self):
        delay = 1
        while not self._stop.is_set():
            with self._lock:
                desired = dict(self._symbols)
            if not desired or len(desired) > 3000:
                self._stop.wait(.25)
                continue
            try:
                with connect(self._url, proxy=None, logger=_logger, open_timeout=4,
                             close_timeout=1, compression=None) as ws:
                    subscribed = {}
                    while not self._stop.is_set():
                        with self._lock:
                            desired = dict(self._symbols)
                        if not desired or len(desired) > 3000:
                            break
                        removed = [t for t in subscribed if subscribed[t] != desired.get(t)]
                        added = [t for t in desired if desired[t] != subscribed.get(t)]
                        if removed:
                            ws.send(json.dumps({"a": "unsubscribe", "v": removed}))
                        if added:
                            ws.send(json.dumps({"a": "subscribe", "v": added}))
                            ws.send(json.dumps({"a": "mode", "v": ["full", added]}))
                        subscribed = desired
                        try:
                            frame = ws.recv(timeout=.25)
                        except TimeoutError:
                            continue
                        if not isinstance(frame, bytes):
                            continue
                        received = datetime.now(IST)
                        quotes = decode_frame(frame, received)
                        if quotes:
                            delay = 1
                            with self._lock:
                                for token, quote in quotes.items():
                                    identity = subscribed.get(token)
                                    if identity is None or self._symbols.get(token) != identity:
                                        continue
                                    prior = self._quotes.get(token)
                                    if prior is None or prior[0]["timestamp"] <= quote["timestamp"]:
                                        self._quotes[token] = (quote, received)
                                self._revision += 1
            except (OSError, WebSocketException, TimeoutError):
                pass
            # Preserve last exchange timestamps through reconnects. Readers age them normally.
            self._stop.wait(delay + uniform(0, delay / 4))
            delay = min(20, delay * 2)
