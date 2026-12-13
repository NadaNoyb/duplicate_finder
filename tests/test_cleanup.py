"""Tester for opprydding av duplikater (kap. 17)."""

import pytest

from core.cleanup import (
    CleanupFile,
    build_cleanup_groups,
    delete_files,
    suggest_keep,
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


INFO = SourceInfo(kind=SourceKind.LOCAL, display_name="Test", location="/tmp/test")


def _file(file_id, name, modified, size=100, path=None):
    return CleanupFile(
        file_id=file_id,
        full_path=path or f"/tmp/test/{name}",
        relative_path=name,
        file_name=name,
        size_bytes=size,
        modified_at=modified,
    )


def test_suggest_keep_picks_newest():
    files = [
        _file(1, "a.txt", "2026-01-01 10:00:00"),
        _file(2, "b.txt", "2026-06-01 10:00:00"),
        _file(3, "c.txt", "2025-12-31 10:00:00"),
    ]
    assert suggest_keep(files).file_id == 2


def test_suggest_keep_handles_missing_timestamp():
    files = [
        _file(1, "a.txt", None),
        _file(2, "b.txt", "2020-01-01 00:00:00"),
    ]
    # Fil uten tidspunkt skal aldri foreslås beholdt foran en datert fil.
    assert suggest_keep(files).file_id == 2


def test_suggest_keep_all_missing_timestamp_is_deterministic():
    files = [_file(3, "c.txt", None), _file(1, "a.txt", None)]
    assert suggest_keep(files).file_id == 1


def test_suggest_keep_empty():
    assert suggest_keep([]) is None


def test_build_cleanup_groups_sorts_newest_first():
    groups = build_cleanup_groups(
        [
            (
                7,
                "Identisk hash",
                [
                    _file(1, "old.txt", "2020-01-01 00:00:00"),
                    _file(2, "new.txt", "2026-01-01 00:00:00"),
                ],
            )
        ]
    )
    assert len(groups) == 1
    assert [f.file_name for f in groups[0].files] == ["new.txt", "old.txt"]
    assert groups[0].size_bytes == 100


def test_delete_files_removes_and_reports(tmp_path):
    keep = tmp_path / "keep.txt"
    gone = tmp_path / "gone.txt"
    keep.write_text("a")
    gone.write_text("b")

    deleted_paths, errors = delete_files(
        [str(gone), str(tmp_path / "missing.txt")]
    )
    assert deleted_paths == [str(gone)]
    assert len(errors) == 1
    assert keep.exists()
    assert not gone.exists()


def test_confirmed_with_files_orders_newest_first(db):
    source_id = SourceRepository(db).insert(INFO)
    FileRepository(db).insert_batch(
        source_id,
        [
            ("/tmp/test/old.txt", "old.txt", "old.txt", ".txt", 100,
             "2020-01-01 00:00:00"),
            ("/tmp/test/new.txt", "new.txt", "new.txt", ".txt", 100,
             "2026-01-01 00:00:00"),
            ("/tmp/test/unknown.txt", "unknown.txt", "unknown.txt", ".txt", 100,
             None),
        ],
    )
    file_ids = [int(row["id"]) for row in FileRepository(db).list_all()]
    repo = DuplicateGroupRepository(db)
    repo.create_group("confirmed", 100, "Identisk hash", file_ids)

    rows = repo.confirmed_with_files()
    assert [row["file_name"] for row in rows] == [
        "new.txt", "old.txt", "unknown.txt",
    ]
    assert rows[0]["source_name"] == "Test"


def test_delete_file_metadata_removes_stale_duplicate_group(db):
    source_id = SourceRepository(db).insert(INFO)
    FileRepository(db).insert_batch(
        source_id,
        [
            ("/tmp/test/a.txt", "a.txt", "a.txt", ".txt", 100, None),
            ("/tmp/test/b.txt", "b.txt", "b.txt", ".txt", 100, None),
        ],
    )
    file_ids = [int(row["id"]) for row in FileRepository(db).list_all()]
    groups = DuplicateGroupRepository(db)
    groups.create_group("confirmed", 100, "Identisk hash", file_ids)

    FileRepository(db).delete_by_ids([file_ids[0]])

    assert len(FileRepository(db).list_all()) == 1
    assert not groups.list_groups()