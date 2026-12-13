"""GUI for scanprofiler og historikk (Fase 6, kap. 13 og 14).

Inneholder ingen skannelogikk: profiler administreres via
`profiles.profile_manager.ProfileManager` og historikk vises fra
`ScanHistoryRepository`.
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.logging_setup import get_logger
from database.database import Database
from database.repositories import ScanHistoryRepository
from gui.extension_filter import ExtensionFilterDialog
from profiles.profile_manager import (
    ProfileError,
    ProfileManager,
    ScanProfile,
    default_settings,
)

logger = get_logger("gui_profiles")


class ProfileDialog(QDialog):
    """Dialog for å opprette eller redigere en scanprofil."""

    def __init__(self, parent=None, profile: ScanProfile | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            "Rediger scanprofil" if profile else "Ny scanprofil"
        )
        self._profile = profile
        form = QFormLayout(self)

        self._name_edit = QLineEdit(profile.name if profile else "")
        self._desc_edit = QLineEdit(profile.description if profile else "")
        settings = profile.settings if profile else default_settings()
        self._sources_edit = QLineEdit(
            "\n".join(s.get("location", "") for s in settings.get("sources", []))
        )
        self._exclude_edit = QLineEdit(
            ", ".join(settings.get("exclude_dirs", []))
        )
        self._include_dirs_edit = QPlainTextEdit(
            "\n".join(settings.get("include_dirs") or [])
        )
        self._exclude_extensions = set(
            settings.get("exclude_extensions", [])
        )
        self._exclude_extensions_button = QPushButton(
            "Velg filtyper som skal ignoreres ..."
        )
        self._exclude_extensions_button.clicked.connect(
            self._on_choose_excluded_extensions
        )
        self._exclude_extensions_summary = QLabel()
        self._update_excluded_extensions_summary()
        self._types_edit = QLineEdit(
            ", ".join(settings.get("file_types", []))
        )
        self._mode_edit = QLineEdit(settings.get("scan_mode", "metadata"))
        self._hidden_check = QCheckBox("Inkluder skjulte filer")
        self._hidden_check.setChecked(bool(settings.get("include_hidden", False)))

        form.addRow("Navn:", self._name_edit)
        form.addRow("Beskrivelse:", self._desc_edit)
        form.addRow("Kilder (én per linje):", self._sources_edit)
        form.addRow("Ekskluderte mapper (kommaseparert):", self._exclude_edit)
        form.addRow(
            "Bare skann disse undermappene (én per linje; tom = alle):",
            self._include_dirs_edit,
        )
        extensions_row = QHBoxLayout()
        extensions_row.addWidget(self._exclude_extensions_button)
        extensions_row.addWidget(self._exclude_extensions_summary)
        form.addRow("Ignorer filtyper:", extensions_row)
        form.addRow("Filtypefilter (kommaseparert, tom = alle):", self._types_edit)
        form.addRow("Skannemodus:", self._mode_edit)
        form.addRow(self._hidden_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def build_profile(self) -> ScanProfile:
        settings = default_settings()
        settings["sources"] = [
            {"location": line.strip()}
            for line in self._sources_edit.text().splitlines()
            if line.strip()
        ]
        settings["exclude_dirs"] = [
            part.strip()
            for part in self._exclude_edit.text().split(",")
            if part.strip()
        ]
        settings["include_dirs"] = [
            part.strip().replace("\\", "/").strip("/")
            for part in self._include_dirs_edit.toPlainText().splitlines()
            if part.strip()
        ] or None
        settings["exclude_extensions"] = sorted(self._exclude_extensions)
        settings["file_types"] = [
            part.strip().lower().lstrip(".")
            for part in self._types_edit.text().split(",")
            if part.strip()
        ]
        settings["scan_mode"] = self._mode_edit.text().strip() or "metadata"
        settings["include_hidden"] = self._hidden_check.isChecked()

        if self._profile is not None:
            return ScanProfile(
                name=self._name_edit.text().strip(),
                description=self._desc_edit.text().strip(),
                settings=settings,
                active=self._profile.active,
                profile_id=self._profile.profile_id,
            )
        return ScanProfile(
            name=self._name_edit.text().strip(),
            description=self._desc_edit.text().strip(),
            settings=settings,
        )

    def _on_choose_excluded_extensions(self) -> None:
        dialog = ExtensionFilterDialog(
            self._exclude_extensions, parent=self
        )
        if dialog.exec() == QDialog.Accepted:
            self._exclude_extensions = dialog.excluded_extensions
            self._update_excluded_extensions_summary()

    def _update_excluded_extensions_summary(self) -> None:
        self._exclude_extensions_summary.setText(
            f"{len(self._exclude_extensions)} valgt"
            if self._exclude_extensions
            else "Ingen"
        )


class ProfilePanel(QWidget):
    """Profilbehandling: liste, opprett, rediger, kopier, aktiver/deaktiver, kjør."""

    def __init__(self, db: Database, on_run, parent=None) -> None:
        super().__init__(parent)
        self._db = db
        self._manager = ProfileManager(db)
        self._on_run = on_run  # callback(profile: ScanProfile)

        layout = QVBoxLayout(self)
        self._list = QListWidget()
        layout.addWidget(self._list)

        row = QHBoxLayout()
        for text, handler in (
            ("Ny …", self._on_new),
            ("Rediger", self._on_edit),
            ("Kopier", self._on_copy),
            ("Aktiver", lambda: self._on_set_active(True)),
            ("Deaktiver", lambda: self._on_set_active(False)),
            ("Slett", self._on_delete),
            ("Kjør", self._on_run_selected),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(handler)
            row.addWidget(btn)
        layout.addLayout(row)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        self.refresh()

    # -- liste ---------------------------------------------------------------

    def refresh(self) -> None:
        self._list.clear()
        for profile in self._manager.list_all():
            state = "aktiv" if profile.active else "inaktiv"
            item = QListWidgetItem(f"{profile.name}  [{state}]")
            item.setData(Qt.UserRole, profile.profile_id)
            self._list.addItem(item)

    def _selected(self) -> ScanProfile | None:
        item = self._list.currentItem()
        if item is None:
            self._status_label.setText("Ingen profil valgt.")
            return None
        return self._manager.get(int(item.data(Qt.UserRole)))

    # -- hendelser -----------------------------------------------------------

    def _on_new(self) -> None:
        dialog = ProfileDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._manager.create(dialog.build_profile())
        except ProfileError as exc:
            self._status_label.setText(f"Feil: {exc.message}")
            return
        self.refresh()
        self._status_label.setText("Profil opprettet.")

    def _on_edit(self) -> None:
        profile = self._selected()
        if profile is None:
            return
        dialog = ProfileDialog(self, profile)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._manager.update(dialog.build_profile())
        except ProfileError as exc:
            self._status_label.setText(f"Feil: {exc.message}")
            return
        self.refresh()
        self._status_label.setText("Profil oppdatert.")

    def _on_copy(self) -> None:
        profile = self._selected()
        if profile is None:
            return
        name, ok = QInputDialog.getText(
            self, "Kopier profil", "Navn på kopien:",
            text=f"{profile.name} (kopi)",
        )
        if not ok or not name.strip():
            return
        try:
            self._manager.copy(int(profile.profile_id), name.strip())
        except ProfileError as exc:
            self._status_label.setText(f"Feil: {exc.message}")
            return
        self.refresh()
        self._status_label.setText(f"Kopierte {profile.name} til {name.strip()}.")

    def _on_set_active(self, active: bool) -> None:
        profile = self._selected()
        if profile is None:
            return
        self._manager.set_active(int(profile.profile_id), active)
        self.refresh()
        self._status_label.setText(
            f"{'Aktiverte' if active else 'Deaktiverte'} {profile.name}."
        )

    def _on_delete(self) -> None:
        profile = self._selected()
        if profile is None:
            return
        answer = QMessageBox.question(
            self, "Slett profil",
            f"Slette profilen «{profile.name}»?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._manager.delete(int(profile.profile_id))
        self.refresh()
        self._status_label.setText(f"Slettet {profile.name}.")

    def _on_run_selected(self) -> None:
        profile = self._selected()
        if profile is None:
            return
        if not profile.active:
            self._status_label.setText("Profilen er deaktivert.")
            return
        self._on_run(profile)


class HistoryPanel(QWidget):
    """Historikk over skanninger og sammenligning over tid (kap. 14)."""

    def __init__(self, db: Database, parent=None) -> None:
        super().__init__(parent)
        self._db = db
        self._history = ScanHistoryRepository(db)

        layout = QVBoxLayout(self)
        self._table = QTableWidget()
        self._table.setColumnCount(7)
        self._table.setHorizontalHeaderLabels(
            ["ID", "Kilde", "Modus", "Status", "Fullstendig",
             "Filer", "Fullført"]
        )
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.itemSelectionChanged.connect(self._on_select)
        layout.addWidget(self._table)

        self._diff_label = QLabel("Velg en fullstendig skanning for å se endringer.")
        self._diff_label.setWordWrap(True)
        layout.addWidget(self._diff_label)
        self._diff_table = QTableWidget()
        self._diff_table.setColumnCount(3)
        self._diff_table.setHorizontalHeaderLabels(
            ["Endring", "Fil", "Detaljer"]
        )
        self._diff_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._diff_table.setVisible(False)
        layout.addWidget(self._diff_table)

        self.refresh()

    def refresh(self) -> None:
        rows = self._history.list_recent(limit=100)
        self._table.setRowCount(len(rows))
        for row_idx, row in enumerate(rows):
            values = (
                row["id"],
                row["display_name"],
                row["mode"],
                row["status"],
                "ja" if row["is_complete"] else "nei",
                f"{row['files_seen']:,}",
                row["finished_at"] or "",
            )
            for col_idx, value in enumerate(values):
                self._table.setItem(
                    row_idx, col_idx, QTableWidgetItem(str(value))
                )

    def _on_select(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        row_idx = items[0].row()
        history_id = int(self._table.item(row_idx, 0).text())
        snapshot = self._history.get(history_id)
        if snapshot is None:
            return
        if not snapshot["is_complete"]:
            self._diff_label.setText(
                "Skanningen er ufullstendig; sammenligning er ikke trygg (kap. 14)."
            )
            self._diff_table.setVisible(False)
            return

        from core.incremental import ChangeKind, diff_scans

        diff = diff_scans(
            self._history, int(snapshot["source_id"]),
            current_files=[
                (row["full_path"], int(row["size_bytes"]),
                 row["modified_at"], row["file_hash"])
                for row in self._history.files_for(history_id)
            ],
            current_is_complete=True,
        )
        if diff is None:
            self._diff_label.setText(
                "Ingen tidligere fullstendig skanning å sammenligne med."
            )
            self._diff_table.setVisible(False)
            return

        self._diff_label.setText(
            f"Endringer siden snapshot {diff.baseline_history_id}: "
            f"{diff.summary()}"
        )
        self._show_diff(diff)

    def _show_diff(self, diff) -> None:
        self._diff_table.setVisible(bool(diff.changes))
        self._diff_table.setRowCount(len(diff.changes))
        for row_idx, change in enumerate(diff.changes):
            details = ""
            if change.kind == ChangeKind.MOVED and change.previous_path:
                details = f"fra {change.previous_path}"
            elif change.size_bytes is not None:
                details = f"{change.size_bytes:,} bytes"
            values = (change.kind.value, change.path, details)
            for col_idx, value in enumerate(values):
                self._diff_table.setItem(
                    row_idx, col_idx, QTableWidgetItem(str(value))
                )