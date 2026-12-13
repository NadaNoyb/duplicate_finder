"""Migrering 2: scanprofiler og historikk (Fase 6, kap. 13 og 14).

Legger til:
- `scan_history`: én snapshot-rad per fullstendig skanning av én kilde.
- `scan_history_files`: filtilstand per snapshot (til stede / fjernet).
- `scan_job_profiles`: hvilke profiler en skannejobb brukte.
- `profile_sources`: kilder tilknyttet en scanprofil.
- checkpoint-kolonene `resume_token`, `dirs_seen` og `checkpoint_json` på
  `scan_jobs` for trygg gjenopptakelse av avbrutte jobber (kap. 19).
"""

SCAN_HISTORY_SCHEMA_VERSION_2 = """
PRAGMA foreign_keys = ON;

CREATE TABLE scan_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_job_id     INTEGER REFERENCES scan_jobs(id) ON DELETE CASCADE,
    source_id       INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    profile_id      INTEGER REFERENCES scan_profiles(id) ON DELETE SET NULL,
    mode            TEXT    NOT NULL,              -- metadata | incremental
    status          TEXT    NOT NULL,              -- completed | partial | cancelled
    started_at      TEXT    NOT NULL,
    finished_at     TEXT,
    files_seen      INTEGER NOT NULL DEFAULT 0,
    bytes_seen      INTEGER NOT NULL DEFAULT 0,
    errors          INTEGER NOT NULL DEFAULT 0,
    is_complete     INTEGER NOT NULL DEFAULT 0     -- 1 kun når status = completed
);

CREATE INDEX idx_scan_history_source ON scan_history (source_id, id);

CREATE TABLE scan_history_files (
    history_id      INTEGER NOT NULL REFERENCES scan_history(id) ON DELETE CASCADE,
    full_path       TEXT    NOT NULL,
    size_bytes      INTEGER NOT NULL,
    modified_at     TEXT,
    file_hash       TEXT,                          -- sist kjente sha256, hvis tilgjengelig
    present         INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (history_id, full_path)
);

CREATE INDEX idx_scan_history_files_path ON scan_history_files (full_path);

CREATE TABLE scan_job_profiles (
    scan_job_id     INTEGER NOT NULL REFERENCES scan_jobs(id) ON DELETE CASCADE,
    profile_id      INTEGER NOT NULL REFERENCES scan_profiles(id) ON DELETE CASCADE,
    PRIMARY KEY (scan_job_id, profile_id)
);

CREATE TABLE profile_sources (
    profile_id      INTEGER NOT NULL REFERENCES scan_profiles(id) ON DELETE CASCADE,
    source_id       INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    PRIMARY KEY (profile_id, source_id)
);

-- Etterslep fra fase 6: checkpoint for trygg gjenopptakelse av avbrutte
-- skannejobber (kap. 19: «Støtt avbrudd og trygg gjenopptakelse»).
ALTER TABLE scan_jobs ADD COLUMN resume_token TEXT;
ALTER TABLE scan_jobs ADD COLUMN dirs_seen INTEGER NOT NULL DEFAULT 0;
ALTER TABLE scan_jobs ADD COLUMN checkpoint_json TEXT;

CREATE INDEX idx_scan_jobs_resume ON scan_jobs (resume_token);
"""