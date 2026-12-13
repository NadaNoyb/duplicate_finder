from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from gui.folder_filter import FolderFilterDialog
from sources.local_source import LocalSource

_APP = QApplication.instance() or QApplication([])


def test_folder_filter_returns_selected_directories(tmp_path):
    (tmp_path / "Games").mkdir()
    (tmp_path / "Media").mkdir()
    dialog = FolderFilterDialog(LocalSource(tmp_path))

    assert dialog._worker is not None
    assert dialog._worker.wait(5000)
    _APP.processEvents()

    assert dialog._folders.count() == 2
    dialog._folders.item(0).setCheckState(Qt.CheckState.Unchecked)
    dialog._accept_selection()

    assert dialog.selected_directories == {"Media"}
