"""Desktop launcher with an owned, authenticated loopback server."""

import argparse
import os
from pathlib import Path
from secrets import token_urlsafe
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Thread

import uvicorn
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFormLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QWidget,
)

from market_pulse_backend.api import create_app
from market_pulse_backend.live import LiveFeed, Sessions

from .__main__ import STYLE, Window
from .kite_session import KiteSession, WindowsVault, exchange, import_session, login_url
from .loopback import LoopbackFeed


def desktop_calendar(path=None):
    bundled = Sessions.from_file(Path(__file__).with_name("nse-sessions-2026-12.json"))
    overrides = Sessions.from_file(Path(path) if path else None)
    return Sessions({**bundled.dates, **overrides.dates})


class LocalBackend:
    def __init__(self, session: KiteSession | None, sessions: Sessions):
        key = token_urlsafe(32)
        feed = LiveFeed.for_kite(session.key, session.access_token, sessions) if session else None
        self.server = uvicorn.Server(uvicorn.Config(
            create_app(live=feed, local_key=key), host="127.0.0.1", port=0, access_log=False,
            loop="asyncio", http="h11", ws="none", log_level="warning", log_config=None,
        ))
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(128)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.key = key
        self.thread = Thread(target=self.server.run, kwargs={"sockets": [self.sock]})
        self.thread.start()

    def close(self):
        self.server.should_exit = True
        self.thread.join()
        self.sock.close()


class SessionDialog(QWidget):
    def __init__(self, desktop):
        super().__init__(desktop.window, Qt.WindowType.Dialog)
        self.desktop = desktop
        self.setWindowTitle("Kite Session")
        self.setMinimumWidth(440)
        form = self.form = QFormLayout(self)
        self.key = QLineEdit()
        self.secret = QLineEdit()
        self.redirect = QLineEdit()
        for edit in (self.secret, self.redirect):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("API key", self.key)
        form.addRow("API secret", self.secret)
        form.addRow("Request token or callback URL", self.redirect)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setText("Sign in to Kite, then paste the request token or callback URL.")
        form.addRow(self.message)
        self.import_button = self.add_button(form, "Import local credentials", self.load_file)
        self.login_button = self.add_button(form, "Open Kite login", self.start_login)
        self.apply_button = self.add_button(form, "Connect", self.submit)
        self.apply_button.setDefault(True)
        self.redirect.returnPressed.connect(self.apply_button.click)
        self.calendar_button = self.add_button(form, "Load verified exchange calendar", self.load_calendar)
        self.mock_button = self.add_button(form, "Use mock data", lambda: desktop.activate(None))
        self.setup_button = self.add_button(form, "Settings", self.toggle_setup)
        self.setup_open = False

    @staticmethod
    def add_button(form, text, callback):
        button = QPushButton(text)
        button.clicked.connect(callback)
        form.addRow(button)
        return button

    def show_session(self):
        session = self.desktop.session
        self.key.setText(session.key if session else "")
        self.secret.setText(session.secret if session else "")
        self.redirect.clear()
        self.message.setText("Sign in to Kite, then paste the request token or callback URL."
                             if session else "Enter or import your Kite API credentials once.")
        self.set_setup(session is None)
        self.show()
        self.raise_()
        self.activateWindow()
        if session is not None:
            self.redirect.setFocus()
            self.start_login()

    def set_setup(self, visible):
        self.setup_open = visible
        for widget in (self.key, self.secret, self.import_button, self.calendar_button,
                       self.mock_button):
            self.form.setRowVisible(widget, visible)
        self.setup_button.setText("Hide settings" if visible else "Settings")

    def toggle_setup(self):
        self.set_setup(not self.setup_open)

    def start_login(self):
        try:
            url = login_url(self.key.text().strip())
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        if not QDesktopServices.openUrl(QUrl(url)):
            self.message.setText("Could not open the Kite login page.")

    def submit(self):
        try:
            session = KiteSession(self.key.text().strip(), self.secret.text().strip())
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        redirect = self.redirect.text().strip()
        self.redirect.clear()
        self.desktop.perform(lambda: exchange(session, redirect))

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import local Kite credentials", "",
                                              "Credentials (*.txt *.env);;All files (*)")
        if not path:
            return
        try:
            session = import_session(Path(path))
        except (OSError, UnicodeError, ValueError):
            self.message.setText("Could not read Kite credentials from that file.")
            return
        self.key.setText(session.key)
        self.secret.setText(session.secret)
        if session.access_token:
            self.desktop.perform(lambda: session)
        else:
            self.message.setText("API credentials loaded. Open Kite login to start a session.")

    def load_calendar(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load verified exchange calendar", "",
                                              "JSON calendar (*.json)")
        if not path:
            return
        try:
            sessions = desktop_calendar(path)
        except (OSError, TypeError, AttributeError, ValueError):
            self.message.setText("The calendar is invalid.")
            return
        self.desktop.sessions = sessions
        self.desktop.window.settings.setValue("sessionCalendar", path)
        self.desktop.activate(self.desktop.active_session)
        self.message.setText("Verified exchange calendar loaded.")

    def set_busy(self, busy):
        for button in (self.import_button, self.login_button, self.apply_button,
                       self.calendar_button, self.mock_button, self.setup_button):
            button.setEnabled(not busy)
        if busy:
            self.message.setText("Connecting to Kite…")


class Desktop(QObject):
    backend_ready = Signal(object, int)
    login_ready = Signal(object, str)

    def __init__(self, window, vault, sessions, *, mock=False):
        super().__init__(window)
        self.window = window
        self.vault = vault
        self.sessions = sessions
        self.backend = None
        self.session = None
        self.active_session = None
        self.generation = 0
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.feed = LoopbackFeed(window)
        self.dialog = SessionDialog(self)
        self.backend_ready.connect(self.connect_backend)
        self.login_ready.connect(self.finish_login)
        self.window.session_button.show()
        self.window.session_button.clicked.connect(self.dialog.show_session)
        try:
            self.session = vault.load() if vault is not None and not mock else None
        except Exception:
            self.dialog.message.setText("Windows Credential Manager could not load the saved Kite session.")
        initial = self.session if self.session and self.session.access_token else None
        self.activate(initial)

    def activate(self, session):
        self.active_session = session
        self.generation += 1
        generation = self.generation
        self.feed.disconnect()
        self.window.set_expiries(())
        self.window.clear_snapshot("Starting local backend")
        self.window.session_button.setEnabled(False)
        sessions = self.sessions

        def switch():
            try:
                self.stop_backend()
                new = LocalBackend(session, sessions)
                self.backend = new
            except (OSError, ValueError):
                new = None
            self.backend_ready.emit(new, generation)

        self.executor.submit(switch)

    def connect_backend(self, backend, generation):
        if generation != self.generation:
            return
        self.window.session_button.setEnabled(True)
        if backend is None:
            self.window.clear_snapshot("Local backend could not start")
            return
        self.feed.connect_to(backend.url, backend.key)

    def perform(self, task):
        self.dialog.set_busy(True)

        def run():
            session, message = None, ""
            try:
                session = task()
                if self.vault is not None:
                    self.vault.save(session)
                else:
                    message = "The session is available until this app closes."
            except ValueError as exc:
                message = str(exc)
            except Exception:
                message = "The session could not be saved in Windows Credential Manager."
            self.login_ready.emit(session, message)

        self.executor.submit(run)

    def finish_login(self, session, message):
        self.dialog.set_busy(False)
        self.dialog.message.setText(message or "Kite session saved.")
        if session is not None:
            self.session = session
            self.activate(session)
            if not message:
                self.dialog.hide()

    def stop_backend(self):
        backend, self.backend = self.backend, None
        if backend is not None:
            backend.close()

    def close(self):
        self.generation += 1
        self.feed.disconnect()
        self.executor.submit(self.stop_backend)
        self.executor.shutdown(wait=True)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="Use the synthetic backend on startup")
    parser.add_argument("--session-file", type=Path, help="Verified exchange calendar JSON")
    parser.add_argument("--smoke-test", action="store_true", help="Validate packaged mock startup and exit")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setStyleSheet(STYLE)
    window = Window(None)
    path = args.session_file or window.settings.value("sessionCalendar") or os.getenv("MARKET_PULSE_SESSION_FILE")
    try:
        sessions = desktop_calendar(path)
    except (OSError, TypeError, AttributeError, ValueError):
        sessions = Sessions({})
        QMessageBox.warning(window, "Exchange calendar", "The calendar could not be loaded.")
    vault = WindowsVault() if sys.platform == "win32" else None
    desktop = Desktop(window, vault, sessions, mock=args.mock or args.smoke_test)
    if args.smoke_test:
        timer = QTimer(window, interval=100)
        verified = set()

        last_status = None

        def check():
            nonlocal last_status
            data = window.data
            status = window.status.text(), window.chain_status.text(), data["underlying"]
            if status != last_status:
                if sys.stdout is not None:
                    print("Smoke status:", *status)
                last_status = status
            if data["mode"] != "MOCK" or not data["chain"]:
                return
            underlying = data["underlying"]
            verified.add(underlying)
            if verified == {"NIFTY", "BANKNIFTY"}:
                timer.stop()
                app.exit(0)
            elif underlying == "NIFTY":
                window.index.setCurrentIndex(1)

        timer.timeout.connect(check)
        timer.start()
        QTimer.singleShot(12000, lambda: app.exit(1))
    app.aboutToQuit.connect(desktop.close)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
