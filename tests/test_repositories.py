"""Tester for repositories."""

import pytest

from database.database import Database
from database.repositories import (
    DuplicateGroupRepository,
    FileHashRepository,
    FileRepository,
    RevisionFamilyRepository,
    ScanCacheRepository,
    ScanErrorRepository,
    ScanJobRepository,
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


def test_source_repository_get_or_insert(db):
    repo = SourceRepository(db)
    first = repo.get_or_insert(INFO)
    second = repo.get_or_insert(INFO)
    assert first == second
    assert len(repo.list_all()) == 1


def test_source_repository_persists_smb_username_for_scans(db, monkeypatch):
    repo = SourceRepository(db)
    info = SourceInfo(
        kind=SourceKind.SMB,
        display_name="NAS",
        location="smb://nas.local/Media/photos",
    )

    source_id = repo.get_or_insert(info, username="scanner")
    assert repo.get_username(SourceKind.SMB, info.location) == "scanner"
    assert repo.get_or_insert(info) == source_id
    assert repo.get_username(SourceKind.SMB, info.location) == "scanner"

    monkeypatch.setattr(
        "keyring.get_password",
        lambda service, account: (
            "secret" if account == "nas.local/Media:scanner" else None
        ),
    )
    from core.scan_jobs import create_source_for_scan

    source = create_source_for_scan(db, info.location)
    assert source.username == "scanner"
    assert source.password == "secret"


def test_smb_connection_can_be_saved_and_listed(db):
    repo = SourceRepository(db)
    info = SourceInfo(
        kind=SourceKind.SMB,
        display_name="nas.local/Media",
        location="smb://nas.local/Media",
    )

    repo.save_smb_connection(info, username="scanner")

    saved = repo.list_smb_sources()
    assert len(saved) == 1
    assert saved[0]["location"] == info.location
    assert saved[0]["username"] == "scanner"


def test_file_repository_insert_batch(db):
    source_id = SourceRepository(db).insert(INFO)
    repo = FileRepository(db)
    repo.insert_batch(
        source_id,
        [
            ("/tmp/test/a.txt", "a.txt", "a.txt", ".txt", 5, "2026-01-01 00:00:00"),
            ("/tmp/test/b.txt", "b.txt", "b.txt", ".txt", 7, None),
        ],
    )
    assert repo.count_for_source(source_id) == 2
    rows = repo.list_for_source(source_id)
    assert rows[0]["check_status"] == "pending"


def test_file_repository_replaces_on_rescan(db):
    source_id = SourceRepository(db).insert(INFO)
    repo = FileRepository(db)
    repo.insert_batch(source_id, [("/tmp/test/a.txt", "a.txt", "a.txt", None, 5, None)])
    repo.insert_batch(source_id, [("/tmp/test/a.txt", "a.txt", "a.txt", None, 9, None)])
    assert repo.count_for_source(source_id) == 1
    assert repo.list_for_source(source_id)[0]["size_bytes"] == 9


def test_scan_job_lifecycle(db):
    source_id = SourceRepository(db).insert(INFO)
    jobs = ScanJobRepository(db)
    job_id = jobs.start("metadata", source_id)
    jobs.finish(job_id, "completed", 10, 100, 1)
    row = jobs.list_recent()[0]
    assert row["status"] == "completed"
    assert row["files_seen"] == 10
    assert row["finished_at"] is not None


def test_scan_error_repository(db):
    source_id = SourceRepository(db).insert(INFO)
    jobs = ScanJobRepository(db)
    job_id = jobs.start("metadata", source_id)
    errors = ScanErrorRepository(db)
    errors.insert(job_id, source_id, "list_failed", "/x", "feil")
    rows = errors.list_for_job(job_id)
    assert len(rows) == 1
    assert rows[0]["error_code"] == "list_failed"

def test_file_hash_repository_upsert_and_status(db):
    from database.repositories import FileHashRepository

    source_id = SourceRepository(db).get_or_insert(INFO)
    FileRepository(db).insert_batch(source_id, [
        ("/tmp/a.txt", "a.txt", "a.txt", "txt", 10, None),
    ])
    file_id = db.connection.execute(
        "SELECT id FROM files WHERE full_path = '/tmp/a.txt'"
    ).fetchone()["id"]

    hashes = FileHashRepository(db)
    hashes.upsert(file_id, "sha256", "abc123")
    row = hashes.get_for_file(file_id)
    assert row["hash_value"] == "abc123"
    assert row["valid"] == 1

    # Upsert oppdaterer eksisterende rad i stedet for å duplisere.
    hashes.upsert(file_id, "sha256", "def456", valid=False)
    row = hashes.get_for_file(file_id)
    assert row["hash_value"] == "def456"
    assert row["valid"] == 0
    count = db.connection.execute(
        "SELECT COUNT(*) AS n FROM file_hashes WHERE file_id = ?", (file_id,)
    ).fetchone()["n"]
    assert count == 1

    hashes.set_check_status(file_id, "ok")
    file_row = db.connection.execute(
        "SELECT check_status FROM files WHERE id = ?", (file_id,)
    ).fetchone()
    assert file_row["check_status"] == "ok"


def test_duplicate_group_repository(db):
    from database.repositories import DuplicateGroupRepository

    source_id = SourceRepository(db).get_or_insert(INFO)
    FileRepository(db).insert_batch(source_id, [
        ("/tmp/a.txt", "a.txt", "a.txt", "txt", 10, None),
        ("/tmp/b.txt", "b.txt", "b.txt", "txt", 10, None),
    ])
    ids = [int(r["id"]) for r in db.connection.execute("SELECT id FROM files")]

    groups = DuplicateGroupRepository(db)
    group_id = groups.create_group("confirmed", 10, "Identisk hash", ids)
    assert len(groups.members(group_id)) == 2
    assert groups.list_groups()[0]["category"] == "confirmed"

    groups.clear()
    assert groups.list_groups() == []


def test_scan_cache_clear_preserves_sources_profiles_and_history(db):
    source_id = SourceRepository(db).insert(INFO)
    FileRepository(db).insert_batch(
        source_id,
        [("/tmp/test/a.txt", "a.txt", "a.txt", ".txt", 5, None)],
    )
    file_id = int(FileRepository(db).list_all()[0]["id"])
    FileHashRepository(db).upsert(file_id, "sha256", "abc123")
    DuplicateGroupRepository(db).create_group(
        "confirmed", 5, "Identical hash", [file_id]
    )
    RevisionFamilyRepository(db).create_family(
        "a", "revision family", [(file_id, "rev a")]
    )
    job_id = ScanJobRepository(db).start("metadata", source_id)
    ScanJobRepository(db).save_checkpoint(job_id, "resume", 1, '{"stack":[]}')
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO scan_profiles (name, settings_json) VALUES (?, ?)",
            ("Keep profile", "{}"),
        )
        conn.execute(
            "INSERT INTO scan_history"
            " (source_id, mode, status, started_at, is_complete)"
            " VALUES (?, 'metadata', 'completed', '2026-01-01 00:00:00', 1)",
            (source_id,),
        )

    ScanCacheRepository(db).clear()

    assert not FileRepository(db).list_all()
    assert not DuplicateGroupRepository(db).list_groups()
    assert not RevisionFamilyRepository(db).list_families()
    assert db.connection.execute(
        "SELECT COUNT(*) FROM file_hashes"
    ).fetchone()[0] == 0
    assert db.connection.execute(
        "SELECT COUNT(*) FROM sources"
    ).fetchone()[0] == 1
    assert db.connection.execute(
        "SELECT COUNT(*) FROM scan_profiles"
    ).fetchone()[0] == 1
    assert db.connection.execute(
        "SELECT COUNT(*) FROM scan_history"
    ).fetchone()[0] == 1
    job = db.connection.execute(
        "SELECT resume_token, dirs_seen, checkpoint_json FROM scan_jobs WHERE id = ?",
        (job_id,),
    ).fetchone()
    assert job["resume_token"] is None
    assert job["dirs_seen"] == 0
    assert job["checkpoint_json"] is None
