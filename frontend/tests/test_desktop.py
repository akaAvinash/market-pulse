import hashlib
from datetime import date, datetime
from urllib.parse import parse_qs
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import httpx
import pytest

from market_pulse_backend.live import Sessions
from market_pulse.__main__ import Window
from market_pulse.desktop import Desktop, SessionDialog, desktop_calendar
from market_pulse.kite_session import KiteSession, callback_token, exchange, import_session

CALLBACK = "https://local.example/kite/callback?status=success&request_token=demo123"


def test_bundled_calendar_handles_open_expiry_holiday_and_local_override(tmp_path):
    calendar = desktop_calendar()
    def state(stamp, expiry=None):
        return calendar.state(datetime.fromisoformat(stamp + "+05:30"), expiry)[0]
    assert state("2026-12-07T09:14:59") == "CLOSED"
    assert state("2026-12-07T09:15:00") == "OPEN"
    assert state("2026-12-08T15:30:00", date(2026, 12, 8)) == "CLOSED"
    assert state("2026-12-08T15:30:00", date(2026, 12, 15)) == "OPEN"
    assert state("2026-12-25T10:00:00") == "CLOSED"
    assert state("2027-01-01T10:00:00") == "UNKNOWN"
    override = tmp_path / "sessions.json"
    override.write_text('{"2026-12-07": null}')
    calendar = desktop_calendar(override)
    assert state("2026-12-07T09:15:00") == "CLOSED"
    assert state("2026-12-08T09:15:00") == "OPEN"


@pytest.mark.parametrize("url", [
    "https://local.example/?status=error&request_token=demo",
    "https://local.example/?status=success&request_token=demo&request_token=other",
    "file:///local?status=success&request_token=demo",
    "https://local.example/?status=success",
])
def test_bad_callback_is_rejected(url):
    with pytest.raises(ValueError, match="redirect URL"):
        callback_token(url)


def test_exchange_uses_only_official_endpoint():
    def handler(request):
        assert str(request.url) == "https://api.kite.trade/session/token"
        assert request.headers["x-kite-version"] == "3"
        assert parse_qs(request.content.decode()) == {
            "api_key": ["key1"], "request_token": ["demo123"],
            "checksum": [hashlib.sha256(b"key1demo123secret1").hexdigest()],
        }
        return httpx.Response(200, json={"status": "success", "data": {"access_token": "newToken"}})

    saved = exchange(KiteSession("key1", "secret1"), CALLBACK, transport=httpx.MockTransport(handler))
    assert saved.access_token == "newToken"
    assert all(value not in repr(saved) for value in ("key1", "secret1", "newToken"))


def test_import_uses_latest_access_token(tmp_path):
    path = tmp_path / "kite.txt"
    path.write_text("API Key\tkey1\nAPI Secret\tsecret1\n"
                    "KITE_ACCESS_TOKEN=oldToken\nKITE_ACCESS_TOKEN=newToken\n")
    session = import_session(path)
    assert session == KiteSession("key1", "secret1", "newToken")


def test_desktop_boots_loopback_and_switches_indices(qtbot):
    window = Window(None)
    qtbot.addWidget(window)
    desktop = Desktop(window, None, Sessions({}), mock=True)
    window.show()
    try:
        qtbot.waitUntil(lambda: window.status.text() == "● MOCK" and window.table.rowCount() > 0,
                        timeout=7000)
        assert window.data["underlying"] == "NIFTY"
        assert window.expiry.count() == 2
        window.index_tabs.button(1).click()
        qtbot.waitUntil(lambda: window.data["underlying"] == "BANKNIFTY"
                        and window.table.rowCount() > 0, timeout=7000)
        previous = window.data["expiry"]
        window.expiry.setCurrentIndex(1)
        qtbot.waitUntil(lambda: window.data["expiry"] not in (None, previous), timeout=7000)
        assert window.status.text() == "● MOCK"

        backend = desktop.backend
        with pytest.raises(HTTPError) as error:
            urlopen(f"{backend.url}/api/v1/health", timeout=2)
        assert error.value.code == 403
        request = Request(f"{backend.url}/api/v1/health", headers={
            "X-Market-Pulse-Session": backend.key,
        })
        with urlopen(request, timeout=2) as response:
            assert response.status == 200
    finally:
        desktop.close()
    assert not backend.thread.is_alive()


def test_immediate_desktop_close_reaps_pending_start(qtbot):
    window = Window(None)
    qtbot.addWidget(window)
    desktop = Desktop(window, None, Sessions({}), mock=True)
    desktop.close()
    assert desktop.backend is None


def test_open_session_goes_directly_to_login(qtbot, monkeypatch):
    from types import SimpleNamespace

    window = Window(None)
    qtbot.addWidget(window)
    desktop = SimpleNamespace(window=window, session=KiteSession("key1", "secret1"))
    dialog = SessionDialog(desktop)
    qtbot.addWidget(dialog)
    opened = []
    monkeypatch.setattr("market_pulse.desktop.QDesktopServices.openUrl",
                        lambda url: opened.append(url.toString()) or True)
    dialog.show_session()
    assert opened == ["https://kite.zerodha.com/connect/login?v=3&api_key=key1"]
    assert dialog.redirect.isVisible()
    assert not dialog.key.isVisible()
    assert not dialog.secret.isVisible()
    assert callback_token("demo123") == "demo123"
