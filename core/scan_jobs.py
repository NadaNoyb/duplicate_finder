"""Bakgrunnsskanning av kilder (Fase 1, utvidet med SMB i fase 4).

Kjører MetadataScanner i en QThread slik at GUI-et ikke fryser
(jfr. PROJECT_SPEC.md kap. 2 principle 8 og kap. 19).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.logging_setup import get_logger
from core.incremental import diff_scans
from core.normalization import DEFAULT_RULES, NameNormalizer
from core.scanner import MetadataScanner, ScanResult, ScanStatus
from database.database import Database
from database.repositories import (
    FileHashRepository,
    FileRepository,
    NormalizationRuleRepository,
    ScanErrorRepository,
    ScanHistoryRepository,
    ScanJobRepository,
    SourceRepository,
)
from security.credentials import CredentialStore, smb_account
from sources.base_source import BaseSource, SourceKind
from sources.local_source import LocalSource
from sources.smb_source import SmbSource

logger = get_logger("scan_jobs")

_PROGRESS_INTERVAL_SECONDS = 0.25
_CHECKPOINT_INTERVAL_SECONDS = 2.0
_BATCH_SIZE = 500


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_smb_location(location: str) -> tuple[str, str, str]:
    """Del 'smb://vert/deling/undermappe' i (vert, deling, undermappe)."""
    without_scheme = location.removeprefix("smb://")
    parts = without_scheme.split("/", 2)
    host = parts[0] if parts else ""
    share = parts[1] if len(parts) > 1 else ""
    subfolder = parts[2] if len(parts) > 2 else ""
    return host, share, subfolder


def create_source_for_scan(
    db: Database,
    location: str,
    username: str | None = None,
    password: str | None = None,
) -> BaseSource:
    """Lag en skanneklar kilde ut fra en lagret lokasjon (fase 4)."""
    if location.startswith("smb://"):
        if username is None:
            username = SourceRepository(db).get_username(SourceKind.SMB, location)
        host, share, subfolder = parse_smb_location(location)
        account = smb_account(host, share, username)
        resolved = password or CredentialStore().get_password(account)
        return SmbSource(
            host=host,
            share=share,
            username=username,
            password=resolved,
            subfolder=subfolder,
        )
    return LocalSource(location)


class SourceConnectWorker(QThread):
    """Kobler til en kilde i bakgrunnen slik at GUI-et ikke fryser.

    Brukes for SMB-tilkoblinger, som kan ta opptil connect_timeout
    sekunder ved utilgjengelig vert (kap. 19: vis fremdrift uten å
    blokkere GUI-et).
    """

    connected = Signal(object, str)  # kilde, protokollbeskrivelse
    error_occurred = Signal(str)

    def __init__(self, source: BaseSource, parent=None) -> None:
        super().__init__(parent)
        self._source = source

    def run(self) -> None:  # kjøres i worker-tråd
        try:
            self._source.connect()
        except Exception as exc:
            self.error_occurred.emit(str(exc))
            return
        protocol = getattr(self._source, "protocol_used", None)
        self.connected.emit(self._source, protocol or "")


class LocalScanWorker(QThread):
    """Skanner én kilde (lokal mappe eller SMB-deling) og lagrer i databasen."""

    progress_updated = Signal(object, object, object, str)  # filer, bytes, feil, sti
    finished_with_result = Signal(bool, str)  # suksess, sammendrag
    error_occurred = Signal(str)

    def __init__(
        self,
        db: Database,
        folder: Path | str,
        include_hidden: bool = False,
        exclude_dirs: set[str] | None = None,
        source: BaseSource | None = None,
        profile_id: int | None = None,
        resume_job_id: int | None = None,
        connect: bool = True,
        parent=None,
        include_dirs: set[str] | None = None,
        exclude_extensions: set[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._folder = Path(folder)
        self._include_hidden = include_hidden
        self._exclude_dirs = exclude_dirs or set()
        self._include_dirs = include_dirs
        self._exclude_extensions = exclude_extensions or set()
        self._source = source
        self._profile_id = profile_id
        self._resume_job_id = resume_job_id
        # False betyr at kilden allerede er tilkoblet av kallesiden (f.eks.
        # SMB-forhåndsforbindelse); workeren kobler da ikke selv.
        self._connect = connect
        self._scanner: MetadataScanner | None = None
        self._result: ScanResult | None = None
        self._cancel_requested = threading.Event()

    def pause(self) -> None:
        if self._scanner:
            self._scanner.pause()

    def resume(self) -> None:
        if self._scanner:
            self._scanner.resume()

    def cancel(self) -> None:
        self._cancel_requested.set()
        if self._scanner:
            self._scanner.cancel()

    def run(self) -> None:  # kjøres i worker-tråd
        source = self._source or LocalSource(self._folder)
        try:
            if self._connect:
                source.connect()
        except Exception as exc:
            self.error_occurred.emit(str(exc))
            return

        info = source.get_source_info()
        source_repo = SourceRepository(self._db)
        file_repo = FileRepository(self._db)
        job_repo = ScanJobRepository(self._db)
        error_repo = ScanErrorRepository(self._db)
        history_repo = ScanHistoryRepository(self._db)

        source_id = source_repo.get_or_insert(info)

        # Fase 6-etterslep: gjenoppta avbrutt jobb for samme kilde dersom
        # det finnes et lagret checkpoint (kap. 19). Ellers startes en ny jobb.
        resume_row = None
        if self._resume_job_id is None:
            resume_row = job_repo.get_interrupted(source_id)
        elif self._resume_job_id is not None:
            resume_row = self._db.connection.execute(
                "SELECT * FROM scan_jobs WHERE id = ?", (self._resume_job_id,)
            ).fetchone()

        resume_stack: list[tuple[str, str]] | None = None
        resume_seen_dirs: set[str] = set()
        resume_seen_files: set[str] = set()
        resume_files_seen = 0
        resume_dirs_seen = 0
        resume_seen_bytes = 0
        resume_errors = 0
        resume_token: str | None = None
        if resume_row is not None and resume_row["checkpoint_json"]:
            job_id = int(resume_row["id"])
            resume_token = resume_row["resume_token"]
            checkpoint = json.loads(resume_row["checkpoint_json"])
            if "files_seen" in checkpoint:
                resume_stack = [
                    tuple(item) for item in checkpoint.get("stack", [])
                ]
                if "exclude_dirs" in checkpoint:
                    self._exclude_dirs = set(checkpoint["exclude_dirs"])
                if "include_dirs" in checkpoint:
                    included = checkpoint["include_dirs"]
                    self._include_dirs = (
                        None if included is None else set(included)
                    )
                if "exclude_extensions" in checkpoint:
                    self._exclude_extensions = set(
                        checkpoint["exclude_extensions"]
                    )
                resume_files_seen = int(checkpoint["files_seen"])
                resume_dirs_seen = int(
                    checkpoint.get("dirs_seen", resume_row["dirs_seen"])
                )
                resume_seen_bytes = int(checkpoint.get("bytes_seen", 0))
                resume_errors = int(checkpoint.get("errors", 0))
            else:
                logger.warning(
                    "Eldre checkpoint for jobb %d; starter skanningen på nytt",
                    job_id,
                )
            job_repo.resume(job_id)
            started_at = resume_row["started_at"]
            logger.info(
                "Gjenoptar avbrutt skanning av %s (jobb %d)",
                self._folder, job_id,
            )
        else:
            job_id = job_repo.start("metadata", source_id)
            resume_token = uuid.uuid4().hex
            started_at = _utc_now()
            logger.info("Starter skanning av %s (jobb %d)", self._folder, job_id)

        if self._profile_id is not None:
            with self._db.transaction() as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO scan_job_profiles"
                    " (scan_job_id, profile_id) VALUES (?, ?)",
                    (job_id, self._profile_id),
                )

        # Fase 2: normaliser filnavn og lagre sammenligningsnavn.
        NormalizationRuleRepository(self._db).seed_defaults(DEFAULT_RULES)

        self._scanner = MetadataScanner(
            source,
            include_hidden=self._include_hidden,
            exclude_dirs=self._exclude_dirs,
            include_dirs=self._include_dirs,
            exclude_extensions=self._exclude_extensions,
            resume_stack=resume_stack,
            resume_seen_dirs=resume_seen_dirs,
            resume_seen_files=resume_seen_files,
            resume_seen_bytes=resume_seen_bytes,
            resume_errors=resume_errors,
            resume_files_seen=resume_files_seen,
            resume_dirs_seen=resume_dirs_seen,
        )
        if self._cancel_requested.is_set():
            self._scanner.cancel()

        # Kjør skanningen med løpende fremdriftsoppdateringer til GUI-et.
        self._result = ScanResult()
        done = threading.Event()
        scan_errors: list[Exception] = []

        def _scan() -> None:
            try:
                self._scanner.scan(self._result)
            except Exception as exc:
                scan_errors.append(exc)
            finally:
                done.set()

        threading.Thread(target=_scan, daemon=True).start()
        last_emit = 0.0
        last_checkpoint = 0.0
        while not done.wait(_PROGRESS_INTERVAL_SECONDS):
            now = time.monotonic()
            if now - last_emit >= _PROGRESS_INTERVAL_SECONDS:
                last_emit = now
                p = self._result.progress
                self.progress_updated.emit(
                    p.files_seen, p.bytes_seen, p.errors, p.current_path
                )
            # Lagre checkpoint jevnt for trygg gjenopptakelse (kap. 19).
            if now - last_checkpoint >= _CHECKPOINT_INTERVAL_SECONDS:
                last_checkpoint = now
                self._save_checkpoint(job_id, resume_token)
        # Sikker stillas: lagre checkpoint selv ved svært raske skanninger,
        # før filene lagres, slik at en avbrutt jobb alltid kan gjenopptas.
        self._save_checkpoint(job_id, resume_token)
        result = self._result
        if scan_errors:
            error = scan_errors[0]
            progress = result.progress
            message = (
                f"Skanningen feilet ved {progress.current_path}: {error}"
                if progress.current_path
                else f"Skanningen feilet: {error}"
            )
            logger.error(
                "Skanningen feilet ved %s",
                progress.current_path or self._folder,
                exc_info=(type(error), error, error.__traceback__),
            )
            job_repo.finish(
                job_id,
                "failed",
                progress.files_seen,
                progress.bytes_seen,
                progress.errors,
            )
            error_repo.insert(
                job_id,
                source_id,
                "scan_failed",
                progress.current_path,
                str(error),
            )
            source.disconnect()
            self.error_occurred.emit(message)
            return

        # Lagre filer i batcher for å unngå veldig store transaksjoner.
        batch: list[tuple] = []
        for scanned in result.files:
            entry = scanned.entry
            modified = (
                entry.modified_at.strftime("%Y-%m-%d %H:%M:%S")
                if entry.modified_at
                else None
            )
            batch.append(
                (
                    str(entry.path),
                    scanned.relative_path,
                    entry.name,
                    entry.path.suffix or None,
                    entry.size_bytes or 0,
                    modified,
                )
            )
            if len(batch) >= _BATCH_SIZE:
                file_repo.insert_batch(source_id, batch)
                batch = []
        if batch:
            file_repo.insert_batch(source_id, batch)

        # Fase 2: normaliser filnavn og lagre sammenligningsnavn.
        self._store_normalization(file_repo, source_id, result.files)

        for err in result.errors:
            error_repo.insert(job_id, source_id, err.code, err.path, err.message)

        progress = result.progress
        status = (
            "completed"
            if progress.status == ScanStatus.COMPLETED
            else "cancelled"
            if progress.status == ScanStatus.CANCELLED
            else "partial"
        )
        job_repo.finish(
            job_id, status, progress.files_seen, progress.bytes_seen,
            progress.errors,
        )

        # Fase 6: sammenlign mot forrige fullstendige skanning av samme
        # kilde (kap. 14) før dette snapshotet lagres som ny historikk.
        history_files = self._history_file_rows(file_repo, source_id, result.files)
        diff = diff_scans(
            history_repo, source_id, history_files,
            current_is_complete=(status == "completed"),
        )
        history_repo.record(
            job_id, source_id, "metadata", status, started_at, _utc_now(),
            progress.files_seen, progress.bytes_seen, progress.errors,
            history_files, profile_id=self._profile_id,
        )
        if status == "completed":
            # Fullført: checkpointet er brukt opp. Avbrutte jobber beholder
            # resume_token slik at de kan gjenopptas (kap. 19).
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE scan_jobs SET resume_token = NULL WHERE id = ?",
                    (job_id,),
                )

        summary = (
            f"{progress.files_seen} filer, "
            f"{progress.dirs_seen} mapper, {progress.errors} feil"
        )
        if diff is not None:
            summary += f" · {diff.summary()}"
        self.finished_with_result.emit(status == "completed", summary)
        source.disconnect()

    def _save_checkpoint(self, job_id: int, resume_token: str | None) -> None:
        """Lagre scannerens stack-posisjon som gjenopptakspunkt."""
        scanner = self._scanner
        if scanner is None or resume_token is None:
            return
        try:
            (
                pending_stack,
                files_seen,
                dirs_seen,
                bytes_seen,
                errors,
            ) = scanner.checkpoint_state()
            checkpoint = {
                "stack": [
                    [str(path), rel] for path, rel in pending_stack
                ],
                "files_seen": files_seen,
                "dirs_seen": dirs_seen,
                "bytes_seen": bytes_seen,
                "errors": errors,
                "exclude_dirs": sorted(self._exclude_dirs),
                "include_dirs": (
                    None
                    if self._include_dirs is None
                    else sorted(self._include_dirs)
                ),
                "exclude_extensions": sorted(self._exclude_extensions),
            }
            ScanJobRepository(self._db).save_checkpoint(
                job_id, resume_token,
                dirs_seen,
                json.dumps(checkpoint),
            )
        except Exception as exc:  # checkpoint feiler aldri skanningen
            logger.warning("Kunne ikke lagre checkpoint: %s", exc)

    @staticmethod
    def _history_file_rows(
        file_repo: FileRepository,
        source_id: int,
        scanned_files: list,
    ) -> list[tuple[str, int, str | None, str | None]]:
        """Bygg snapshot-rader: (sti, størrelse, endret, sist kjente hash)."""
        hash_repo = FileHashRepository(file_repo._db)
        rows = file_repo.list_for_source(source_id)
        hash_by_file = {
            int(row["id"]): row["hash_value"]
            for row in rows
            if (h := hash_repo.get_for_file(int(row["id"]))) is not None
        }
        by_path = {row["full_path"]: int(row["id"]) for row in rows}
        result: list[tuple[str, int, str | None, str | None]] = []
        for scanned in scanned_files:
            path = str(scanned.entry.path)
            modified = (
                scanned.entry.modified_at.strftime("%Y-%m-%d %H:%M:%S")
                if scanned.entry.modified_at
                else None
            )
            result.append(
                (
                    path,
                    scanned.entry.size_bytes or 0,
                    modified,
                    hash_by_file.get(by_path.get(path)),
                )
            )
        return result

    def _store_normalization(
        self,
        file_repo: FileRepository,
        source_id: int,
        scanned_files: list,
    ) -> None:
        """Beregn normalisert navn og revisjonsmerke for skannede filer."""
        normalizer = NameNormalizer()
        rows = file_repo.list_for_source(source_id)
        by_path = {row["full_path"]: int(row["id"]) for row in rows}
        for scanned in scanned_files:
            file_id = by_path.get(str(scanned.entry.path))
            if file_id is None:
                continue
            norm = normalizer.normalize(scanned.entry.name)
            file_repo.set_normalization(file_id, norm.normalized_name,
                                        norm.revision_label)
