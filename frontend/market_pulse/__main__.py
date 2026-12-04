import sys
from datetime import date, datetime, timedelta, timezone

from PySide6.QtCore import QPointF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QSizePolicy, QLineEdit, QPushButton, QScrollArea, QSizeGrip, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .calculator import calculate
from .source import FixtureSource, SnapshotSource

STYLE = """
QWidget { background: #06131f; color: #f0f5fa; font: 13px 'Segoe UI'; }

QFrame[panel="true"] {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #174666,stop:0.28 #102b40,stop:0.56 #0b1c2b,stop:1 #081522);
    border: 1px solid #4387ab; border-radius: 12px;
}
QFrame[card="true"], QFrame[tile="true"] {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #17374f,stop:0.55 #0c2234,stop:1 #081522);
    border: 1px solid #315c77; border-radius: 9px;
}
QFrame[tile="true"] { border-color: #00caff; }
QWidget#titleBar, QWidget#sideContent { background: transparent; }
QWidget#titleBar { border-bottom: 1px solid #188ac0; }
QLabel, QCheckBox { background: transparent; }
QLabel[role="title"] { font-size: 26px; font-weight: bold; }
QLabel[role="heading"] { font-size: 17px; font-weight: bold; }
QLabel[role="quote"] { font-size: 27px; font-weight: bold; }
QLabel[role="result"] { font-size: 20px; font-weight: bold; }
QWidget[compact="true"] QLabel[role="result"] { font-size: 13px; }
QWidget[compact="true"] QTableWidget { font-size: 11px; }
QWidget[compact="true"] QHeaderView::section { font-size: 10px; padding: 2px; }
QLabel[role="accent"] { color: #28dfff; font-weight: bold; }
QLabel[role="muted"] { color: #bbd3e5; }
QLabel[role="warning"] { color: #f1bb66; }
QLabel[role="calls"], QLabel[role="puts"] {
    font-size: 16px; font-weight: bold; padding: 4px; border-radius: 6px;
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #23a9eb,stop:0.45 #08639a,stop:1 #052945);
    color: #b1f5ff;
}
QLabel[role="puts"] {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #3e7798,stop:1 #102d42);
    color: #d0eaff;
}
QPushButton, QComboBox, QLineEdit, QSpinBox {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #19384e,stop:1 #071521);
    border: 1px solid #4d81a2; padding: 4px 8px; border-radius: 7px;
}
QPushButton:hover, QPushButton:checked {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #0cd9fa,stop:0.5 #0086ef,stop:1 #03417b);
    border-color: #4ce6ff; color: white;
}
QPushButton#pinToggle {
    border: 1px solid #397f9c; border-radius: 10px; padding: 0px 5px;
    min-width: 37px; min-height: 18px; max-height: 18px;
    text-align: left; color: #d4edff;
}
QPushButton#pinToggle:checked {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #0ad6ff,stop:1 #045ce6);
    border-color: #48ddff; text-align: right; color: white;
}
QCheckBox::indicator {
    width: 10px; height: 10px; border: 1px solid #4b92b7; border-radius: 3px;
    background: #071723;
}
QCheckBox::indicator:checked { background: #08bfff; }
QPushButton[chrome="true"] { border: 0; background: transparent; font-size: 19px; }
QPushButton[chrome="true"]:hover { background: #164360; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus,
QTableWidget:focus, QCheckBox:focus { border: 1px solid #50ddfb; }
QTableWidget { font-size: 14px; background: #061521; alternate-background-color: #0b1e2e;
    border: 1px solid #31506a; gridline-color: #183449; }
QHeaderView::section { background: #10293d; color: #f0f5fa; padding: 4px; border: 0; }
"""

def label(text="", role=""):
    widget = QLabel(text)
    widget.setProperty("role", role)
    return widget


def segments(items, on_select):
    layout = QHBoxLayout()
    layout.setSpacing(2)
    group = QButtonGroup()
    for index, (text, tooltip) in enumerate(items):
        button = QPushButton(text)
        button.setToolTip(tooltip)
        button.setCheckable(True)
        group.addButton(button, index)
        layout.addWidget(button)
    group.button(0).setChecked(True)
    group.idClicked.connect(on_select)
    return layout, group


class TitleBar(QWidget):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()
        super().mousePressEvent(event)


def panel():
    frame = QFrame()
    frame.setProperty("panel", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(12, 10, 12, 10)
    return frame, layout


def number(value, *, scale=1, signed=False, suffix=""):
    if value is None:
        return "—"
    pattern = "+,.2f" if signed else ",.2f"
    return f"{value / scale:{pattern}}{suffix}"


class Sparkline(QWidget):
    def __init__(self, values):
        super().__init__()
        self.values = [value for value in values if value is not None]
        self.setFixedSize(109, 34)
        self.setAccessibleName("Synthetic spot history")
        self.setStyleSheet("background: transparent;")

    def paintEvent(self, event):
        if len(self.values) < 2:
            return
        low, high = min(self.values), max(self.values)
        span = high - low or 1
        points = [
            QPointF(2 + i * (self.width() - 4) / (len(self.values) - 1),
                    self.height() - 3 - (value - low) * (self.height() - 6) / span)
            for i, value in enumerate(self.values)
        ]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#50ddfb"), 2))
        fill = QLinearGradient(0, 0, 0, self.height())
        fill.setColorAt(0, QColor(0, 173, 255, 115))
        fill.setColorAt(1, QColor(0, 173, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPolygon(QPolygonF([
            *points, QPointF(points[-1].x(), self.height()),
            QPointF(points[0].x(), self.height()),
        ]))
        painter.setPen(QPen(QColor("#27d6ff"), 1.5))
        painter.drawPolyline(QPolygonF(points))


class SpotTable(QTableWidget):
    spot_boundary: int | None = None
    ranked_spans: tuple[tuple[int, int, int], ...] = ()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.rowCount():
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#00b8ff"), 1.3))
        row = self.spot_boundary
        if row is not None:
            y = (self.rowViewportPosition(row) if row < self.rowCount()
                 else self.rowViewportPosition(row - 1) + self.rowHeight(row - 1) - 1)
            painter.drawLine(0, y, self.viewport().width(), y)
        for row, first, last in self.ranked_spans:
            left = self.visualItemRect(self.item(row, first))
            right = self.visualItemRect(self.item(row, last))
            rect = left.united(right).adjusted(1, 1, -1, -1)
            painter.drawRoundedRect(rect, 6, 6)


class Calculator(QFrame):
    def __init__(self):
        super().__init__()
        self.setProperty("panel", True)
        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(12, 10, 12, 10)
        header = QHBoxLayout()
        self.heading = label("▤  Trade Profit Calculator", "heading")
        header.addWidget(self.heading, 1)
        self.points = True
        choices, self.mode = segments(
            (("Points", "Signed premium movement"), ("Price", "Absolute exit premium")),
            self.set_mode,
        )
        header.addLayout(choices)
        self.content.addLayout(header)
        self.entry = QLineEdit("0")
        self.entry.setMaxLength(32)
        self.value = QLineEdit("50")
        self.value.setMaxLength(32)
        self.fees = QLineEdit("0")
        self.fees.setMaxLength(32)
        self.side = QComboBox()
        self.side.addItems(["Long", "Short"])
        self.lot_size = QSpinBox()
        self.lots = QSpinBox()
        self.lots.setToolTip("Number of lots. Total quantity = lots × units per lot.")
        for spin in (self.lot_size, self.lots):
            spin.setRange(1, 1_000_000)
        fields = QGridLayout()
        self.value_caption = label("Points Moved")
        for column, (caption, widget) in enumerate(
            ((label("Entry Price (₹)"), self.entry), (self.value_caption, self.value),
             (label("Lots"), self.lots))
        ):
            caption.setBuddy(widget)
            widget.setAccessibleName(caption.text())
            fields.addWidget(caption, 0, column)
            fields.addWidget(widget, 1, column)
            fields.setColumnStretch(column, 1)
        self.content.addLayout(fields)
        self.content.setSpacing(8)
        results = QHBoxLayout()
        self.values = []
        for index, title in enumerate(("Exit Price (₹)", "P&L (per lot)", "Total P&L")):
            tile = QFrame()
            tile.setProperty("tile" if index == 2 else "card", True)
            layout = QVBoxLayout(tile)
            layout.setContentsMargins(4, 5, 4, 5)
            caption = label(title)
            value = label("—", "result")
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            for widget in (caption, value):
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(widget)
            self.values.append(value)
            results.addWidget(tile, 1)
        self.content.addLayout(results, 1)
        footer = QHBoxLayout()
        self.selection = label("☷  Demo lot: manual", "muted")
        self.quantity = label("Qty —", "accent")
        self.quantity.setToolTip("Total option quantity across all lots")
        self.selection.setWordWrap(True)
        footer.addWidget(self.selection, 1)
        footer.addWidget(self.quantity)
        self.details_button = QPushButton("ⓘ")
        self.details_button.setAccessibleName("Calculator details")
        self.details_button.setToolTip("Position, charges and net P&L")
        self.details_button.setCheckable(True)
        footer.addWidget(self.details_button)
        self.content.addLayout(footer)
        self.details = QWidget()
        detail_layout = QGridLayout(self.details)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        for column, (title, widget) in enumerate(
            (("Position", self.side), ("Lot size", self.lot_size), ("Charges (₹)", self.fees))
        ):
            detail_layout.addWidget(label(title, "muted"), 0, column)
            detail_layout.addWidget(widget, 1, column)
            widget.setAccessibleName(title)
        self.summary = label()
        self.summary.setWordWrap(True)
        detail_layout.addWidget(self.summary, 2, 0, 1, 3)
        self.details.hide()
        self.details_button.toggled.connect(self.details.setVisible)
        self.content.addWidget(self.details)
        self.error = label(role="warning")
        self.error.setWordWrap(True)
        self.error.hide()
        self.content.addWidget(self.error)
        for edit in (self.entry, self.value, self.fees):
            edit.textChanged.connect(self.recalculate)
        self.side.currentIndexChanged.connect(self.recalculate)
        self.lots.valueChanged.connect(self.recalculate)
        self.lot_size.valueChanged.connect(self.recalculate)
        self.recalculate()

    def set_mode(self, mode):
        self.points = mode == 0
        self.value_caption.setText("Points Moved" if self.points else "Exit Price (₹)")
        self.value.setAccessibleName(self.value_caption.text())
        self.recalculate()

    def select(self, quote, expiry, *, simulated=True):
        lot = quote["lot_size"]
        self.selection.setToolTip(quote["symbol"] + (" · simulated" if simulated else ""))
        expiry_label = date.fromisoformat(expiry).strftime("%d %b %Y (%a)")
        lot_label = "Demo lot" if simulated else "Lot size"
        if lot is None:
            lot_label = "Manual demo lot"
        self.selection.setText(f"☷  {lot_label}: {lot or 'manual'}  │  Expiry: {expiry_label}")
        self.lot_size.setReadOnly(lot is not None)
        self.lot_size.setValue(lot or 1)
        self.entry.setText("" if quote["ltp"] is None else f"{quote['ltp']:.2f}")

    def recalculate(self):
        try:
            result = calculate(self.entry.text(), self.value.text(), self.lot_size.value(),
                               self.lots.value(), self.fees.text(),
                               points=self.points,
                               short=self.side.currentIndex() == 1)
        except ValueError as error:
            for value in self.values:
                value.setText("—")
            self.quantity.setText("Qty —")
            self.error.setText(str(error))
            self.error.show()
            self.summary.clear()
            return
        self.error.hide()
        self.quantity.setText(f"Qty {result.quantity:,}")
        for index, (widget, amount) in enumerate(zip(self.values, (result.exit, result.per_lot, result.gross))):
            sign = "+" if index and amount > 0 else "−" if amount < 0 else ""
            widget.setText(f"{sign}₹{abs(amount):,.2f}")
            widget.setStyleSheet(f"color: {'#ff777d' if amount < 0 else '#24deff'};")
        lines = [
            f"Exit ₹{result.exit:,.2f}   ·   Quantity {result.quantity:,}",
            f"Per lot ₹{result.per_lot:+,.2f}   ·   Gross ₹{result.gross:+,.2f}",
            f"Net ₹{result.net:+,.2f}",
        ]
        if result.premium_paid is not None:
            lines.append(f"Premium paid ₹{result.premium_paid:,.2f}")
        self.summary.setText("\n".join(lines))


class Window(QWidget):
    feed_requested = Signal(bool)

    def __init__(self, source: SnapshotSource | None):
        super().__init__()
        self.source = source
        self.settings = QSettings("Market Pulse", "Desktop")
        self.setWindowTitle("Market Pulse")
        self.setObjectName("marketWindow")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(900, 560)
        self.resize(1280, 660)
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)
        title_bar = TitleBar()
        title_bar.setObjectName("titleBar")
        header = QHBoxLayout(title_bar)
        header.setContentsMargins(4, 0, 4, 5)
        header.addWidget(label('<span style="color:#23d7ff">▥</span> &nbsp;Market '
                               '<span style="color:#15d9ff">Pulse</span>', "title"))
        header.addWidget(label("│", "muted"))
        for title in ("Index", "Option Chain", "Trade Calculator"):
            button = QPushButton(title)
            button.setProperty("chrome", True)
            button.setStyleSheet("font-size: 13px;")
            button.clicked.connect(lambda checked=False, name=title: self.focus_section(name))
            header.addWidget(button)
        header.addStretch()
        self.session_button = QPushButton("Kite Session")
        self.session_button.hide()
        header.addWidget(self.session_button)
        header.addWidget(label("⚲  Always on Top"))
        self.pin = QPushButton("●")
        self.pin.setObjectName("pinToggle")
        self.pin.setCheckable(True)
        self.pin.setAccessibleName("Always on Top")
        self.pin.setChecked(self.settings.value("pinned", True, type=bool))
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.pin.isChecked())
        self.pin.toggled.connect(self.set_pinned)
        header.addWidget(self.pin)
        for text, name, action in (("−", "Minimize", self.showMinimized),
                                   ("×", "Close", self.close)):
            button = QPushButton(text)
            button.setProperty("chrome", True)
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.clicked.connect(action)
            header.addWidget(button)
        root.addWidget(title_bar)
        self.cards = QHBoxLayout()
        root.addLayout(self.cards)
        body = QHBoxLayout()
        root.addLayout(body, 1)
        chain_frame, chain = panel()
        body.addWidget(chain_frame, 65)
        controls = QHBoxLayout()
        self.index = QComboBox()
        self.index.addItem("NIFTY 50", "NIFTY")
        self.index.addItem("BANK NIFTY", "BANKNIFTY")
        self.index.setAccessibleName("Option chain index")
        self.expiry = QComboBox()
        self.expiry.setAccessibleName("Option expiry")
        self.expiry.setMaximumWidth(245)
        self.index.hide()
        index_tabs, self.index_tabs = segments(
            (("NIFTY", "NIFTY 50 option chain"), ("BANK NIFTY", "BANK NIFTY option chain")),
            self.index.setCurrentIndex,
        )
        self.index.currentIndexChanged.connect(self.sync_index_tab)
        controls.addLayout(index_tabs)
        controls.addWidget(label("│  Expiry", "muted"))
        controls.addWidget(self.expiry, 1)
        controls.addStretch()
        all_expiries = QPushButton("▦  All Expiries")
        all_expiries.clicked.connect(self.expiry.showPopup)
        controls.addWidget(all_expiries)
        self.jump = QPushButton("Jump to ATM")
        self.jump.clicked.connect(self.center_atm)
        self.auto_center = QCheckBox("Auto-center")
        self.auto_center.toggled.connect(lambda enabled: self.center_atm() if enabled else None)
        chain.addLayout(controls)
        self.chain_status = label(role="muted")
        groups = QHBoxLayout()
        calls, strike, puts = label("CALLS (CE)", "calls"), label(), label("PUTS (PE)", "puts")
        for widget, weight in ((calls, 4), (strike, 1), (puts, 4)):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            groups.addWidget(widget, weight)
        chain.addLayout(groups)
        self.table = SpotTable(0, 9)
        self.table.setAccessibleName("Option chain, calls left and puts right")
        self.table.setHorizontalHeaderLabels([
            "OI (L)", "Chg OI (L)", "LTP", "Δ%", "Strike",
            "LTP", "Δ%", "Chg OI (L)", "OI (L)",
        ])
        for column in (1, 7):
            self.table.horizontalHeaderItem(column).setToolTip(
                "Change in open interest since the previous close. A dash means no baseline is available."
            )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(31)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellClicked.connect(self.select_cell)
        self.table.cellActivated.connect(self.select_cell)
        chain.addWidget(self.table, 1)
        chain_footer = QHBoxLayout()
        chain_footer.addWidget(label("♛ Best CE  │  ♛ Best PE", "accent"))
        self.jump.setText("▣ ATM")
        chain_footer.addWidget(self.jump)
        chain_footer.addWidget(self.chain_status, 1)
        chain_footer.addWidget(self.auto_center)
        self.status = label("● MOCK", "warning")
        chain_footer.addWidget(self.status)
        reset = QPushButton("⟳")
        reset.setAccessibleName("Reload demo")
        reset.clicked.connect(lambda: self.refresh())
        chain_footer.addWidget(reset)
        chain.addLayout(chain_footer)
        side = QVBoxLayout()
        sidebar = QWidget()
        sidebar.setObjectName("sideContent")
        sidebar.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        sidebar_scroll = QScrollArea()
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sidebar_scroll.setWidget(sidebar)
        sidebar_scroll.setMinimumWidth(305)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body.addWidget(sidebar_scroll, 35)
        candidates_frame, candidates = panel()
        self.candidate_title = label("◎  Best Options", "heading")
        candidates.addWidget(self.candidate_title)
        self.candidate = label()
        self.candidate.setWordWrap(True)
        candidates.addWidget(self.candidate)
        self.candidate_cards = {}
        for right in ("CE", "PE"):
            card = QFrame()
            card.setProperty("card", True)
            row = QHBoxLayout(card)
            row.setContentsMargins(8, 9, 8, 9)
            badge = label(right, "calls" if right == "CE" else "puts")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setMinimumWidth(42)
            row.addWidget(badge)
            details = QVBoxLayout()
            title = label("—", "heading")
            details.addWidget(title)
            subtitle = label("No candidate", "muted")
            subtitle.setWordWrap(True)
            subtitle.setMinimumWidth(105)
            details.addWidget(subtitle)
            row.addLayout(details, 1)
            crown = label(f"♛ Best {right}", "accent")
            crown.setStyleSheet("border: 1px solid #3689b5; border-radius: 6px; padding: 3px;")
            row.addWidget(crown)
            candidates.addWidget(card)
            self.candidate_cards[right] = (card, title, subtitle, crown)
        side.addWidget(candidates_frame)
        self.calculator = Calculator()
        side.addWidget(self.calculator, 1)
        self.grip = QSizeGrip(self)
        self.grip.setFixedSize(15, 15)
        self.grip.setStyleSheet("background: transparent;")
        self.grip.raise_()
        self.index.currentIndexChanged.connect(self.update_expiries)
        self.expiry.currentIndexChanged.connect(lambda: self.refresh(center=True))
        self.set_expiries(())
        if source is None:
            self.clear_snapshot("Connecting")
        else:
            self.update_expiries()
        candidate = self.data["best_ce"]
        if candidate:
            row = next((row for row in self.rows if row["strike"] == candidate["strike"]), None)
            if row and row["ce"]:
                self.calculator.select(row["ce"], self.data["expiry"])

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -2, -2)
        painter.setPen(QPen(QColor("#4bd4ff"), 1.5))
        painter.setBrush(QColor("#06131f"))
        painter.drawRoundedRect(rect, 20, 20)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "grip"):
            return
        compact = self.width() < 1080
        if self.property("compact") != compact:
            self.setProperty("compact", compact)
            self.calculator.heading.setStyleSheet("font-size: 13px;" if compact else "")
            for widget in (self.table, self.table.horizontalHeader(), *self.calculator.values):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        self.grip.move(self.width() - self.grip.width() - 3,
                       self.height() - self.grip.height() - 3)

    def focus_section(self, section):
        target = {"Index": self.index_tabs.button(self.index.currentIndex()),
                  "Option Chain": self.table, "Trade Calculator": self.calculator.entry}[section]
        target.setFocus()

    def sync_index_tab(self, index):
        self.index_tabs.button(index).setChecked(True)

    def set_pinned(self, enabled):
        self.settings.setValue("pinned", enabled)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()

    def closeEvent(self, event):
        self.settings.setValue("geometry", self.saveGeometry())
        super().closeEvent(event)

    def update_expiries(self):
        if self.source is None:
            self.set_expiries(())
        else:
            self.set_expiries(self.source.expiries(self.index.currentData()))
        self.refresh(center=True)

    def set_expiries(self, dates, selected=None):
        self.expiry.blockSignals(True)
        self.expiry.clear()
        dates = sorted(dates)
        for expiry in dates:
            self.expiry.addItem(date.fromisoformat(expiry).strftime("%d %b %Y (%a)"), expiry)
        if not dates:
            self.expiry.addItem("No expiries", None)
        if selected in dates:
            self.expiry.setCurrentIndex(dates.index(selected))
        self.expiry.setEnabled(bool(dates))
        self.expiry.blockSignals(False)

    def refresh(self, *, center=False):
        if self.source is None:
            self.feed_requested.emit(center)
        else:
            data = self.source.snapshot(self.index.currentData(), self.expiry.currentData())
            self.render_snapshot(data, center=center)

    def clear_snapshot(self, message):
        self.render_snapshot({
            "underlying": self.index.currentData(), "expiry": None, "indices": [
                {"underlying": name, "spot": None, "change": None,
                 "pct_change": None, "sparkline": []} for name in ("NIFTY", "BANKNIFTY")
            ],
            "spot": None, "atm_strike": None, "chain": [], "best_ce": None, "best_pe": None,
            "no_trade": True, "market_session": "UNKNOWN", "source": "loopback",
            "mode": "UNAVAILABLE", "as_of": None, "coverage": 0,
            "regime": {"state": "UNKNOWN", "strength": None, "reason": message},
        })
        self.chain_status.setText(message)

    def render_snapshot(self, data, *, center=False):
        scroll = self.table.verticalScrollBar().value()
        self.data = data
        self.render_cards(data)
        self.rows = sorted(data["chain"], key=lambda row: row["strike"])
        self.atm_row = next((i for i, row in enumerate(self.rows)
                             if row["strike"] == data["atm_strike"]), None)
        spot = data["spot"]
        self.table.spot_boundary = (sum(row["strike"] <= spot for row in self.rows)
                                    if self.rows and spot is not None else None)
        self.table.setRowCount(len(self.rows))
        self.table.ranked_spans = tuple(
            (i, first, last)
            for key, first, last in (("best_ce", 0, 3), ("best_pe", 5, 8))
            if (candidate := data[key])
            for i, row in enumerate(self.rows)
            if row["strike"] == candidate["strike"]
        )
        previous_rows = getattr(self, "_rendered_rows", [])
        self._rendered_rows = []
        now = datetime.now(timezone.utc)
        for i, row in enumerate(self.rows):
            stale = {}
            for side in ("ce", "pe"):
                quote = row[side]
                stale[side] = bool(data["source"] == "kite" and quote and
                                   (data["mode"] != "LIVE" or
                                    (now - datetime.fromisoformat(quote["as_of"])).total_seconds() > 10))
            highlights = tuple(data[key]["label"] if data[key] and data[key]["strike"] == row["strike"]
                               else None for key in ("best_ce", "best_pe"))
            appearance = (row, i == self.atm_row, highlights, stale, data["source"])
            self._rendered_rows.append(appearance)
            if i < len(previous_rows) and appearance == previous_rows[i]:
                continue
            pe_oi, pe_change, pe_ltp, pe_percent = self.metrics(row["pe"])
            values = [
                *self.metrics(row["ce"]), f"{row['strike']:,.0f}",
                pe_ltp, pe_percent, pe_change, pe_oi,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                candidate = data["best_ce"] if col < 4 else data["best_pe"]
                if col == 4 and i == self.atm_row:
                    item.setBackground(QColor("#056ba9"))
                    item.setToolTip("Nearest listed strike to spot")
                elif col != 4 and candidate and candidate["strike"] == row["strike"]:
                    item.setBackground(QColor("#084968"))
                    if col in (0, 5):
                        item.setText(f"♛ {value}")
                    item.setForeground(QColor("#78ebff"))
                    item.setToolTip(f"{candidate['label'].replace('_', ' ').title()} {candidate['right']}")
                elif col == 4:
                    item.setBackground(QColor("#15364f"))
                elif col in (1, 3, 7) and value.startswith("+"):
                    item.setForeground(QColor("#25dcff"))
                if col in (2, 5) and data["source"] == "kite":
                    side = "ce" if col == 2 else "pe"
                    quote = row[side]
                    if quote:
                        stamp = datetime.fromisoformat(quote["as_of"])
                        item.setToolTip(f"Exchange quote {stamp:%d %b %H:%M:%S} IST")
                        if stale[side]:
                            item.setForeground(QColor("#f1bb66"))
                            item.setToolTip("Last available price · " + item.toolTip())
                self.table.setItem(i, col, item)
        self.table.viewport().update()
        self.jump.setEnabled(self.atm_row is not None)
        self.chain_status.setText(
            f"Spot {number(spot)}"
            if self.rows else "No chain available"
        )
        self.render_candidates(data)
        stamp = data["as_of"]
        timestamp = (datetime.fromisoformat(stamp).astimezone(timezone(timedelta(hours=5, minutes=30)))
                     if stamp else None)
        mode = data["mode"]
        self.status.setText(f"● {mode}  {timestamp:%H:%M:%S} IST" if timestamp and data["source"] == "kite"
                            else f"● {mode}")
        colors = {"LIVE": "#28dfff", "MOCK": "#f1bb66", "STALE": "#f1bb66",
                  "CLOSED": "#bbd3e5", "UNAVAILABLE": "#ff777d"}
        self.status.setStyleSheet(f"color: {colors[mode]};")
        lines = [data["source"], f"Session {data['market_session'].lower()}"]
        if timestamp:
            lines.insert(1, f"Exchange data {timestamp:%d %b %Y %H:%M:%S} IST")
        self.status.setToolTip(" · ".join(lines) + "\n" + "\n".join(data.get("warnings", [])))
        if center or self.auto_center.isChecked():
            QTimer.singleShot(0, self.center_atm)
        else:
            self.table.verticalScrollBar().setValue(scroll)

    @staticmethod
    def metrics(side):
        side = side or {}
        return [
            number(side.get("oi"), scale=100_000),
            number(side.get("oi_change"), scale=100_000, signed=True),
            number(side.get("ltp")),
            number(side.get("pct_change"), signed=True, suffix="%"),
        ]

    def center_atm(self):
        if self.atm_row is not None:
            self.table.scrollToItem(self.table.item(self.atm_row, 4),
                                    QTableWidget.ScrollHint.PositionAtCenter)

    def select_cell(self, row, col):
        if col == 4:
            return
        quote = self.rows[row]["ce" if col < 4 else "pe"]
        if quote is not None:
            self.calculator.select(quote, self.data["expiry"], simulated=self.data["mode"] == "MOCK")

    def render_cards(self, data):
        while self.cards.count():
            self.cards.takeAt(0).widget().deleteLater()
        for index in data["indices"]:
            card_frame, card = panel()
            card.setSpacing(0)
            name = "NIFTY 50" if index["underlying"] == "NIFTY" else "BANK NIFTY"
            change = index["change"]
            arrow = '  <span style="color:#26dcff">▲</span>' if change and change > 0 else (
                '  <span style="color:#ff777d">▼</span>' if change and change < 0 else "")
            heading = QHBoxLayout()
            heading.addWidget(label(name + arrow, "heading"))
            heading.addStretch()
            heading.addWidget(Sparkline(index["sparkline"]))
            card.addLayout(heading)
            middle = QHBoxLayout()
            spot_label = label(number(index["spot"]), "quote")
            if data["source"] == "kite" and index.get("as_of"):
                stamp = datetime.fromisoformat(index["as_of"])
                spot_label.setToolTip(f"Exchange quote {stamp:%d %b %H:%M:%S} IST")
                if data["mode"] != "LIVE" or (datetime.now(timezone.utc) - stamp).total_seconds() > 10:
                    spot_label.setStyleSheet("color:#f1bb66;")
            middle.addWidget(spot_label)
            middle.addStretch()
            movement = number(change, signed=True)
            percent = number(index["pct_change"], signed=True, suffix="%")
            delta = label(f"{movement}  ({percent})", "accent")
            if change and change < 0:
                delta.setStyleSheet("color:#ff777d;")
            middle.addWidget(delta)
            card.addLayout(middle)
            self.cards.addWidget(card_frame, 1)
        trend_frame, trend = panel()
        trend.setSpacing(0)
        trend_header = QHBoxLayout()
        trend_header.addWidget(label("↗  Market Trend", "heading"))
        trend_header.addStretch()
        info = label("ⓘ", "accent")
        strength = data["regime"]["strength"]
        score = "—" if strength is None else str(strength)
        info.setToolTip(f"Score {score} · Coverage {data['coverage']:.0%}\n{data['regime']['reason']}")
        trend_header.addWidget(info)
        trend.addLayout(trend_header)
        trend_row = QHBoxLayout()
        regime = data["regime"]
        warmup = regime["state"] == "UNKNOWN" and regime["reason"].startswith("WARMUP:")
        state = label("Warming up" if warmup else regime["state"].title(), "quote")
        state.setToolTip(regime["reason"])
        state.setStyleSheet("color:#24d9ff;")
        trend_row.addWidget(state)
        trend_row.addStretch()
        selected_index = next((item for item in data["indices"]
                               if item["underlying"] == data["underlying"]), {})
        trend_row.addWidget(Sparkline(selected_index.get("sparkline", [])))
        trend.addLayout(trend_row)
        self.cards.addWidget(trend_frame, 1)

    def render_candidates(self, data):
        expiry = data["expiry"]
        self.candidate_title.setText(
            "◎  Best Options" + (f"  ({date.fromisoformat(expiry):%d %b %Y})" if expiry else "")
        )
        coverage = data["coverage"]
        self.candidate.setText("NO TRADE" if data["no_trade"] else "")
        self.candidate.setToolTip(
            f"{data['regime']['reason']}\n"
            f"{coverage:.0%} of listed calls and puts have fresh, usable quotes."
        )
        self.candidate.setVisible(data["no_trade"])
        for right, (card, title, subtitle, crown) in self.candidate_cards.items():
            candidate = data[f"best_{right.lower()}"]
            quote = next((row[right.lower()] for row in self.rows
                          if candidate and row["strike"] == candidate["strike"]), None)
            crown.setVisible(quote is not None)
            crown.setText(f"♛ Watch {right}" if candidate and candidate["label"] == "WATCH_ONLY"
                          else f"♛ Best {right}")
            if quote is None:
                title.setText(f"No eligible {right}")
                subtitle.setText("—")
                card.setToolTip("")
                continue
            title.setText(f"{candidate['strike']:,.0f} {right}")
            oi = number(quote["oi_change"], scale=100_000, signed=True)
            volume = quote["volume"]
            volume_text = "—" if volume is None else f"{volume:,}"
            subtitle.setText(f"LTP ₹{number(quote['ltp'])}  ·  OI {oi}L  ·  Vol {volume_text}")
            card.setToolTip(
                f"{candidate['symbol']} · {candidate['label']} · Score {candidate['score']} "
                f"· Coverage {data['coverage']:.0%}\n" + "\n".join(candidate["reasons"])
            )


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    window = Window(FixtureSource())
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
