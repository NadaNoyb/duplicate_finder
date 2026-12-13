"""Full filhashing som bakgrunnsjobb (Fase 3).

Hasher alle registrerte filer i kilden, uavhengig av filendelse, bekrefter
duplikater med identisk SHA-256 og lagrer resultatet i databasen.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from app.logging_setup import get_logger
from core.hashing import DEFAULT_ALGORITHM, HashCancelled, hash_file
from database.database import Database
from database.repositories import (
    DuplicateGroupRepository,
    FileHashRepository,
    FileRepository,
)
from sources.base_source import BaseSource, SourceError
from sources.local_source import LocalSource

logger = get_logger("hash_jobs")


class HashWorker(QThread):
    """Hasher alle filene i kilden og bekrefter identisk innhold."""

    progress_updated = Signal(int, int, str)  # ferdige, total, filnavn
    finished_with_result = Signal(bool, str)  # suksess, sammendrag
    error_occurred = Signal(str)

    def __init__(
        self,
        db: Database,
        folder: str,
        parent=None,
        source: BaseSource | None = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._folder = folder
        self._source = source
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # kjøres i worker-tråd
        source = self._source or LocalSource(self._folder)
        try:
            source.connect()
        except SourceError as exc:
            self.error_occurred.emit(exc.message)
            return

        try:
            self._run(source)
        except HashCancelled:
            logger.info("Hashing avbrutt av bruker")
            self.finished_with_result.emit(False, "avbrutt")
        finally:
            source.disconnect()

    def _run(self, source: BaseSource) -> None:
        file_repo = FileRepository(self._db)
        hash_repo = FileHashRepository(self._db)
        group_repo = DuplicateGroupRepository(self._db)

        rows = file_repo.list_for_source(self._source_id(source))
        if not rows:
            self.finished_with_result.emit(True, "ingen filer å hash")
            return

        total = len(rows)
        done = 0
        hashes: dict[int, str] = {}

        for row in rows:
            if self._cancel.is_set():
                raise HashCancelled()
            file_id = int(row["id"])
            path = source.get_scan_root() / row["relative_path"]
            result = hash_file(path, source.open_read, DEFAULT_ALGORITHM,
                               self._cancel)
            done += 1
            self.progress_updated.emit(done, total, row["file_name"])

            if result.hash_value is not None:
                hash_repo.upsert(file_id, result.algorithm, result.hash_value,
                                 result.valid)
                hash_repo.set_check_status(
                    file_id, "ok" if result.valid else "invalid"
                )
                if result.valid:
                    hashes[file_id] = result.hash_value
            else:
                hash_repo.set_check_status(file_id, "error")

        # Bekreftede duplikater: identisk hash, 2+ filer (kap. 9.1).
        group_repo.clear()
        by_hash: dict[str, list[int]] = {}
        for file_id, value in hashes.items():
            by_hash.setdefault(value, []).append(file_id)

        confirmed = 0
        for value, file_ids in by_hash.items():
            if len(file_ids) < 2:
                continue
            confirmed += len(file_ids)
            group_repo.create_group(
                "confirmed",
                None,
                f"Identisk {DEFAULT_ALGORITHM}-hash {value[:16]}…",
                sorted(file_ids),
            )

        self.finished_with_result.emit(
            True,
            f"{done} filer hashet, {confirmed} bekreftede duplikater",
        )

    def _source_id(self, source: BaseSource) -> int:
        from database.repositories import SourceRepository

        return SourceRepository(self._db).get_or_insert(source.get_source_info())
