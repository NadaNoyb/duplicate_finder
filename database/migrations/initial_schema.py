"""Databasemodellene for Duplicate File Finder.

Dette er en første versjon av skjemaet iht. PROJECT_SPEC.md kap. 18.
Tabeller som ikke tas i bruk før seinere faser, er med fra starten slik at
migreringsmekanismen kan verifiseres, men de kan utvides i de aktuelle fasene.
"""

from __future__ import annotations

# Skjema versjon 1: kjernetabeller for kilder, skanning og duplikater.
SCHEMA_VERSION_1 = """
PRAGMA foreign_keys = ON;

CREATE TABLE sources (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT    NOT NULL,              -- local | mounted | smb
    display_name    TEXT    NOT NULL,
    location        TEXT    NOT NULL,              -- sti eller UNC/SMB-adresse
    subfolder       TEXT,
    username        TEXT,
    domain          TEXT,
    protocol_pref   TEXT,                          -- auto | smb2 | smb1_cifs
    connect_timeout INTEGER,
    active          INTEGER NOT NULL DEFAULT 1,
    notes           TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE scan_profiles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL UNIQUE,
    description     TEXT,
    settings_json   TEXT    NOT NULL DEFAULT '{}',
    active          INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE scan_jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id      INTEGER REFERENCES scan_profiles(id) ON DELETE SET NULL,
    mode            TEXT    NOT NULL,              -- metadata | candidate | full | incremental
    status          TEXT    NOT NULL,              -- running | paused | completed | partial | failed | cancelled
    started_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    finished_at     TEXT,
    files_seen      INTEGER NOT NULL DEFAULT 0,
    bytes_seen      INTEGER NOT NULL DEFAULT 0,
    error_count     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE scan_job_sources (
    scan_job_id     INTEGER NOT NULL REFERENCES scan_jobs(id) ON DELETE CASCADE,
    source_id       INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    status          TEXT    NOT NULL,
    files_seen      INTEGER NOT NULL DEFAULT 0,
    bytes_seen      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (scan_job_id, source_id)
);

CREATE TABLE scan_errors (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_job_id     INTEGER REFERENCES scan_jobs(id) ON DELETE CASCADE,
    source_id       INTEGER REFERENCES sources(id) ON DELETE SET NULL,
    file_path       TEXT,
    error_code      TEXT    NOT NULL,
    message         TEXT    NOT NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE files (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id           INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    full_path           TEXT    NOT NULL,
    relative_path       TEXT    NOT NULL,
    file_name           TEXT    NOT NULL,
    extension           TEXT,
    size_bytes          INTEGER NOT NULL,
    modified_at         TEXT,
    created_at_fs       TEXT,
    mime_type           TEXT,
    normalized_name     TEXT,
    revision_label      TEXT,
    last_checked_at     TEXT,
    check_status        TEXT,                      -- ok | invalid | error | pending
    UNIQUE (source_id, full_path)
);

CREATE INDEX idx_files_size ON files (size_bytes);
CREATE INDEX idx_files_name ON files (file_name);
CREATE INDEX idx_files_normalized ON files (normalized_name);
CREATE INDEX idx_files_source ON files (source_id);

CREATE TABLE file_hashes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id         INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    algorithm       TEXT    NOT NULL,              -- sha256 (standard)
    hash_value      TEXT    NOT NULL,
    computed_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    valid           INTEGER NOT NULL DEFAULT 1,
    UNIQUE (file_id, algorithm)
);

CREATE INDEX idx_file_hashes_value ON file_hashes (hash_value);

CREATE TABLE duplicate_groups (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    category        TEXT    NOT NULL,              -- confirmed | strong | possible | weak
    size_bytes      INTEGER,
    explanation     TEXT,                          -- hvorfor filene er gruppert
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE duplicate_group_members (
    group_id        INTEGER NOT NULL REFERENCES duplicate_groups(id) ON DELETE CASCADE,
    file_id         INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, file_id)
);

CREATE TABLE revision_families (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    base_name       TEXT    NOT NULL,
    explanation     TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE revision_family_members (
    family_id       INTEGER NOT NULL REFERENCES revision_families(id) ON DELETE CASCADE,
    file_id         INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    revision_label  TEXT,
    PRIMARY KEY (family_id, file_id)
);

CREATE TABLE normalization_rules (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL UNIQUE,
    pattern         TEXT    NOT NULL,
    replacement     TEXT,
    enabled         INTEGER NOT NULL DEFAULT 1,
    priority        INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE settings (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL
);
"""

from database.migrations.scan_history import SCAN_HISTORY_SCHEMA_VERSION_2

# Hver migrering er et strengt SQL-skript som kjøres i én transaksjon.
# Nye migreringer legges til som migrasjoner_N.py i database/migrations/.
MIGRATIONS: dict[int, str] = {
    1: SCHEMA_VERSION_1,
    2: SCAN_HISTORY_SCHEMA_VERSION_2,
}

CURRENT_SCHEMA_VERSION = max(MIGRATIONS)