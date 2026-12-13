"""Tester for scanprofiler og historikk (fase 6, kap. 13 og 14)."""

import pytest

from core.incremental import ChangeKind, diff_scans
from database.database import Database
from database.repositories import ScanHistoryRepository, SourceRepository
from profiles.profile_manager import (
    ProfileError,
    ProfileManager,
    ScanProfile,
    default_settings,
    validate_settings,
)
from sources.base_source import SourceInfo, SourceKind


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    database.connect()
    database.migrate()
    yield database
    database.close()


# -- validering ---------------------------------------------------------------


def test_validate_settings_defaults():
    settings = validate_settings({})
    assert settings["scan_mode"] == "metadata"
    assert settings["sources"] == []


def test_validate_settings_rejects_unknown_key():
    with pytest.raises(ProfileError) as excinfo:
        validate_settings({"ukjent": 1})
    assert excinfo.value.code == "unknown_setting"


def test_validate_settings_rejects_bad_mode():
    with pytest.raises(ProfileError) as excinfo:
        validate_settings({"scan_mode": "turbo"})
    assert excinfo.value.code == "invalid_mode"


def test_validate_settings_rejects_source_without_location():
    with pytest.raises(ProfileError) as excinfo:
        validate_settings({"sources": [{"subfolder": "x"}]})
    assert excinfo.value.code == "invalid_source"


# -- ProfileManager -----------------------------------------------------------


def test_profile_crud(db):
    manager = ProfileManager(db)
    profile = ScanProfile(name="NAS – Dokumenter", description="Dokument")
    profile_id = manager.create(profile)

    loaded = manager.get(profile_id)
    assert loaded.name == "NAS – Dokumenter"
    assert loaded.active is True
    assert loaded.settings["scan_mode"] == "metadata"

    loaded.description = "Oppdatert"
    manager.update(loaded)
    assert manager.get(profile_id).description == "Oppdatert"

    manager.delete(profile_id)
    with pytest.raises(ProfileError):
        manager.get(profile_id)


def test_profile_duplicate_name(db):
    manager = ProfileManager(db)
    manager.create(ScanProfile(name="Lokal PC"))
    with pytest.raises(ProfileError) as excinfo:
        manager.create(ScanProfile(name="Lokal PC"))
    assert excinfo.value.code == "duplicate_name"


def test_profile_copy(db):
    manager = ProfileManager(db)
    original_id = manager.create(
        ScanProfile(name="Full NAS-kontroll", settings={"include_hidden": True})
    )
    copy_id = manager.copy(original_id, "Rask ukentlig kontroll")
    copy = manager.get(copy_id)
    assert copy.name == "Rask ukentlig kontroll"
    assert copy.settings["include_hidden"] is True
    assert copy.profile_id != original_id

    with pytest.raises(ProfileError):
        manager.copy(original_id, "Rask ukentlig kontroll")


def test_profile_activate_deactivate(db):
    manager = ProfileManager(db)
    profile_id = manager.create(ScanProfile(name="Aktiv test"))
    manager.set_active(profile_id, False)
    assert manager.get(profile_id).active is False
    assert [p.name for p in manager.list_all(include_inactive=False)] == []
    manager.set_active(profile_id, True)
    assert [p.name for p in manager.list_all(include_inactive=False)] == [
        "Aktiv test"
    ]


def test_profile_settings_roundtrip(db):
    manager = ProfileManager(db)
    settings = {
        "sources": [{"location": "smb://nas/roms", "subfolder": "c64"}],
        "exclude_dirs": ["node_modules"],
        "include_dirs": ["c64", "nes"],
        "exclude_extensions": [".jpg", ".mp3"],
        "file_types": ["pdf", "txt"],
        "scan_mode": "incremental",
    }
    profile_id = manager.create(ScanProfile(name="Innstillinger", settings=settings))
    loaded = manager.get(profile_id)
    assert loaded.settings["sources"] == settings["sources"]
    assert loaded.settings["exclude_dirs"] == ["node_modules"]
    assert loaded.settings["include_dirs"] == ["c64", "nes"]
    assert loaded.settings["exclude_extensions"] == [".jpg", ".mp3"]
    assert loaded.settings["scan_mode"] == "incremental"


# -- ScanHistoryRepository ----------------------------------------------------


def _make_source(db) -> int:
    info = SourceInfo(kind=SourceKind.LOCAL, display_name="Test", location="/tmp/x")
    return SourceRepository(db).get_or_insert(info)


def test_history_record_and_latest_complete(db):
    repo = ScanHistoryRepository(db)
    source_id = _make_source(db)

    partial = repo.record(
        job_id=None, source_id=source_id, mode="metadata", status="partial",
        started_at="2026-01-01 00:00:00", finished_at="2026-01-01 00:01:00",
        files_seen=1, bytes_seen=10, errors=1,
        files=[("/tmp/x/a.txt", 10, "2026-01-01 00:00:00", None)],
    )
    complete = repo.record(
        job_id=None, source_id=source_id, mode="metadata", status="completed",
        started_at="2026-01-02 00:00:00", finished_at="2026-01-02 00:01:00",
        files_seen=2, bytes_seen=20, errors=0,
        files=[
            ("/tmp/x/a.txt", 10, "2026-01-01 00:00:00", None),
            ("/tmp/x/b.txt", 10, "2026-01-01 00:00:00", None),
        ],
    )
    assert repo.get(partial)["is_complete"] == 0
    assert repo.get(complete)["is_complete"] == 1
    latest = repo.latest_complete(source_id)
    assert int(latest["id"]) == complete
    assert len(repo.files_for(complete)) == 2


def test_history_latest_complete_skips_incomplete(db):
    repo = ScanHistoryRepository(db)
    source_id = _make_source(db)
    repo.record(
        job_id=None, source_id=source_id, mode="metadata", status="completed",
        started_at="2026-01-01 00:00:00", finished_at="2026-01-01 00:01:00",
        files_seen=1, bytes_seen=10, errors=0,
        files=[("/tmp/x/a.txt", 10, None, None)],
    )
    repo.record(
        job_id=None, source_id=source_id, mode="metadata", status="cancelled",
        started_at="2026-01-02 00:00:00", finished_at="2026-01-02 00:01:00",
        files_seen=0, bytes_seen=0, errors=0, files=[],
    )
    latest = repo.latest_complete(source_id)
    assert int(latest["files_seen"]) == 1


# -- inkrementell sammenligning -----------------------------------------------


def _seed_baseline(db, source_id, files):
    repo = ScanHistoryRepository(db)
    return repo.record(
        job_id=None, source_id=source_id, mode="metadata", status="completed",
        started_at="2026-01-01 00:00:00", finished_at="2026-01-01 00:01:00",
        files_seen=len(files), bytes_seen=sum(f[1] for f in files), errors=0,
        files=files,
    )


def test_diff_detects_new_changed_missing(db):
    repo = ScanHistoryRepository(db)
    source_id = _make_source(db)
    _seed_baseline(db, source_id, [
        ("/x/a.txt", 10, "2026-01-01 00:00:00", None),
        ("/x/b.txt", 20, "2026-01-01 00:00:00", None),
        ("/x/c.txt", 30, "2026-01-01 00:00:00", None),
    ])

    diff = diff_scans(
        repo, source_id,
        current_files=[
            ("/x/a.txt", 10, "2026-01-01 00:00:00", None),      # uendret
            ("/x/b.txt", 25, "2026-01-02 00:00:00", None),      # endret
            ("/x/d.txt", 40, "2026-01-02 00:00:00", None),      # ny
        ],
        current_is_complete=True,
    )
    assert diff is not None
    kinds = {(c.kind, c.path) for c in diff.changes}
    assert (ChangeKind.CHANGED, "/x/b.txt") in kinds
    assert (ChangeKind.NEW, "/x/d.txt") in kinds
    assert (ChangeKind.MISSING, "/x/c.txt") in kinds
    assert all(c.kind != ChangeKind.UNCHANGED for c in diff.changes)


def test_diff_incomplete_scan_never_reports_missing(db):
    repo = ScanHistoryRepository(db)
    source_id = _make_source(db)
    _seed_baseline(db, source_id, [("/x/a.txt", 10, None, None)])

    diff = diff_scans(
        repo, source_id, current_files=[], current_is_complete=False
    )
    assert diff is not None
    # Kap. 14: ufullstendig skanning skal aldri registrere fjerning.
    assert diff.missing_files == []
    assert diff.changes == []


def test_diff_detects_move(db):
    repo = ScanHistoryRepository(db)
    source_id = _make_source(db)
    _seed_baseline(db, source_id, [
        ("/x/gammel.txt", 100, "2026-01-01 00:00:00", "abc123"),
    ])

    diff = diff_scans(
        repo, source_id,
        current_files=[
            ("/y/nytt.txt", 100, "2026-01-01 00:00:00", "abc123"),
        ],
        current_is_complete=True,
    )
    moved = diff.moved_files
    assert len(moved) == 1
    assert moved[0].path == "/y/nytt.txt"
    assert moved[0].previous_path == "/x/gammel.txt"
    # Flytting teller ikke som både nytt og fjernet.
    assert diff.new_files == []
    assert diff.missing_files == []


def test_diff_without_baseline_returns_none(db):
    repo = ScanHistoryRepository(db)
    source_id = _make_source(db)
    assert diff_scans(repo, source_id, [("/x/a.txt", 1, None, None)], True) is None


def test_default_settings_is_deep_copy():
    first = default_settings()
    first["sources"].append({"location": "/tmp"})
    assert default_settings()["sources"] == []