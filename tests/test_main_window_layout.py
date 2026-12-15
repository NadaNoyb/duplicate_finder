from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QTabWidget

from database.database import Database
from gui.main_window import MainWindow

_APP = QApplication.instance() or QApplication([])


def test_main_window_separates_scan_and_results_tabs():
    db = Database(":memory:")
    db.connect()
    db.migrate()
    window = MainWindow(db)

    tabs = window.centralWidget().findChild(QTabWidget)

    assert tabs is not None
    assert [tabs.tabText(index) for index in range(tabs.count())] == [
        "Skann",
        "Resultater",
        "Profiler",
        "Historikk",
        "Lagring",
        "Opprydding",
    ]
    assert window._folder_edit.parentWidget() is tabs.widget(0)
    assert window._dashboard_label.parentWidget() is tabs.widget(1)

    window.close()
    db.close()
