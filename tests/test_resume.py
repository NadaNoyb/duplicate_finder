"""Tester for gjenopptak av avbrutte skannejobber (fase 6-etterslep, kap. 19)."""

import json

import pytest

from core.scanner import MetadataScanner, ScanStatus
from core.scan_jobs import LocalScanWorker
from database.database import Database
from database.repositories import ScanJobRepository, SourceRepository
from sources.base_source import SourceInfo, SourceKind
from sources.local_source import LocalSource


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    database.connect()
    database.migrate()
    yield database
    database.close()


@pytest.fixture()
def tree(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    for i in range(5):
        sub = root / f"mappe{i}"
        sub.mkdir()
        for j in range(4):
            (sub / f"fil{j}.txt").write_text("x" * 10)
    return root


def test_scanner_resume_from_stack(tree):
    """En scanner som starter på delvis gjenstående stack skanner resten."""
    source = LocalSource(tree)
    source.connect()
    scanner = MetadataScanner(
        source,
        resume_stack=[
            (str(tree / "mappe3"), "mappe3"),
            (str(tree / "mappe4"), "mappe4"),
        ],
        resume_seen_dirs={
            str(tree), str(tree / "mappe0"), str(tree / "mappe1"),
            str(tree / "mappe2"),
        },
        resume_seen_files={
            str(tree / f"mappe{i}" / f"fil{j}.txt")
            for i in range(3) for j in range(4)
        },
        resume_seen_bytes=120,
    )
    result = scanner.scan()
    assert result.progress.status == ScanStatus.COMPLETED
    # 12 already-seen files + 8 new files from mappe3/mappe4.
    assert result.progress.files_seen == 20
    assert len(result.files) == 8
    assert result.progress.bytes_seen == 200


def test_worker_stores_compact_checkpoint_counters(db, tree):
    worker = LocalScanWorker(db, tree)
    worker.run()

    row = db.connection.execute(
        "SELECT dirs_seen, checkpoint_json FROM scan_jobs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    checkpoint = json.loads(row["checkpoint_json"])
    assert row["dirs_seen"] == 6
    assert checkpoint == {
        "stack": [],
        "files_seen": 20,
        "dirs_seen": 6,
        "bytes_seen": 200,
        "errors": 0,
        "exclude_dirs": [],
        "include_dirs": None,
        "exclude_extensions": [],
    }


def test_cancelled_directory_is_rescanned_from_its_checkpoint(tmp_path):
    root = tmp_path / "partial"
    root.mkdir()
    for name, content in (
        ("a.bin", b"a"),
        ("b.pdf", b"bb"),
        ("c.jpg", b"ccc"),
    ):
        (root / name).write_bytes(content)

    scanner_holder = {}

    class CancelAfterFirstEntry(list):
        def __iter__(self):
            for index, entry in enumerate(super().__iter__()):
                if index == 1:
                    scanner_holder["scanner"].cancel()
                yield entry

    class CancellingSource(LocalSource):
        def list_entries(self, path, should_continue=None):
            return CancelAfterFirstEntry(super().list_entries(path))

    source = CancellingSource(root)
    source.connect()
    scanner = MetadataScanner(source)
    scanner_holder["scanner"] = scanner
    partial_result = scanner.scan()

    assert partial_result.progress.status == ScanStatus.CANCELLED
    stack, files_seen, dirs_seen, bytes_seen, errors = scanner.checkpoint_state()
    assert stack == [(root, "")]
    assert (files_seen, dirs_seen, bytes_seen, errors) == (0, 0, 0, 0)

    resumed_source = LocalSource(root)
    resumed_source.connect()
    resumed_result = MetadataScanner(
        resumed_source,
        resume_stack=[(str(path), relative) for path, relative in stack],
        resume_files_seen=files_seen,
        resume_dirs_seen=dirs_seen,
        resume_seen_bytes=bytes_seen,
        resume_errors=errors,
    ).scan()

    assert len(resumed_result.files) == 3
    assert resumed_result.progress.files_seen == 3
    assert resumed_result.progress.bytes_seen == 6


def test_scanner_cancel_keeps_pending_stack(tree):
    source = LocalSource(tree)
    source.connect()
    scanner = MetadataScanner(source)
    scanner.cancel()
    result = scanner.scan()
    assert result.progress.status == ScanStatus.CANCELLED
    # Hele stacken beholdes som checkpoint ved avbrudd.
    assert len(scanner.pending_stack()) == 1


def test_interrupted_job_detected(db, tree):
    job_repo = ScanJobRepository(db)
    source_repo = SourceRepository(db)
    source_id = source_repo.get_or_insert(
        SourceInfo(kind=SourceKind.LOCAL, display_name="data", location=str(tree))
    )
    job_id = job_repo.start("metadata", source_id)
    job_repo.save_checkpoint(
        job_id, "token123", 3,
        json.dumps({"stack": [[str(tree), ""]], "seen_dirs": [],
                    "seen_files": [], "bytes_seen": 0, "errors": 0}),
    )
    job_repo.finish(job_id, "cancelled", 10, 100, 0)

    interrupted = job_repo.get_interrupted(source_id)
    assert interrupted is not None
    assert int(interrupted["id"]) == job_id
    assert interrupted["resume_token"] == "token123"


def test_completed_job_not_interrupted(db, tree):
    job_repo = ScanJobRepository(db)
    source_repo = SourceRepository(db)
    source_id = source_repo.get_or_insert(
        SourceInfo(kind=SourceKind.LOCAL, display_name="data", location=str(tree))
    )
    job_id = job_repo.start("metadata", source_id)
    job_repo.save_checkpoint(
        job_id, "token", 1,
        json.dumps({"stack": [], "seen_dirs": [], "seen_files": [],
                    "bytes_seen": 0, "errors": 0}),
    )
    job_repo.finish(job_id, "completed", 20, 200, 0)
    assert job_repo.get_interrupted(source_id) is None


def test_job_without_checkpoint_not_resumable(db, tree):
    job_repo = ScanJobRepository(db)
    source_repo = SourceRepository(db)
    source_id = source_repo.get_or_insert(
        SourceInfo(kind=SourceKind.LOCAL, display_name="data", location=str(tree))
    )
    job_id = job_repo.start("metadata", source_id)
    job_repo.finish(job_id, "cancelled", 5, 50, 0)
    # Ingen checkpoint: kan ikke gjenopptas trygt.
    assert job_repo.get_interrupted(source_id) is None


def test_resume_marks_job_running(db, tree):
    job_repo = ScanJobRepository(db)
    source_repo = SourceRepository(db)
    source_id = source_repo.get_or_insert(
        SourceInfo(kind=SourceKind.LOCAL, display_name="data", location=str(tree))
    )
    job_id = job_repo.start("metadata", source_id)
    job_repo.save_checkpoint(
        job_id, "token", 1,
        json.dumps({"stack": [], "seen_dirs": [], "seen_files": [],
                    "bytes_seen": 0, "errors": 0}),
    )
    job_repo.finish(job_id, "cancelled", 5, 50, 0)
    job_repo.resume(job_id)
    row = db.connection.execute(
        "SELECT status, finished_at FROM scan_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    assert row["status"] == "running"
    assert row["finished_at"] is None