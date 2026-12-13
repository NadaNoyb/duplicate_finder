"""Dialog for browsing directories on an SMB2/SMB3 share."""

from __future__ import annotations

import sqlite3

import keyring.errors
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from app.logging_setup import get_logger
from database.database import Database
from database.repositories import SourceRepository
from security.credentials import CredentialStore, smb_account
from sources.base_source import SourceError
from sources.smb_source import SmbSource

logger = get_logger("network_browser")


class _DirectoryListWidget(QListWidget):
    go_up_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Backspace:
            self.go_up_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def parse_smb_browser_location(location: str) -> tuple[str, str, str]:
    """Return host, share, and subfolder from an smb:// location."""
    if not location.startswith("smb://"):
        raise ValueError("Adressen må starte med smb://.")

    parts = location.removeprefix("smb://").split("/", 2)
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise ValueError("Bruk adressen smb://nas/deling[/undermappe].")

    host, share = parts[0], parts[1]
    subfolder = parts[2].strip("/") if len(parts) == 3 else ""
    if any(part in (".", "..") for part in subfolder.split("/") if part):
        raise ValueError("Adressen kan ikke gå utenfor den delte mappen.")
    return host, share, subfolder


def _format_location(host: str, share: str, subfolder: str) -> str:
    location = f"smb://{host}/{share}"
    return f"{location}/{subfolder}" if subfolder else location


class _DirectoryListingWorker(QThread):
    directories_loaded = Signal(object)
    error_occurred = Signal(str)

    def __init__(
        self,
        host: str,
        share: str,
        subfolder: str,
        username: str | None,
        password: str | None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._source = SmbSource(
            host=host,
            share=share,
            username=username,
            password=password,
            subfolder=subfolder,
        )

    def run(self) -> None:
        try:
            self._source.connect()
            entries = self._source.list_entries(self._source.get_scan_root())
            directories = sorted(
                (
                    entry.name
                    for entry in entries
                    if entry.is_dir and not entry.is_symlink
                ),
                key=str.casefold,
            )
            self.directories_loaded.emit(directories)
        except (SourceError, OSError, ValueError) as exc:
            self.error_occurred.emit(str(exc))
        except Exception as exc:
            self.error_occurred.emit(f"SMB-tilkoblingen feilet: {exc}")
        finally:
            self._source.disconnect()


class NetworkBrowserDialog(QDialog):
    """Let the user navigate a share and choose a directory to scan."""

    def __init__(
        self,
        db: Database,
        initial_location: str = "",
        initial_username: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bla gjennom nettverksmappe (SMB2/SMB3)")
        self.resize(560, 440)
        self._worker: _DirectoryListingWorker | None = None
        self._db = db
        self._pending_directories: list[str] | None = None
        self._pending_error: str | None = None
        self._current_location = ""

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Lagrede SMB-tilkoblinger:"))
        self._saved_connections = QComboBox()
        self._saved_connections.addItem("Velg lagret tilkobling …", None)
        layout.addWidget(self._saved_connections)

        layout.addWidget(QLabel("Adresse til NAS og delt mappe:"))

        self._location_edit = QLineEdit(initial_location)
        self._location_edit.setPlaceholderText("smb://nas.local/deling/undermappe")
        self._location_edit.returnPressed.connect(self._load_directory)
        self._location_edit.textChanged.connect(self._invalidate_listing)
        layout.addWidget(self._location_edit)

        form = QHBoxLayout()
        self._username_edit = QLineEdit(initial_username or "")
        self._username_edit.setPlaceholderText("Brukernavn (valgfritt)")
        self._username_edit.textChanged.connect(self._invalidate_listing)
        self._password_edit = QLineEdit()
        self._password_edit.setPlaceholderText("Passord (valgfritt)")
        self._password_edit.setEchoMode(QLineEdit.Password)
        self._password_edit.textChanged.connect(self._invalidate_listing)
        form.addWidget(self._username_edit)
        form.addWidget(self._password_edit)
        layout.addLayout(form)

        controls = QHBoxLayout()
        self._open_button = QPushButton("Koble til / vis mapper")
        self._open_button.clicked.connect(self._load_directory)
        self._up_button = QPushButton("Gå opp")
        self._up_button.clicked.connect(self._go_up)
        controls.addWidget(self._open_button)
        controls.addWidget(self._up_button)
        controls.addStretch()
        layout.addLayout(controls)

        self._directories = _DirectoryListWidget()
        self._directories.itemActivated.connect(self._enter_directory)
        self._directories.go_up_requested.connect(self._go_up)
        layout.addWidget(self._directories)

        self._status_label = QLabel(
            "Skriv inn en SMB-adresse med delingsnavn, og vis mapper."
        )
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        actions = QHBoxLayout()
        actions.addStretch()
        self._select_button = QPushButton("Bruk denne mappen")
        self._select_button.setEnabled(False)
        self._select_button.clicked.connect(self._select_directory)
        self._save_connection_button = QPushButton("Lagre tilkobling")
        self._save_connection_button.setEnabled(False)
        self._save_connection_button.clicked.connect(self._save_connection)
        self._close_button = QPushButton("Lukk")
        self._close_button.clicked.connect(self.reject)
        actions.addWidget(self._save_connection_button)
        actions.addWidget(self._select_button)
        actions.addWidget(self._close_button)
        layout.addLayout(actions)
        self._saved_connections.currentIndexChanged.connect(
            self._on_saved_connection_selected
        )
        self._populate_saved_connections()

    @property
    def selected_location(self) -> str:
        return self._current_location

    @property
    def selected_username(self) -> str | None:
        return self._username_edit.text().strip() or None

    def _populate_saved_connections(self) -> None:
        self._saved_connections.blockSignals(True)
        self._saved_connections.clear()
        self._saved_connections.addItem("Velg lagret tilkobling …", None)
        for row in SourceRepository(self._db).list_smb_sources():
            try:
                host, share, subfolder = parse_smb_browser_location(row["location"])
            except ValueError as exc:
                logger.warning(
                    "Ignorerer ugyldig lagret SMB-adresse %s: %s",
                    row["location"], exc,
                )
                continue
            if subfolder:
                continue
            location = _format_location(host, share, "")
            self._saved_connections.addItem(
                f"{row['display_name']} — {location}",
                (location, row["username"]),
            )
        self._saved_connections.blockSignals(False)

    def _on_saved_connection_selected(self, index: int) -> None:
        connection = self._saved_connections.itemData(index)
        if connection is None:
            return
        location, username = connection
        host, share, _ = parse_smb_browser_location(location)
        self._location_edit.setText(location)
        self._username_edit.setText(username or "")
        password = CredentialStore().get_password(
            smb_account(host, share, username)
        )
        self._password_edit.setText(password or "")
        self._status_label.setText(
            "Lagret tilkobling lastet. Koble til for å bla gjennom mapper."
        )

    def _load_directory(self) -> None:
        try:
            host, share, subfolder = parse_smb_browser_location(
                self._location_edit.text().strip()
            )
        except ValueError as exc:
            self._status_label.setText(str(exc))
            return

        username = self._username_edit.text().strip() or None
        account = smb_account(host, share, username)
        password = (
            self._password_edit.text() or CredentialStore().get_password(account)
        )
        self._current_location = _format_location(host, share, subfolder)
        self._location_edit.setText(self._current_location)
        self._directories.clear()
        self._select_button.setEnabled(False)
        self._status_label.setText(f"Kobler til {self._current_location} ...")
        self._set_busy(True)

        self._pending_directories = None
        self._pending_error = None
        self._worker = _DirectoryListingWorker(
            host, share, subfolder, username, password, parent=self
        )
        self._worker.directories_loaded.connect(self._on_directories_loaded)
        self._worker.error_occurred.connect(self._on_listing_error)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_directories_loaded(self, directories: list[str]) -> None:
        self._pending_directories = directories

    def _on_listing_error(self, message: str) -> None:
        self._pending_error = message

    def _invalidate_listing(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._pending_directories = None
        self._select_button.setEnabled(False)
        self._save_connection_button.setEnabled(False)

    def _on_worker_finished(self) -> None:
        self._set_busy(False)
        if self._pending_error is not None:
            self._status_label.setText(
                f"Kunne ikke bla gjennom SMB-mappen: {self._pending_error}"
            )
            return

        directories = self._pending_directories
        if directories is None:
            self._status_label.setText("Ingen katalogresultater ble mottatt.")
            return

        self._directories.addItems(directories)
        if directories:
            self._directories.setCurrentRow(0)
        self._directories.setFocus()
        self._select_button.setEnabled(True)
        self._save_connection_button.setEnabled(True)
        if directories:
            self._status_label.setText(
                f"{len(directories)} mapper i {self._current_location}. "
                "Piltastene flytter markeringen, Enter/dobbeltklikk åpner en "
                "mappe, og Backspace går opp ett nivå."
            )
        else:
            self._status_label.setText(
                f"Ingen undermapper i {self._current_location}."
            )

    def _go_up(self) -> None:
        try:
            host, share, subfolder = parse_smb_browser_location(
                self._location_edit.text().strip()
            )
        except ValueError as exc:
            self._status_label.setText(str(exc))
            return
        parts = subfolder.split("/") if subfolder else []
        if parts:
            parts.pop()
        self._location_edit.setText(_format_location(host, share, "/".join(parts)))
        self._load_directory()

    def _enter_directory(self, item: QListWidgetItem) -> None:
        location = self._location_edit.text().rstrip("/")
        self._location_edit.setText(f"{location}/{item.text()}")
        self._load_directory()

    def _select_directory(self) -> None:
        try:
            host, share, subfolder = parse_smb_browser_location(
                self._location_edit.text().strip()
            )
            username = self._username_edit.text().strip()
            password = self._password_edit.text()
            if password:
                CredentialStore().set_password(
                    smb_account(host, share, username or None), password
                )
        except (ValueError, keyring.errors.KeyringError) as exc:
            self._status_label.setText(f"Kunne ikke lagre SMB-pålogging: {exc}")
            return

        self._current_location = _format_location(host, share, subfolder)
        self.accept()

    def _save_connection(self) -> None:
        try:
            host, share, _ = parse_smb_browser_location(
                self._location_edit.text().strip()
            )
            username = self._username_edit.text().strip() or None
            password = self._password_edit.text()
            if password:
                CredentialStore().set_password(
                    smb_account(host, share, username), password
                )
            source = SmbSource(host=host, share=share, username=username)
            SourceRepository(self._db).save_smb_connection(
                source.get_source_info(), username
            )
        except (ValueError, keyring.errors.KeyringError, sqlite3.Error) as exc:
            self._status_label.setText(f"Kunne ikke lagre SMB-tilkoblingen: {exc}")
            return

        self._populate_saved_connections()
        self._status_label.setText(
            f"Tilkoblingen til smb://{host}/{share} er lagret."
        )

    def _set_busy(self, busy: bool) -> None:
        self._saved_connections.setEnabled(not busy)
        self._location_edit.setEnabled(not busy)
        self._username_edit.setEnabled(not busy)
        self._password_edit.setEnabled(not busy)
        self._open_button.setEnabled(not busy)
        self._up_button.setEnabled(not busy)
        self._directories.setEnabled(not busy)
        self._select_button.setEnabled(
            not busy and self._pending_directories is not None
        )
        self._save_connection_button.setEnabled(
            not busy and self._pending_directories is not None
        )
        self._close_button.setEnabled(not busy)

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
            return
        super().closeEvent(event)
