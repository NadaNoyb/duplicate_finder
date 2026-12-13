"""Dialog for choosing immediate subfolders to scan recursively."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from sources.base_source import BaseSource, SourceError


class _FolderListWorker(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, source: BaseSource, parent=None) -> None:
        super().__init__(parent)
        self._source = source

    def run(self) -> None:
        try:
            self._source.connect()
            entries = self._source.list_entries(self._source.get_scan_root())
            folders = sorted(
                (
                    entry.name
                    for entry in entries
                    if entry.is_dir and not entry.is_symlink
                ),
                key=str.casefold,
            )
        except (SourceError, OSError, ValueError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Kunne ikke hente undermapper: {exc}")
        else:
            self.loaded.emit(folders)
        finally:
            self._source.disconnect()


class FolderFilterDialog(QDialog):
    """Choose which immediate subfolders to scan, including their contents."""

    def __init__(
        self,
        source: BaseSource,
        selected_directories: set[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Velg mapper som skal skannes")
        self.resize(480, 520)
        self._initial_selection = (
            None
            if selected_directories is None
            else set(selected_directories)
        )
        self._selected_directories: set[str] | None = None
        self._load_succeeded = False
        self._worker: _FolderListWorker | None = _FolderListWorker(
            source, parent=self
        )

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Velg undermapper på dette nivået. Valgte mapper skannes "
                "sammen med alt innhold og alle undermapper. Filer rett i "
                "skanneroten skannes alltid."
            )
        )
        self._folders = QListWidget()
        layout.addWidget(self._folders)

        controls = QHBoxLayout()
        self._all_button = QPushButton("Velg alle")
        self._all_button.clicked.connect(self._select_all)
        self._none_button = QPushButton("Fjern alle")
        self._none_button.clicked.connect(self._select_none)
        controls.addWidget(self._all_button)
        controls.addWidget(self._none_button)
        controls.addStretch()
        layout.addLayout(controls)

        self._status = QLabel("Henter undermapper ...")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        actions = QHBoxLayout()
        actions.addStretch()
        self._accept_button = QPushButton("Bruk mappevalg")
        self._accept_button.setEnabled(False)
        self._accept_button.clicked.connect(self._accept_selection)
        self._cancel_button = QPushButton("Avbryt")
        self._cancel_button.clicked.connect(self.reject)
        actions.addWidget(self._accept_button)
        actions.addWidget(self._cancel_button)
        layout.addLayout(actions)

        self._worker.loaded.connect(self._on_loaded)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @property
    def selected_directories(self) -> set[str] | None:
        return (
            None
            if self._selected_directories is None
            else set(self._selected_directories)
        )

    def _on_loaded(self, folders: list[str]) -> None:
        for folder in folders:
            item = QListWidgetItem(folder)
            item.setFlags(
                item.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
            )
            checked = (
                self._initial_selection is None
                or folder in self._initial_selection
            )
            item.setCheckState(
                Qt.CheckState.Checked
                if checked
                else Qt.CheckState.Unchecked
            )
            self._folders.addItem(item)
        self._status.setText(
            f"{len(folders)} undermapper funnet. Velg mapper eller bruk "
            "«Velg alle»."
        )
        self._load_succeeded = True

    def _on_failed(self, message: str) -> None:
        self._load_succeeded = False
        self._status.setText(f"Kunne ikke hente mapper: {message}")

    def _on_worker_finished(self) -> None:
        self._worker = None
        self._cancel_button.setEnabled(True)
        self._accept_button.setEnabled(self._load_succeeded)

    def _select_all(self) -> None:
        for index in range(self._folders.count()):
            self._folders.item(index).setCheckState(Qt.CheckState.Checked)

    def _select_none(self) -> None:
        for index in range(self._folders.count()):
            self._folders.item(index).setCheckState(Qt.CheckState.Unchecked)

    def _accept_selection(self) -> None:
        selected = {
            self._folders.item(index).text()
            for index in range(self._folders.count())
            if self._folders.item(index).checkState() == Qt.CheckState.Checked
        }
        all_selected = len(selected) == self._folders.count()
        self._selected_directories = None if all_selected else selected
        self.accept()

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
            return
        super().closeEvent(event)
