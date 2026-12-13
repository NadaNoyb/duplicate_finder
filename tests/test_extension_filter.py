from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from gui.extension_filter import ExtensionFilterDialog

_APP = QApplication.instance() or QApplication([])


def test_extension_filter_dialog_returns_selected_extensions():
    dialog = ExtensionFilterDialog({".png"})

    assert dialog._checks[".png"].isChecked()
    assert not dialog._checks[".mp3"].isChecked()
    dialog._checks[".png"].setChecked(False)
    dialog._checks[".mp3"].setChecked(True)
    dialog._accept_selection()

    assert dialog.excluded_extensions == {".mp3"}
