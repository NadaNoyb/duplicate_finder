"""Dialog for excluding common file extensions from a scan."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)


COMMON_EXTENSIONS = {
    "Bilder": (
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp",
        ".heic",
    ),
    "Lyd": (".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".wma"),
    "Video": (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v"),
    "Arkiv": (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"),
    "Dokumenter": (
        ".pdf", ".txt", ".doc", ".docx", ".rtf", ".odt", ".xls", ".xlsx",
        ".ppt", ".pptx",
    ),
}


class ExtensionFilterDialog(QDialog):
    """Choose common file extensions to omit from scanning."""

    def __init__(
        self,
        excluded_extensions: set[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Velg filtyper som skal ignoreres")
        self._excluded_extensions: set[str] = set()
        excluded = {
            extension.casefold()
            if extension.startswith(".")
            else f".{extension.casefold()}"
            for extension in (excluded_extensions or set())
        }
        self._checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Valgte filtyper hoppes over under skanningen. "
                "Filendelser sammenlignes uten hensyn til store/små bokstaver. "
                "Allerede registrerte filer beholdes i skannecachen."
            )
        )
        for category, extensions in COMMON_EXTENSIONS.items():
            group = QGroupBox(category)
            grid = QGridLayout(group)
            for index, extension in enumerate(extensions):
                check = QCheckBox(extension)
                check.setChecked(extension in excluded)
                self._checks[extension] = check
                grid.addWidget(check, index // 4, index % 4)
            layout.addWidget(group)

        controls = QHBoxLayout()
        self._all_button = QPushButton("Merk alle")
        self._all_button.clicked.connect(self._select_all)
        self._none_button = QPushButton("Fjern alle")
        self._none_button.clicked.connect(self._select_none)
        controls.addWidget(self._all_button)
        controls.addWidget(self._none_button)
        controls.addStretch()
        layout.addLayout(controls)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self._accept_selection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def excluded_extensions(self) -> set[str]:
        return set(self._excluded_extensions)

    def _select_all(self) -> None:
        for check in self._checks.values():
            check.setChecked(True)

    def _select_none(self) -> None:
        for check in self._checks.values():
            check.setChecked(False)

    def _accept_selection(self) -> None:
        self._excluded_extensions = {
            extension
            for extension, check in self._checks.items()
            if check.isChecked()
        }
        self.accept()
