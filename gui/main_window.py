"""Hovedvindu for Duplicate File Finder (Fase 1).

Inneholder kildevalg, skannekontroller med fremdrift og resultattabell.
GUI-innholdet skal ikke inneholde skannelogikk (kap. 20).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.logging_setup import get_logger
from core.candidates import CandidateAnalysis, CandidateFile, analyze_candidates
from core.hash_jobs import HashWorker
from core.scan_jobs import LocalScanWorker, create_source_for_scan
from database.database import Database
from database.repositories import (
    FileRepository,
    ScanCacheRepository,
    SourceRepository,
)
from gui.cleanup_view import CleanupPanel
from gui.extension_filter import ExtensionFilterDialog
from gui.folder_filter import FolderFilterDialog
from gui.network_browser import (
    NetworkBrowserDialog,
    parse_smb_browser_location,
)
from gui.profiles_view import HistoryPanel, ProfilePanel
from gui.storage_view import StoragePanel
from profiles.profile_manager import ProfileManager, ScanProfile
from sources.base_source import SourceKind

logger = get_logger("gui")


class _CaseInsensitiveTableWidgetItem(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:
        return self.text().casefold() < other.text().casefold()


def _candidate_group_sort_key(group: CandidateGroup) -> tuple[str, str]:
    return min(
        (
            (file.file_name.casefold(), file.relative_path.casefold())
            for file in group.files
        ),
        default=("", ""),
    )


class MainWindow(QMainWindow):
    def __init__(self, db: Database) -> None:
        super().__init__()
        self._db = db
        self._worker: LocalScanWorker | None = None
        self._hash_worker: HashWorker | None = None
        self._scan_cancel_requested = False
        self._file_repo = FileRepository(db)
        self._scan_cache_repo = ScanCacheRepository(db)
        self._profile_manager = ProfileManager(db)
        self._include_dirs: set[str] | None = None
        self._exclude_extensions: set[str] = set()
        self._build_ui()

    # -- oppsett ------------------------------------------------------------

    def _build_ui(self) -> None:
        self.setWindowTitle("Duplicate File Finder")
        self.resize(1000, 650)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        scan_tab = QWidget()
        scan_layout = QVBoxLayout(scan_tab)
        tabs.addTab(scan_tab, "Skann")

        results_tab = QWidget()
        results_layout = QVBoxLayout(results_tab)
        tabs.addTab(results_tab, "Resultater")

        # Rad 1: mappevalg
        row = QHBoxLayout()
        self._folder_edit = QLineEdit()
        self._folder_edit.setPlaceholderText("Velg en mappe å skanne ...")
        self._folder_edit.textChanged.connect(self._reset_folder_selection)
        browse_btn = QPushButton("Velg mappe ...")
        browse_btn.clicked.connect(self._on_browse)
        row.addWidget(self._folder_edit)
        row.addWidget(browse_btn)
        scan_layout.addLayout(row)

        folder_filter_row = QHBoxLayout()
        folder_filter_row.addWidget(QLabel("Ignorer mappenavn:"))
        self._exclude_dirs_edit = QLineEdit()
        self._exclude_dirs_edit.setPlaceholderText(
            "Kommaseparert, f.eks. x86, node_modules"
        )
        self._exclude_dirs_edit.setToolTip(
            "Mapper med disse navnene hoppes over uansett hvor de ligger."
        )
        folder_filter_row.addWidget(self._exclude_dirs_edit)
        self._folder_filter_button = QPushButton("Velg undermapper ...")
        self._folder_filter_button.clicked.connect(self._on_folder_filter)
        folder_filter_row.addWidget(self._folder_filter_button)
        scan_layout.addLayout(folder_filter_row)

        extension_filter_row = QHBoxLayout()
        self._extension_filter_button = QPushButton("Ignorer filtyper ...")
        self._extension_filter_button.setToolTip(
            "Velg vanlige bilde-, lyd-, video-, arkiv- og dokumentfiltyper "
            "som skal hoppes over."
        )
        self._extension_filter_button.clicked.connect(
            self._on_extension_filter
        )
        self._extension_filter_summary = QLabel("Alle filtyper skannes.")
        extension_filter_row.addWidget(self._extension_filter_button)
        extension_filter_row.addWidget(self._extension_filter_summary)
        extension_filter_row.addStretch()
        scan_layout.addLayout(extension_filter_row)

        # Rad 2: alternativer og skannekontroller
        row2 = QHBoxLayout()
        self._hidden_check = QCheckBox("Inkluder skjulte filer")
        self._start_btn = QPushButton("Start skanning")
        self._start_btn.clicked.connect(self._on_start)
        self._pause_btn = QPushButton("Pause")
        self._pause_btn.clicked.connect(self._on_pause)
        self._pause_btn.setEnabled(False)
        self._cancel_btn = QPushButton("Stopp")
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._cancel_btn.setEnabled(False)
        self._hash_btn = QPushButton("Kontroller alle filer (SHA-256)")
        self._hash_btn.clicked.connect(self._on_hash)
        self._smb_btn = QPushButton("Bla gjennom SMB …")
        self._smb_btn.clicked.connect(self._on_browse_smb)
        row2.addWidget(self._hidden_check)
        row2.addStretch()
        row2.addWidget(self._start_btn)
        row2.addWidget(self._pause_btn)
        row2.addWidget(self._cancel_btn)
        row2.addWidget(self._hash_btn)
        row2.addWidget(self._smb_btn)
        scan_layout.addLayout(row2)

        # Fremdrift
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)  # ubestemt fremdrift i fase 1
        self._progress.setVisible(False)
        scan_layout.addWidget(self._progress)
        self._status_label = QLabel("Klar.")
        scan_layout.addWidget(self._status_label)
        scan_layout.addStretch()

        # Dashboard-oppsummering (fase 5, kap. 12.1)
        self._dashboard_label = QLabel("")
        self._dashboard_label.setWordWrap(True)
        results_layout.addWidget(self._dashboard_label)

        # Eksport og søk (fase 5)
        row_export = QHBoxLayout()
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Søk i resultater …")
        self._search_edit.textChanged.connect(self._apply_filter)
        row_export.addWidget(self._search_edit)
        for fmt in ("csv", "json", "html"):
            btn = QPushButton(f"Eksporter {fmt.upper()}")
            btn.clicked.connect(lambda _=False, f=fmt: self._on_export(f))
            row_export.addWidget(btn)
        results_layout.addLayout(row_export)

        maintenance_row = QHBoxLayout()
        maintenance_row.addStretch()
        self._clear_cache_btn = QPushButton("Tøm skannecache …")
        self._clear_cache_btn.clicked.connect(self._on_clear_scan_cache)
        maintenance_row.addWidget(self._clear_cache_btn)
        results_layout.addLayout(maintenance_row)

        # Resultattabell
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(
            ["Filnavn", "Mappe", "Størrelse (bytes)", "Endret", "Kilde", "Status"]
        )
        self._table.setSortingEnabled(True)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        results_layout.addWidget(self._table)

        # Kandidatgrupper (fase 2)
        self._candidates_label = QLabel("Kandidater: –")
        results_layout.addWidget(self._candidates_label)
        self._candidates_table = QTableWidget()
        self._candidates_table.setColumnCount(4)
        self._candidates_table.setHorizontalHeaderLabels(
            ["Gruppe", "Fil", "Størrelse (bytes)", "Forklaring"]
        )
        self._candidates_table.setSortingEnabled(True)
        self._candidates_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._candidates_table.setVisible(False)
        results_layout.addWidget(self._candidates_table)

        # Øvrige arbeidsområder
        self._profile_panel = ProfilePanel(
            self._db, on_run=self._on_run_profile, parent=self
        )
        tabs.addTab(self._profile_panel, "Profiler")

        self._history_panel = HistoryPanel(self._db, parent=self)
        tabs.addTab(self._history_panel, "Historikk")

        self._storage_panel = StoragePanel(self._db, parent=self)
        tabs.addTab(self._storage_panel, "Lagring")

        self._cleanup_panel = CleanupPanel(self._db, parent=self)
        self._cleanup_panel.files_deleted.connect(self._on_cleanup_files_deleted)
        tabs.addTab(self._cleanup_panel, "Opprydding")
        self._cleanup_panel.refresh()

    # -- hendelser ----------------------------------------------------------

    def _on_browse(self) -> None:
        # Qt sin egen dialog (ikke native) er mer pålitelig på
        # Wayland/Flatpak, der native porter noen ganger ikke får fokus.
        dialog = QFileDialog(self, "Velg mappe")
        dialog.setFileMode(QFileDialog.Directory)
        dialog.setOption(QFileDialog.DontUseNativeDialog, True)
        dialog.setOption(QFileDialog.ShowDirsOnly, True)
        current = self._folder_edit.text().strip()
        if current and Path(current).is_dir():
            dialog.setDirectory(current)
        if dialog.exec() == QFileDialog.Accepted:
            paths = dialog.selectedFiles()
            if paths:
                self._folder_edit.setText(paths[0])

    def _exclude_dir_names(self) -> set[str]:
        return {
            name.strip()
            for name in self._exclude_dirs_edit.text().split(",")
            if name.strip()
        }

    def _reset_folder_selection(self) -> None:
        self._include_dirs = None

    def _on_folder_filter(self) -> None:
        location = self._folder_edit.text().strip()
        if not location:
            self._status_label.setText("Velg en skannerot først.")
            return
        try:
            source = create_source_for_scan(self._db, location)
        except (OSError, ValueError) as exc:
            self._status_label.setText(f"Kunne ikke åpne mappestruktur: {exc}")
            return

        dialog = FolderFilterDialog(
            source, selected_directories=self._include_dirs, parent=self
        )
        if dialog.exec() == FolderFilterDialog.Accepted:
            self._include_dirs = dialog.selected_directories
            if self._include_dirs is None:
                self._status_label.setText(
                    "Alle undermapper er valgt for skanning."
                )
            elif not self._include_dirs:
                self._status_label.setText(
                    "Ingen undermapper valgt; bare filer rett i skanneroten "
                    "skannes."
                )
            else:
                self._status_label.setText(
                    f"{len(self._include_dirs)} undermapper valgt; "
                    "valgte mapper skannes rekursivt."
                )

    def _on_extension_filter(self) -> None:
        dialog = ExtensionFilterDialog(self._exclude_extensions, parent=self)
        if dialog.exec() != ExtensionFilterDialog.Accepted:
            return
        self._exclude_extensions = dialog.excluded_extensions
        if self._exclude_extensions:
            extensions = ", ".join(sorted(self._exclude_extensions))
            self._extension_filter_summary.setText(
                f"Ignorerer {len(self._exclude_extensions)} filtyper."
            )
            self._extension_filter_summary.setToolTip(extensions)
        else:
            self._extension_filter_summary.setText("Alle filtyper skannes.")
            self._extension_filter_summary.setToolTip("")

    def _on_start(self) -> None:
        folder = self._folder_edit.text().strip()
        if not folder:
            self._status_label.setText("Ingen mappe valgt.")
            return
        is_smb = folder.startswith("smb://")
        if not is_smb and not Path(folder).is_dir():
            self._status_label.setText("Mappen finnes ikke.")
            return

        self._table.setRowCount(0)
        self._scan_cancel_requested = False
        self._progress.setVisible(True)
        self._start_btn.setEnabled(False)
        self._pause_btn.setEnabled(True)
        self._cancel_btn.setEnabled(True)

        # Informer brukeren hvis en avbrutt jobb blir gjenopptatt (kap. 19).
        from database.repositories import ScanJobRepository, SourceRepository
        resume_note = ""
        try:
            probe = create_source_for_scan(self._db, folder)
            probe.connect()
            source_id = SourceRepository(self._db).get_or_insert(
                probe.get_source_info()
            )
            interrupted = ScanJobRepository(self._db).get_interrupted(source_id)
            if interrupted is not None:
                resume_note = (
                    f" (gjenoptar avbrutt jobb {interrupted['id']})"
                )
            probe.disconnect()
        except Exception:
            pass

        self._status_label.setText("Skanner ..." + resume_note)

        self._worker = LocalScanWorker(
            self._db,
            folder,
            include_hidden=self._hidden_check.isChecked(),
            exclude_dirs=self._exclude_dir_names(),
            include_dirs=self._include_dirs,
            exclude_extensions=self._exclude_extensions,
            source=create_source_for_scan(self._db, folder),
            parent=self,
        )
        self._worker.progress_updated.connect(self._on_progress)
        self._worker.finished_with_result.connect(self._on_finished)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()
        # En avbrutt jobb med checkpoint gjenopptas automatisk ved neste
        # skanning av samme kilde (fase 6-etterslep, kap. 19).

    def _on_pause(self) -> None:
        if self._worker is None:
            return
        if self._pause_btn.text() == "Pause":
            self._worker.pause()
            self._pause_btn.setText("Fortsett")
            self._status_label.setText("Pause.")
        else:
            self._worker.resume()
            self._pause_btn.setText("Pause")
            self._status_label.setText("Skanner ...")

    def _on_cancel(self) -> None:
        if self._worker:
            self._scan_cancel_requested = True
            self._worker.cancel()
            self._cancel_btn.setEnabled(False)
            self._status_label.setText("Avbryter ...")
        if self._hash_worker:
            self._hash_worker.cancel()
            self._status_label.setText("Avbryter hashing ...")

    def _on_progress(self, files: int, bytes_seen: int, errors: int,
                     current: str) -> None:
        if self._scan_cancel_requested:
            return
        display_path = current
        if len(display_path) > 80:
            display_path = f"…{display_path[-79:]}"
        self._status_label.setText(
            f"{files} filer, {bytes_seen:,} bytes, {errors} feil – "
            f"{display_path}"
        )
        self._status_label.setToolTip(current)

    def _on_error(self, message: str) -> None:
        self._status_label.setText(f"Feil: {message}")
        self._reset_controls()

    def _on_finished(self, success: bool, summary: str) -> None:
        self._status_label.setText(
            ("Skanning fullført: " if success else "Skanning avbrutt: ") + summary
        )
        self._reset_controls()
        self._load_results()
        self._load_candidates()
        self._update_dashboard()
        self._cleanup_panel.refresh()
        self._history_panel.refresh()

    def _on_cleanup_files_deleted(self) -> None:
        self._load_results()
        self._load_candidates()
        self._update_dashboard()
        self._storage_panel.refresh()

    def _on_clear_scan_cache(self) -> None:
        if (
            self._worker is not None
            or self._hash_worker is not None
            or self._cleanup_panel.is_deleting
        ):
            QMessageBox.warning(
                self,
                "Kan ikke tømme skannecache",
                "Vent til pågående skanning, hashing eller sletting er ferdig.",
            )
            return

        answer = QMessageBox.question(
            self,
            "Tøm skannecache",
            "Dette fjerner registrerte filer, hasher og duplikatgrupper fra "
            "programmets database. Kilder, profiler og skannehistorikk beholdes. "
            "Filer på disk og NAS slettes ikke. Vil du fortsette?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self._scan_cache_repo.clear()
        except sqlite3.Error as exc:
            logger.exception("Kunne ikke tømme skannecache")
            self._status_label.setText(f"Kunne ikke tømme skannecache: {exc}")
            QMessageBox.critical(
                self, "Feil ved tømming av skannecache", str(exc)
            )
            return

        self._load_results()
        self._load_candidates()
        self._update_dashboard()
        self._history_panel.refresh()
        self._storage_panel.refresh()
        self._cleanup_panel.refresh()
        self._status_label.setText(
            "Skannecache tømt. Kilder, profiler og historikk er beholdt."
        )

    def _reset_controls(self) -> None:
        self._progress.setVisible(False)
        self._start_btn.setEnabled(True)
        self._pause_btn.setEnabled(False)
        self._pause_btn.setText("Pause")
        self._cancel_btn.setEnabled(False)
        self._scan_cancel_requested = False
        self._worker = None
        # Hash-knappen må også nullstilles; ellers forblir den låst for
        # alltid hvis hashing feiler (kap. 19: GUI-et skal ikke fryse).
        self._hash_btn.setEnabled(True)
        self._hash_worker = None

    # -- resultater ---------------------------------------------------------

    def _load_results(self) -> None:
        rows = self._db.connection.execute(
            "SELECT f.file_name, f.relative_path, f.size_bytes, f.modified_at,"
            " s.display_name, f.check_status"
            " FROM files f JOIN sources s ON s.id = f.source_id"
            " ORDER BY f.file_name"
        ).fetchall()
        self._result_rows = rows
        self._apply_filter()

    def _apply_filter(self) -> None:
        """Filtrer resultattabellen etter søkefeltet (fase 5, kap. 12.4)."""
        needle = self._search_edit.text().strip().casefold()
        rows = [
            row for row in getattr(self, "_result_rows", [])
            if not needle
            or needle in row["file_name"].casefold()
            or needle in row["relative_path"].casefold()
        ]

        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(rows))
        for row_idx, row in enumerate(rows):
            values = (
                row["file_name"],
                str(Path(row["relative_path"]).parent)
                if "/" in row["relative_path"]
                else "(rot)",
                f"{row['size_bytes']:,}",
                row["modified_at"] or "",
                row["display_name"],
                row["check_status"] or "",
            )
            for col_idx, value in enumerate(values):
                item_class = (
                    _CaseInsensitiveTableWidgetItem
                    if col_idx == 0
                    else QTableWidgetItem
                )
                self._table.setItem(
                    row_idx, col_idx, item_class(str(value))
                )
        self._table.setSortingEnabled(True)
        self._table.sortItems(0, Qt.SortOrder.AscendingOrder)

    # -- dashboard og eksport (fase 5) -----------------------------------------

    def _update_dashboard(self) -> None:
        """Oppsummering iht. kap. 12.1."""
        conn = self._db.connection
        file_count = conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"]
        source_count = conn.execute(
            "SELECT COUNT(*) AS n FROM sources"
        ).fetchone()["n"]
        group_count = conn.execute(
            "SELECT COUNT(*) AS n FROM duplicate_groups"
        ).fetchone()["n"]
        confirmed = conn.execute(
            "SELECT COUNT(*) AS n FROM duplicate_groups WHERE category = 'confirmed'"
        ).fetchone()["n"]
        families = conn.execute(
            "SELECT COUNT(*) AS n FROM revision_families"
        ).fetchone()["n"]
        last_job = conn.execute(
            "SELECT status, finished_at FROM scan_jobs ORDER BY id DESC LIMIT 1"
        ).fetchone()

        # Frigjørbar plass: kun bekreftede duplikater, antall kopier minus én.
        reclaimable = 0
        groups = conn.execute(
            "SELECT id FROM duplicate_groups WHERE category = 'confirmed'"
        ).fetchall()
        for group in groups:
            members = conn.execute(
                "SELECT f.size_bytes FROM duplicate_group_members m"
                " JOIN files f ON f.id = m.file_id"
                " WHERE m.group_id = ?",
                (group["id"],),
            ).fetchall()
            sizes = {m["size_bytes"] for m in members}
            if len(sizes) == 1 and len(members) > 1:
                reclaimable += sizes.pop() * (len(members) - 1)

        last_scan = "aldri"
        if last_job is not None:
            last_scan = f"{last_job['finished_at'] or 'pågår'} ({last_job['status']})"

        self._dashboard_label.setText(
            f"📊 {file_count} filer · {source_count} kilder · "
            f"{group_count} kandidatgrupper · {confirmed} bekreftede duplikater · "
            f"{families} revisjonsfamilier · "
            f"frigjørbar plass: {reclaimable:,} bytes · "
            f"sist skanning: {last_scan}"
        )

    def _on_export(self, fmt: str) -> None:
        from PySide6.QtWidgets import QFileDialog

        from reports.report import export_report

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Eksporter rapport",
            f"rapport.{fmt}",
            f"{fmt.upper()}-fil (*.{fmt})",
        )
        if not path:
            return
        try:
            export_report(self._db, path)
        except Exception as exc:
            self._status_label.setText(f"Eksport feilet: {exc}")
            return
        self._status_label.setText(f"Rapport eksportert til {path}")

    # -- SMB-kilder (fase 4) ----------------------------------------------------

    def _on_browse_smb(self) -> None:
        """Browse directories in a user-specified SMB2/SMB3 share."""
        initial = self._folder_edit.text().strip()
        if not initial.startswith("smb://"):
            initial = ""
        initial_username = None
        if initial:
            try:
                parse_smb_browser_location(initial)
                initial_username = SourceRepository(self._db).get_username(
                    SourceKind.SMB, initial
                )
            except ValueError:
                initial = ""

        dialog = NetworkBrowserDialog(
            db=self._db,
            initial_location=initial,
            initial_username=initial_username,
            parent=self,
        )
        if dialog.exec() == NetworkBrowserDialog.Accepted:
            location = dialog.selected_location
            try:
                source = create_source_for_scan(
                    self._db, location, username=dialog.selected_username
                )
                SourceRepository(self._db).get_or_insert(
                    source.get_source_info(), username=dialog.selected_username
                )
            except Exception as exc:
                self._status_label.setText(f"Kunne ikke lagre SMB-kilden: {exc}")
                return
            self._folder_edit.setText(location)
            self._status_label.setText(f"Valgt nettverksmappe: {location}")

    # -- profiler (fase 6) ------------------------------------------------------

    def _on_run_profile(self, profile: ScanProfile) -> None:
        """Kjør skanning for en profil: én kilde per profil-entry."""
        sources = profile.settings.get("sources", [])
        if not sources:
            self._status_label.setText(
                f"Profilen «{profile.name}» har ingen kilder."
            )
            return
        location = sources[0].get("location", "")
        if not location:
            self._status_label.setText("Profilen har en kilde uten adresse.")
            return

        self._table.setRowCount(0)
        self._scan_cancel_requested = False
        self._progress.setVisible(True)
        self._start_btn.setEnabled(False)
        self._pause_btn.setEnabled(True)
        self._cancel_btn.setEnabled(True)
        self._status_label.setText(f"Skanner med profil «{profile.name}» ...")

        try:
            source = create_source_for_scan(self._db, location)
            source.connect()
        except Exception as exc:
            self._status_label.setText(f"KildeUtilgjengelig: {exc}")
            self._reset_controls()
            return

        self._worker = LocalScanWorker(
            self._db,
            location,
            include_hidden=bool(profile.settings.get("include_hidden", False)),
            exclude_dirs=set(profile.settings.get("exclude_dirs", [])),
            include_dirs=(
                None
                if profile.settings.get("include_dirs") is None
                else set(profile.settings.get("include_dirs", []))
            ),
            exclude_extensions=set(
                profile.settings.get("exclude_extensions", [])
            ),
            source=source,
            profile_id=profile.profile_id,
            parent=self,
        )
        self._worker.progress_updated.connect(self._on_progress)
        self._worker.finished_with_result.connect(self._on_finished)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    # -- hashing (fase 3) -----------------------------------------------------

    def _on_hash(self) -> None:
        folder = self._folder_edit.text().strip()
        is_smb = folder.startswith("smb://")
        if not folder or (not is_smb and not Path(folder).is_dir()):
            self._status_label.setText("Velg en gyldig mappe først.")
            return
        source = None
        if is_smb:
            try:
                source = create_source_for_scan(self._db, folder)
            except Exception as exc:
                self._status_label.setText(f"KildeUtilgjengelig: {exc}")
                return
        self._hash_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._status_label.setText("Kontrollerer alle filer med SHA-256 ...")
        self._hash_worker = HashWorker(
            self._db, folder, parent=self, source=source
        )
        self._hash_worker.progress_updated.connect(self._on_hash_progress)
        self._hash_worker.finished_with_result.connect(self._on_hash_finished)
        self._hash_worker.error_occurred.connect(self._on_error)
        self._hash_worker.start()

    def _on_hash_progress(self, done: int, total: int, name: str) -> None:
        self._progress.setRange(0, total)
        self._progress.setValue(done)
        self._status_label.setText(f"Hasher {done}/{total}: {name}")

    def _on_hash_finished(self, success: bool, summary: str) -> None:
        self._status_label.setText(
            ("Kontroll fullført: " if success else "Kontroll avbrutt: ") + summary
        )
        self._progress.setVisible(False)
        self._progress.setRange(0, 0)
        self._hash_btn.setEnabled(True)
        self._hash_worker = None
        self._load_results()
        self._load_candidates()
        self._update_dashboard()
        self._cleanup_panel.refresh()

    # -- kandidater (fase 2) --------------------------------------------------

    def _load_candidates(self) -> None:
        """Kjør kandidatanalysen og vis gruppene i egen tabell."""
        rows = self._db.connection.execute(
            "SELECT id, file_name, size_bytes, relative_path FROM files"
        ).fetchall()
        files = [
            CandidateFile(
                file_id=int(row["id"]),
                file_name=row["file_name"],
                size_bytes=int(row["size_bytes"]),
                relative_path=row["relative_path"],
            )
            for row in rows
        ]
        analysis = analyze_candidates(files)
        self._show_candidates(analysis)

    def _show_candidates(self, analysis: CandidateAnalysis) -> None:
        all_groups = analysis.groups + analysis.revision_families
        all_groups.sort(key=_candidate_group_sort_key)
        self._candidates_label.setText(
            f"Kandidater: {len(all_groups)} grupper"
            if all_groups
            else "Kandidater: ingen grupper funnet"
        )
        self._candidates_table.setVisible(bool(all_groups))

        self._candidates_table.setSortingEnabled(False)
        self._candidates_table.setRowCount(len(all_groups))
        category_labels = {
            "strong": "Sterk kandidat",
            "possible": "Mulig duplikat",
            "weak": "Svak kandidat",
            "revision": "Mulig duplikat / revisjon",
            "language_variant": "Mulig duplikat / språkvariant",
        }
        for row_idx, group in enumerate(all_groups):
            explanation = "; ".join(group.explanations)
            category = category_labels[group.category.value]
            # Én rad per gruppe; filene listes i cellen.
            files = sorted(
                group.files,
                key=lambda file: (
                    file.file_name.casefold(),
                    file.relative_path.casefold(),
                ),
            )
            names = "\n".join(
                file.relative_path or file.file_name for file in files
            )
            sizes = (
                f"{group.size_bytes:,}" if group.size_bytes is not None else "ulik"
            )
            values = (category, names, sizes, explanation)
            for col_idx, value in enumerate(values):
                item_class = (
                    _CaseInsensitiveTableWidgetItem
                    if col_idx == 1
                    else QTableWidgetItem
                )
                self._candidates_table.setItem(
                    row_idx, col_idx, item_class(str(value))
                )
        self._candidates_table.setSortingEnabled(True)
        self._candidates_table.sortItems(1, Qt.SortOrder.AscendingOrder)
