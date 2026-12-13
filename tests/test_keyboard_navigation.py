from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTableWidgetItem

from database.database import Database
from gui.cleanup_view import _CleanupTableWidget
from gui.network_browser import NetworkBrowserDialog

_APP = QApplication.instance() or QApplication([])


def test_space_toggles_cleanup_file_selection() -> None:
    table = _CleanupTableWidget()
    table.setRowCount(1)
    table.setColumnCount(2)
    check_item = QTableWidgetItem()
    check_item.setFlags(
        Qt.ItemFlag.ItemIsEnabled
        | Qt.ItemFlag.ItemIsSelectable
        | Qt.ItemFlag.ItemIsUserCheckable
    )
    check_item.setCheckState(Qt.CheckState.Unchecked)
    table.setItem(0, 0, check_item)
    table.setItem(0, 1, QTableWidgetItem("example.bin"))
    table.setCurrentCell(0, 1)
    table.setFocus()

    QTest.keyClick(table, Qt.Key.Key_Space)

    assert check_item.checkState() == Qt.CheckState.Checked
    QTest.keyClick(table, Qt.Key.Key_Space)
    assert check_item.checkState() == Qt.CheckState.Unchecked


def test_smb_browser_keyboard_enters_and_goes_up(
    monkeypatch,
) -> None:
    db = Database(":memory:")
    db.connect()
    db.migrate()
    dialog = NetworkBrowserDialog(db, "smb://nas/share/parent")
    dialog._directories.addItems(["First", "Second"])
    dialog._directories.setCurrentRow(0)
    loads: list[str] = []
    monkeypatch.setattr(
        dialog,
        "_load_directory",
        lambda: loads.append(dialog._location_edit.text()),
    )
    dialog._directories.setFocus()

    QTest.keyClick(dialog._directories, Qt.Key.Key_Return)
    assert loads[-1] == "smb://nas/share/parent/First"

    QTest.keyClick(dialog._directories, Qt.Key.Key_Backspace)
    assert loads[-1] == "smb://nas/share/parent"

    QTest.keyClick(dialog._directories, Qt.Key.Key_Down)
    assert dialog._directories.currentRow() == 1
    dialog.close()
    db.close()
