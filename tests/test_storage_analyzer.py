"""Tester for lagringsanalyse (fase 7, kap. 15)."""

import pytest

from analysis.storage_analyzer import (
    analyze_storage,
    format_bytes,
)
from database.database import Database
from database.repositories import (
    DuplicateGroupRepository,
    FileRepository,
    SourceRepository,
)
from sources.base_source import SourceInfo, SourceKind


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    database.connect()
    database.migrate()
    yield database
    database.close()


def _add_source(db, name, location) -> int:
    info = SourceInfo(kind=SourceKind.LOCAL, display_name=name, location=location)
    return SourceRepository(db).get_or_insert(info)


def _add_files(db, source_id, rows):
    """rows: [(full_path, relative_path, name, ext, size, modified), ...]."""
    FileRepository(db).insert_batch(source_id, rows)


@pytest.fixture()
def populated(db):
    src_a = _add_source(db, "A", "/a")
    src_b = _add_source(db, "B", "/b")
    _add_files(db, src_a, [
        ("/a/dokumenter/plan.pdf", "dokumenter/plan.pdf", "plan.pdf", ".pdf", 500, None),
        ("/a/dokumenter/plan2.pdf", "dokumenter/plan2.pdf", "plan2.pdf", ".pdf", 500, None),
        ("/a/bilder/bilde.jpg", "bilder/bilde.jpg", "bilde.jpg", ".jpg", 300, None),
        ("/a/notes.txt", "notes.txt", "notes.txt", ".txt", 100, None),
    ])
    _add_files(db, src_b, [
        ("/b/dokumenter/plan.pdf", "dokumenter/plan.pdf", "plan.pdf", ".pdf", 500, None),
        ("/b/stor.bin", "stor.bin", "stor.bin", ".bin", 5000, None),
    ])
    return db, src_a, src_b


def test_usage_per_source(populated):
    db, _, _ = populated
    report = analyze_storage(db)
    by_name = {s.display_name: s for s in report.sources}
    assert by_name["A"].file_count == 4
    assert by_name["A"].total_bytes == 1400
    assert by_name["B"].total_bytes == 5500
    # Sortert på størrelse: B først.
    assert report.sources[0].display_name == "B"
    assert report.total_files == 6
    assert report.total_bytes == 6900


def test_usage_per_folder(populated):
    db, _, _ = populated
    report = analyze_storage(db)
    folders = {f.folder: f for f in report.folders}
    assert folders["dokumenter"].file_count == 3
    assert folders["dokumenter"].total_bytes == 1500
    assert folders["(rot)"].file_count == 2  # notes.txt og stor.bin
    assert folders["bilder"].total_bytes == 300


def test_usage_per_file_type(populated):
    db, _, _ = populated
    report = analyze_storage(db)
    types = {t.extension: t for t in report.file_types}
    assert types[".pdf"].file_count == 3
    assert types[".pdf"].total_bytes == 1500
    assert types[".bin"].total_bytes == 5000
    # Størst først.
    assert report.file_types[0].extension == ".bin"


def test_largest_files(populated):
    db, _, _ = populated
    report = analyze_storage(db, top_n=2)
    assert len(report.largest_files) == 2
    assert report.largest_files[0].file_name == "stor.bin"
    assert report.largest_files[0].size_bytes == 5000
    assert report.largest_files[1].size_bytes == 500


def test_confirmed_duplicates_and_reclaimable(populated):
    db, src_a, src_b = populated
    # Grupper de tre like PDF-filene som bekreftede duplikater.
    rows = db.connection.execute(
        "SELECT id FROM files WHERE extension = '.pdf' ORDER BY id"
    ).fetchall()
    file_ids = [int(r["id"]) for r in rows]
    assert len(file_ids) == 3
    DuplicateGroupRepository(db).create_group(
        "confirmed", 500, "Identisk hash", file_ids
    )

    report = analyze_storage(db)
    assert report.confirmed_duplicate_files == 3
    assert report.confirmed_duplicate_bytes == 1500
    # Frigjørbar plass: 2 overflødige kopier à 500 bytes (kap. 12.1).
    assert report.reclaimable_bytes == 1000


def test_reclaimable_ignores_mixed_sizes(populated):
    db, src_a, _ = populated
    rows = db.connection.execute(
        "SELECT id FROM files WHERE file_name = 'notes.txt'"
    ).fetchall()
    rows += db.connection.execute(
        "SELECT id FROM files WHERE file_name = 'plan.pdf' ORDER BY id LIMIT 1"
    ).fetchall()
    file_ids = [int(r["id"]) for r in rows]
    assert len(file_ids) == 2
    DuplicateGroupRepository(db).create_group(
        "confirmed", None, "Ulik størrelse", file_ids
    )
    report = analyze_storage(db)
    assert report.confirmed_duplicate_files == 2
    assert report.reclaimable_bytes == 0


def test_duplicate_folders(populated):
    db, src_a, src_b = populated
    rows = db.connection.execute(
        "SELECT id FROM files WHERE extension = '.pdf'"
    ).fetchall()
    DuplicateGroupRepository(db).create_group(
        "confirmed", 500, "Identisk hash", [int(r["id"]) for r in rows]
    )
    report = analyze_storage(db)
    assert len(report.duplicate_folders) == 1
    assert report.duplicate_folders[0].folder == "dokumenter"
    assert report.duplicate_folders[0].candidate_count == 3


def test_empty_database(db):
    report = analyze_storage(db)
    assert report.total_files == 0
    assert report.total_bytes == 0
    assert report.reclaimable_bytes == 0
    assert report.folders == []
    assert report.file_types == []


def test_folder_depth(populated):
    db, _, _ = populated
    report = analyze_storage(db, folder_depth=2)
    folders = {f.folder for f in report.folders}
    # Med dyp 2 grupperes dype stier på begge nivåene.
    assert "dokumenter" in folders


def test_format_bytes():
    assert format_bytes(0) == "0 B"
    assert format_bytes(999) == "999 B"
    assert format_bytes(1024) == "1.0 KiB"
    assert format_bytes(1536) == "1.5 KiB"
    assert format_bytes(1024 * 1024) == "1.0 MiB"
    assert format_bytes(1024 ** 3) == "1.0 GiB"