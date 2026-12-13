"""Tester for skannejobben og fremdriftssignaler."""

import json

from core.scan_jobs import LocalScanWorker
from database.database import Database
from sources.local_source import LocalSource


def test_progress_signal_accepts_large_byte_counts():
    worker = LocalScanWorker(Database(":memory:"), "/tmp")
    received = []
    worker.progress_updated.connect(lambda *values: received.append(values))
    byte_count = 2_834_464_799_154

    worker.progress_updated.emit(10, byte_count, 0, "/nas")

    assert received == [(10, byte_count, 0, "/nas")]


def test_worker_reports_unexpected_scanner_errors(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    db = Database(tmp_path / "scan.db")
    db.connect()
    db.migrate()

    class FailingSource(LocalSource):
        def list_entries(self, path, should_continue=None):
            raise RuntimeError("listing failed unexpectedly")

    worker = LocalScanWorker(db, root, source=FailingSource(root))
    errors = []
    worker.error_occurred.connect(errors.append)
    worker.run()

    job = db.connection.execute(
        "SELECT status, resume_token FROM scan_jobs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert errors == [
        "Skanningen feilet ved " + str(root) + ": listing failed unexpectedly"
    ]
    assert job["status"] == "failed"
    assert job["resume_token"] is not None
    db.close()


def test_worker_honors_cancel_requested_before_scanner_starts(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "file.bin").write_bytes(b"content")
    db = Database(tmp_path / "scan.db")
    db.connect()
    db.migrate()

    worker = LocalScanWorker(db, root)
    results = []
    worker.finished_with_result.connect(
        lambda success, summary: results.append((success, summary))
    )
    worker.cancel()
    worker.run()

    status = db.connection.execute(
        "SELECT status FROM scan_jobs ORDER BY id DESC LIMIT 1"
    ).fetchone()["status"]
    assert status == "cancelled"
    assert results and not results[0][0]
    db.close()


def test_worker_skips_and_persists_excluded_extensions(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "image.JPG").write_bytes(b"image")
    (root / "audio.mp3").write_bytes(b"audio")
    (root / "document.pdf").write_bytes(b"document")
    db = Database(tmp_path / "scan.db")
    db.connect()
    db.migrate()

    worker = LocalScanWorker(
        db, root, exclude_extensions={".jpg", ".mp3"}
    )
    worker.run()

    names = {
        row["file_name"]
        for row in db.connection.execute("SELECT file_name FROM files")
    }
    checkpoint = db.connection.execute(
        "SELECT checkpoint_json FROM scan_jobs ORDER BY id DESC LIMIT 1"
    ).fetchone()["checkpoint_json"]
    assert names == {"document.pdf"}
    assert json.loads(checkpoint)["exclude_extensions"] == [".jpg", ".mp3"]
    db.close()
