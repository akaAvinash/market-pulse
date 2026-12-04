"""Asynchronous loopback polling for the desktop widgets."""

import json
import os
import sys
from time import monotonic

from PySide6.QtCore import QObject, QTimer, QUrl, QUrlQuery
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest


class LoopbackFeed(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.manager = QNetworkAccessManager(self)
        self.manager.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.poll)
        self.reply = None
        self.base_url = None
        self.key = None
        self.generation = 0
        self.sequence = -1
        self.session = None
        self.last = None
        self.scope = None
        self.center = True
        self.next_expiry_check = 0
        window.feed_requested.connect(self.selection_changed)

    def connect_to(self, base_url, key):
        self.disconnect()
        self.base_url, self.key = base_url, key
        self.window.set_expiries(())
        self.window.clear_snapshot("Connecting to local backend")
        self.timer.start()
        self.poll()

    def disconnect(self):
        self.timer.stop()
        self.base_url = None
        self.last = None
        self.session = None
        self.sequence = -1
        self.scope = None
        self.cancel()

    def cancel(self):
        self.generation += 1
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()

    def selection_changed(self, center):
        if center:
            self.cancel()
            self.center = True
            self.scope = None
            self.last = None
            self.sequence = -1
            self.window.clear_snapshot("Loading option chain")
        self.poll()

    def poll(self):
        if self.base_url is None or self.reply is not None:
            return
        underlying = self.window.index.currentData()
        expiry = self.window.expiry.currentData()
        if expiry and self.scope == (underlying, expiry) and monotonic() < self.next_expiry_check:
            self._request("snapshot", {"underlying": underlying, "expiry": expiry}, self._on_snapshot)
            return
        self._request("expiries", {"underlying": underlying}, self._on_expiries)

    def _request(self, endpoint, params, on_result):
        url = QUrl(f"{self.base_url}/api/v1/{endpoint}")
        query = QUrlQuery()
        for key, value in params.items():
            query.addQueryItem(key, value)
        url.setQuery(query)
        request = QNetworkRequest(url)
        request.setRawHeader(b"X-Market-Pulse-Session", self.key.encode("ascii"))
        request.setTransferTimeout(1800)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        generation = self.generation
        reply = self.manager.get(request)
        self.reply = reply
        reply.finished.connect(lambda: self._finished(reply, generation, params, on_result))

    def _finished(self, reply, generation, params, on_result):
        try:
            if generation != self.generation or self.reply is not reply:
                return
            self.reply = None
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self._response_error(reply)
                return
            try:
                payload = json.loads(bytes(reply.readAll()))
                on_result(payload, params)
            except (KeyError, TypeError, ValueError):
                self._unavailable("Invalid local backend response")
        finally:
            reply.deleteLater()

    def _response_error(self, reply):
        if "--smoke-test" in sys.argv and os.getenv("MARKET_PULSE_SMOKE_LOG"):
            print("Loopback smoke response:", reply.error().name)
        try:
            payload = json.loads(bytes(reply.readAll()))
            details = payload.get("error", {})
            denied = (details.get("code") == "PROVIDER_UNAVAILABLE"
                      and details.get("retryable") is False)
        except (ValueError, AttributeError):
            denied = False
        if denied:
            self.last = None
            self._unavailable("Kite session unavailable. Open Kite Session to renew it.")
        else:
            self._unavailable("Waiting for local market data")

    def _unavailable(self, text):
        if self.last is None:
            self.window.clear_snapshot(text)
            return
        stale = {**self.last, "mode": "STALE", "best_ce": None, "best_pe": None,
                 "no_trade": True, "warnings": [text],
                 "regime": {"state": "UNKNOWN", "strength": None, "reason": text}}
        self.window.render_snapshot(stale)

    def _on_expiries(self, payload, params):
        underlying = params["underlying"]
        if payload["underlying"] != underlying:
            raise ValueError("Unexpected index")
        dates = payload["expiries"]
        self.next_expiry_check = monotonic() + 10
        selected = self.window.expiry.currentData()
        previous_dates = [self.window.expiry.itemData(i) for i in range(self.window.expiry.count())]
        if dates != previous_dates:
            self.window.set_expiries(dates, selected)
        expiry = self.window.expiry.currentData()
        if expiry is None:
            self.last = None
            self.window.clear_snapshot("No available expiries")
            return
        scope = (underlying, expiry)
        if self.scope != scope:
            self.last = None
            self.sequence = -1
            self.center = True
            self.scope = scope
        self._request("snapshot", {"underlying": underlying, "expiry": expiry}, self._on_snapshot)

    def _on_snapshot(self, payload, params):
        if (payload["underlying"], payload["expiry"]) != (params["underlying"], params["expiry"]):
            raise ValueError("Unexpected snapshot")
        session = payload["session_id"]
        sequence = payload["sequence"]
        if session == self.session and sequence < self.sequence:
            return
        self.session, self.sequence = session, sequence
        if payload == self.last and self.window.data == payload:
            return
        self.window.render_snapshot(payload, center=self.center)
        self.last = payload
        self.center = False
