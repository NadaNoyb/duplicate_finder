"""GUI for sikker opprydding av duplikater (kap. 17).

Viser bekreftede duplikatgrupper og mulige språkvarianter. Språkvarianter
er ikke forhåndsmerket for sletting. Hver sletting krever et eksplisitt
brukervalg og bekreftelsesdialog, og alle handlinger logges.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from analysis.storage_analyzer import format_bytes
from app.logging_setup import get_logger
from core.candidates import Category, CandidateFile, analyze_candidates
from core.cleanup import CleanupFile, CleanupGroup, build_cleanup_groups
from core.scan_jobs import create_source_for_scan
from database.database import Database
from database.repositories import DuplicateGroupRepository, FileRepository
from sources.base_source import BaseSource, SourceError

logger = get_logger("cleanup")

_KEEP_COLOR = Qt.GlobalColor.darkGreen
_DELETE_COLOR = Qt.GlobalColor.darkRed
_REVIEW_COLOR = Qt.GlobalColor.darkYellow


class _CleanupTableWidget(QTableWidget):
    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space:
            row = self.currentRow()
            check_item = self.item(row, 0)
            if (
                check_item is not None
                and check_item.flags() & Qt.ItemFlag.ItemIsUserCheckable
            ):
                check_item.setCheckState(
                    Qt.CheckState.Unchecked
                    if check_item.checkState() == Qt.CheckState.Checked
                    else Qt.CheckState.Checked
                )
                event.accept()
                return
        super().keyPressEvent(event)


class _CleanupWorker(QThread):
    completed = Signal(object, object)

    def __init__(
        self, db: Database, files: list[CleanupFile], parent=None
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._files = files

    def run(self) -> None:
        by_source: dict[tuple[str, str], list[CleanupFile]] = {}
        for file in self._files:
            key = (file.source_kind, file.source_location)
            by_source.setdefault(key, []).append(file)

        deleted_file_ids: list[int] = []
        errors: list[str] = []
        for (_source_kind, location), files in by_source.items():
            try:
                source: BaseSource = create_source_for_scan(self._db, location)
                source.connect()
            except (OSError, SourceError, ValueError) as exc:
                errors.extend(f"{file.full_path}: {exc}" for file in files)
                continue

            try:
                for file in files:
                    relative_path = Path(file.relative_path.replace("\\", "/"))
                    try:
                        source.delete_file(relative_path)
                    except (OSError, SourceError, ValueError) as exc:
                        errors.append(f"{file.full_path}: {exc}")
                    else:
                        deleted_file_ids.append(file.file_id)
            finally:
                source.disconnect()

        self.completed.emit(deleted_file_ids, errors)


class CleanupPanel(QWidget):
    """Oppryddingspanel: velg duplikater å slette med forslag fra programmet."""

    files_deleted = Signal()

    def __init__(self, db: Database, parent=None) -> None:
        super().__init__(parent)
        self._db = db
        self._repo = DuplicateGroupRepository(db)
        self._groups = []  # list[CleanupGroup]
        self._delete_worker: _CleanupWorker | None = None
        self._pending_delete_files: list[CleanupFile] = []

        layout = QVBoxLayout(self)
        self._summary_label = QLabel(
            "Trykk «Oppdater» for å hente duplikater og mulige språkvarianter."
        )
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)

        row = QHBoxLayout()
        self._refresh_btn = QPushButton("Oppdater")
        self._refresh_btn.clicked.connect(self.refresh)
        self._select_suggested_btn = QPushButton(
            "Merk eldre kopier (behold nyeste)"
        )
        self._select_suggested_btn.clicked.connect(self._on_select_suggested)
        self._delete_btn = QPushButton("Slett merkede filer …")
        self._delete_btn.clicked.connect(self._on_delete)
        row.addWidget(self._refresh_btn)
        row.addWidget(self._select_suggested_btn)
        row.addStretch()
        row.addWidget(self._delete_btn)
        layout.addLayout(row)

        self._table = _CleanupTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(
            ["Gruppe", "Fil", "Mappe", "Kilde", "Endret", "Forslag"]
        )
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch
        )
        layout.addWidget(self._table)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

    @property
    def is_deleting(self) -> bool:
        return self._delete_worker is not None

    # -- data ---------------------------------------------------------------

    def refresh(self) -> None:
        """Last bekreftede duplikater og språkvariantkandidater."""
        rows = self._repo.confirmed_with_files()
        by_group: dict[int, tuple[str, list[CleanupFile]]] = {}
        for row in rows:
            entry = by_group.setdefault(
                int(row["group_id"]), (row["explanation"] or "", [])
            )
            entry[1].append(
                CleanupFile(
                    file_id=int(row["file_id"]),
                    full_path=row["full_path"],
                    relative_path=row["relative_path"],
                    file_name=row["file_name"],
                    size_bytes=int(row["size_bytes"]),
                    modified_at=row["modified_at"],
                    source_name=row["source_name"],
                    source_kind=row["source_kind"],
                    source_location=row["source_location"],
                )
            )
        confirmed_groups = build_cleanup_groups(
            [(gid, expl, files) for gid, (expl, files) in by_group.items()]
        )
        confirmed_file_ids = {
            file.file_id for group in confirmed_groups for file in group.files
        }

        file_rows = self._db.connection.execute(
            "SELECT f.id, f.full_path, f.relative_path, f.file_name,"
            " f.size_bytes, f.modified_at, s.display_name AS source_name,"
            " s.kind AS source_kind, s.location AS source_location"
            " FROM files f JOIN sources s ON s.id = f.source_id"
        ).fetchall()
        cleanup_files = {
            int(row["id"]): CleanupFile(
                file_id=int(row["id"]),
                full_path=row["full_path"],
                relative_path=row["relative_path"],
                file_name=row["file_name"],
                size_bytes=int(row["size_bytes"]),
                modified_at=row["modified_at"],
                source_name=row["source_name"],
                source_kind=row["source_kind"],
                source_location=row["source_location"],
            )
            for row in file_rows
        }
        analysis = analyze_candidates(
            [
                CandidateFile(
                    file_id=file_id,
                    file_name=file.file_name,
                    size_bytes=file.size_bytes,
                    relative_path=file.relative_path,
                )
                for file_id, file in cleanup_files.items()
            ]
        )
        language_groups = []
        for candidate_group in analysis.groups:
            if candidate_group.category != Category.LANGUAGE_VARIANT:
                continue
            if all(
                file.file_id in confirmed_file_ids
                for file in candidate_group.files
            ):
                continue
            files = sorted(
                (
                    cleanup_files[file.file_id]
                    for file in candidate_group.files
                ),
                key=lambda file: (file.modified_at or "", -file.file_id),
                reverse=True,
            )
            language_groups.append(
                CleanupGroup(
                    group_id=None,
                    explanation="; ".join(candidate_group.explanations),
                    files=files,
                    category=Category.LANGUAGE_VARIANT.value,
                )
            )
        self._groups = confirmed_groups + language_groups
        self._show()

    def _show(self) -> None:
        total_files = sum(len(g.files) for g in self._groups)
        confirmed_count = sum(
            group.category == "confirmed" for group in self._groups
        )
        language_count = len(self._groups) - confirmed_count
        summary = (
            f"🧹 {confirmed_count} bekreftede duplikatgrupper · "
            f"{language_count} mulige språkvariantgrupper · {total_files} filer."
        )
        if confirmed_count:
            summary += " Nyeste fil foreslås beholdt i bekreftede grupper."
        if language_count:
            summary += (
                " Språkvariantene er basert på filnavn, ikke innhold; "
                "kontroller dem før sletting."
            )
        self._summary_label.setText(summary)

        self._table.setRowCount(0)
        language_index = 0
        for group in self._groups:
            keep = group.files[0] if group.files else None
            is_confirmed = group.category == "confirmed"
            if not is_confirmed:
                language_index += 1
            for file in group.files:
                row_idx = self._table.rowCount()
                self._table.insertRow(row_idx)
                is_keep = (
                    keep is not None and file.file_id == keep.file_id
                )
                suggestion = (
                    "Behold (nyest)"
                    if is_keep
                    else "Kan slettes"
                    if is_confirmed
                    else "Eldre variant (vurder)"
                )
                group_label = (
                    f"#{group.group_id} ({format_bytes(group.size_bytes)})"
                    if is_confirmed
                    else f"Mulig språkvariant #{language_index}"
                )
                values = (
                    group_label,
                    file.file_name,
                    file.relative_path,
                    file.source_name,
                    file.modified_at or "ukjent",
                    suggestion,
                )
                for col_idx, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if col_idx == 5:
                        item.setForeground(
                            _KEEP_COLOR
                            if is_keep
                            else _DELETE_COLOR
                            if is_confirmed
                            else _REVIEW_COLOR
                        )
                    self._table.setItem(row_idx, col_idx, item)
                # Slettevalg i første kolonne: avkryssingsbar rad.
                check_item = QTableWidgetItem()
                check_item.setFlags(
                    Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                check_item.setCheckState(Qt.CheckState.Unchecked)
                check_item.setData(Qt.ItemDataRole.UserRole, file.file_id)
                check_item.setData(
                    Qt.ItemDataRole.UserRole + 1, group.category
                )
                check_item.setData(Qt.ItemDataRole.UserRole + 2, is_keep)
                self._table.setItem(row_idx, 0, check_item)

    # -- hendelser -----------------------------------------------------------

    def _on_select_suggested(self) -> None:
        """Merk eldre filer i alle grupper, men behold nyeste dato."""
        latest_file_ids = {
            int(item.data(Qt.ItemDataRole.UserRole))
            for row_idx in range(self._table.rowCount())
            if (item := self._table.item(row_idx, 0)) is not None
            and bool(item.data(Qt.ItemDataRole.UserRole + 2))
        }
        for row_idx in range(self._table.rowCount()):
            item = self._table.item(row_idx, 0)
            if item is None:
                continue
            file_id = int(item.data(Qt.ItemDataRole.UserRole))
            is_keep = file_id in latest_file_ids
            item.setCheckState(
                Qt.CheckState.Unchecked if is_keep else Qt.CheckState.Checked
            )
        selected_file_ids = {
            int(item.data(Qt.ItemDataRole.UserRole))
            for row_idx in range(self._table.rowCount())
            if (item := self._table.item(row_idx, 0)) is not None
            and item.checkState() == Qt.CheckState.Checked
        }
        self._status_label.setText(
            f"Merket {len(selected_file_ids)} eldre filer; nyeste dato beholdes."
            if self._table.rowCount()
            else "Ingen grupper å merke."
        )

    def _selected_files(self) -> list[CleanupFile]:
        selected_ids = []
        seen_ids = set()
        for row_idx in range(self._table.rowCount()):
            item = self._table.item(row_idx, 0)
            if item is None or item.checkState() != Qt.CheckState.Checked:
                continue
            file_id = int(item.data(Qt.ItemDataRole.UserRole))
            if file_id not in seen_ids:
                selected_ids.append(file_id)
                seen_ids.add(file_id)
        files_by_id = {
            file.file_id: file for group in self._groups for file in group.files
        }
        return [
            files_by_id[file_id]
            for file_id in selected_ids
            if file_id in files_by_id
        ]

    def _on_delete(self) -> None:
        selected = self._selected_files()
        if not selected:
            self._status_label.setText("Ingen filer er merket for sletting.")
            return

        total_bytes = sum(f.size_bytes for f in selected)
        listing = "\n".join(f"  • {f.full_path}" for f in selected[:20])
        if len(selected) > 20:
            listing += f"\n  … og {len(selected) - 20} til"
        language_file_ids = {
            file.file_id
            for group in self._groups
            if group.category == Category.LANGUAGE_VARIANT.value
            for file in group.files
        }
        selected_language_count = sum(
            file.file_id in language_file_ids for file in selected
        )
        warning = (
            "\n\nSpråkvariantforslag er basert på filnavn, ikke kontroll av "
            "innhold."
            if selected_language_count
            else ""
        )
        answer = QMessageBox.question(
            self,
            "Bekreft sletting",
            f"Følgende {len(selected)} filer ({format_bytes(total_bytes)}) "
            f"slettes permanent:\n\n{listing}{warning}\n\nEr du sikker?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._pending_delete_files = selected
        self._refresh_btn.setEnabled(False)
        self._select_suggested_btn.setEnabled(False)
        self._delete_btn.setEnabled(False)
        self._status_label.setText(f"Sletter {len(selected)} valgte filer ...")
        self._delete_worker = _CleanupWorker(self._db, selected, parent=self)
        self._delete_worker.completed.connect(self._on_delete_completed)
        self._delete_worker.start()

    def _on_delete_completed(
        self, deleted_file_ids: list[int], errors: list[str]
    ) -> None:
        deleted_files = [
            file
            for file in self._pending_delete_files
            if file.file_id in deleted_file_ids
        ]
        FileRepository(self._db).delete_by_ids(deleted_file_ids)
        for f in deleted_files:
            logger.info("Opprydding: valgt sletting av %s", f.full_path)
        self._delete_worker = None
        self._pending_delete_files = []
        self._refresh_btn.setEnabled(True)
        self._select_suggested_btn.setEnabled(True)
        self._delete_btn.setEnabled(True)
        total_bytes = sum(file.size_bytes for file in deleted_files)
        self._status_label.setText(
            f"Slettet {len(deleted_files)} filer ({format_bytes(total_bytes)})."
            if not errors
            else f"Slettet {len(deleted_files)} filer, men {len(errors)} feilet."
        )
        self.refresh()
        if deleted_file_ids:
            self.files_deleted.emit()
        if errors:
            QMessageBox.warning(
                self, "Sletting fullført med feil", "\n".join(errors[:10])
            )