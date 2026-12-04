import json

import pytest
from PySide6.QtCore import Qt

from market_pulse.__main__ import Window
from market_pulse.calculator import calculate
from market_pulse.source import FIXTURE, FixtureSource

CASES = json.loads((FIXTURE.parents[2] / "contracts/fixtures/calculator_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_calculator_fixture(case):
    result = calculate(case["entry"], case["exit"], case["lot_size"], case["lots"],
                       case["fees"], points=False, short=case["side"] == "SHORT")
    assert f"{result.gross:.2f}" == case["gross"]
    assert f"{result.net:.2f}" == case["net"]


@pytest.mark.parametrize("entry, movement, lot, fees", [
    ("NaN", "1", 50, "0"), ("1", "Infinity", 50, "0"), ("1", "-2", 50, "0"),
    ("1", "1", 0, "0"), ("1", "1", 50, "-5"),
])
def test_calculator_invalid(entry, movement, lot, fees):
    with pytest.raises(ValueError):
        calculate(entry, movement, lot, 1, fees, points=True, short=False)


def test_mock_selection_and_empty_chain(qtbot):
    window = Window(FixtureSource())
    qtbot.addWidget(window)
    window.show()
    assert "MOCK" in window.status.text()
    assert window.table.rowCount() == 10
    assert window.table.item(4, 5).text() == "97.40"
    assert window.table.item(4, 6).text() == "-31.80%"
    item = window.table.item(6, 2)
    qtbot.mouseClick(window.table.viewport(), Qt.MouseButton.LeftButton,
                     pos=window.table.visualItemRect(item).center())
    assert window.calculator.entry.text() == "56.90"
    assert window.calculator.lot_size.value() == 50
    window.calculator.value.setText("50")
    assert "Gross ₹+2,500.00" in window.calculator.summary.text()
    window.refresh()
    assert window.calculator.entry.text() == "56.90"
    window.index.setCurrentIndex(1)
    assert window.table.rowCount() == 0
    assert "NO TRADE" in window.candidate.text()
    assert window.calculator.entry.text() == "56.90"
    window.index.setCurrentIndex(0)
    assert window.table.rowCount() == 10


def test_reference_controls(qtbot):
    window = Window(FixtureSource())
    qtbot.addWidget(window)
    window.show()
    assert window.candidate_cards["PE"][3].text() == "♛ Watch PE"
    assert window.calculator.values[2].text() == "+₹2,500.00"
    window.calculator.mode.button(1).click()
    window.calculator.value.setText("58.90")
    assert window.calculator.values[2].text() == "+₹100.00"
    window.calculator.details_button.click()
    assert window.calculator.details.isVisible()
    window.index_tabs.button(1).click()
    assert window.index.currentData() == "BANKNIFTY"
    assert window.table.rowCount() == 0


def test_contract_lot_size_drives_visible_quantity(qtbot):
    window = Window(FixtureSource())
    qtbot.addWidget(window)
    calculator = window.calculator
    calculator.select({"symbol": "NIFTY-SAMPLE", "lot_size": 65, "ltp": 56.9},
                      "2030-01-08", simulated=False)
    assert calculator.quantity.text() == "Qty 65"
    assert calculator.values[2].text() == "+₹3,250.00"
    calculator.lots.setValue(2)
    assert calculator.quantity.text() == "Qty 130"
    assert calculator.values[2].text() == "+₹6,500.00"
