"""Tester for database og migreringsmekanisme."""

import sqlite3

import pytest

from database.database import Database, rebuild_database
from database.migrations.initial_schema import CURRENT_SCHEMA_VERSION, MIGRATIONS

EXPECTED_TABLES = {
    "sources",
    "scan_profiles",
    "scan_jobs",
    "scan_job_sources",
    "scan_errors",
    "files",
    "file_hashes",
    "duplicate_groups",
    "duplicate_group_members",
    "revision_families",
    "revision_family_members",
    "normalization_rules",
    "settings",
    "schema_migrations",
}


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    database.connect()
    yield database
    database.close()


def test_migrate_creates_all_tables(db):
    version = db.migrate()
    assert version == CURRENT_SCHEMA_VERSION

    rows = db.connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    tables = {row["name"] for row in rows}
    assert EXPECTED_TABLES <= tables


def test_migrate_is_idempotent(db):
    db.migrate()
    db.migrate()
    assert db.current_version() == CURRENT_SCHEMA_VERSION
    count = db.connection.execute(
        "SELECT COUNT(*) AS n FROM schema_migrations"
    ).fetchone()["n"]
    assert count == len(MIGRATIONS)


def test_indexes_exist(db):
    db.migrate()
    rows = db.connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index'"
    ).fetchall()
    indexes = {row["name"] for row in rows}
    assert "idx_files_size" in indexes
    assert "idx_files_normalized" in indexes
    assert "idx_file_hashes_value" in indexes


def test_foreign_keys_enforced(db):
    db.migrate()
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO files (source_id, full_path, relative_path,"
                " file_name, size_bytes) VALUES (?, ?, ?, ?, ?)",
                (999, "/x", "x", "x", 1),
            )


def test_transaction_rolls_back_on_error(db):
    db.migrate()
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO settings (key, value) VALUES ('a', '1')")
            raise RuntimeError("feil")
    row = db.connection.execute(
        "SELECT COUNT(*) AS n FROM settings WHERE key = 'a'"
    ).fetchone()
    assert row["n"] == 0


def test_rebuild_database(db):
    db.migrate()
    with db.transaction() as conn:
        conn.execute("INSERT INTO settings (key, value) VALUES ('k', 'v')")
    rebuild_database(db)
    assert db.current_version() == CURRENT_SCHEMA_VERSION
    row = db.connection.execute("SELECT COUNT(*) AS n FROM settings").fetchone()
    assert row["n"] == 0