"""Repositories for databaseoperasjoner.

GUI og øvrige lag skal ikke jobbe direkte mot SQL; operasjoner samles her
(jfr. PROJECT_SPEC.md kap. 20).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from database.database import Database
from sources.base_source import SourceInfo, SourceKind


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class SourceRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def insert(self, info: SourceInfo, username: str | None = None) -> int:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO sources (kind, display_name, location, username)"
                " VALUES (?, ?, ?, ?)",
                (info.kind.value, info.display_name, info.location, username),
            )
            return int(cursor.lastrowid)

    def get_by_location(self, kind: SourceKind, location: str) -> int | None:
        row = self._db.connection.execute(
            "SELECT id FROM sources WHERE kind = ? AND location = ?",
            (kind.value, location),
        ).fetchone()
        return int(row["id"]) if row else None

    def get_or_insert(self, info: SourceInfo, username: str | None = None) -> int:
        existing = self.get_by_location(info.kind, info.location)
        if existing is not None:
            if username is not None:
                with self._db.transaction() as conn:
                    conn.execute(
                        "UPDATE sources SET username = ? WHERE id = ?",
                        (username, existing),
                    )
            return existing
        return self.insert(info, username)

    def get_username(self, kind: SourceKind, location: str) -> str | None:
        row = self._db.connection.execute(
            "SELECT username FROM sources WHERE kind = ? AND location = ?",
            (kind.value, location),
        ).fetchone()
        return row["username"] if row else None

    def list_smb_sources(self) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT id, display_name, location, username FROM sources"
            " WHERE kind = ? ORDER BY display_name, location",
            (SourceKind.SMB.value,),
        ).fetchall()

    def save_smb_connection(
        self, info: SourceInfo, username: str | None
    ) -> int:
        if info.kind != SourceKind.SMB:
            raise ValueError("En SMB-tilkobling må ha SMB-kildetype.")
        source_id = self.get_or_insert(info)
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE sources SET username = ? WHERE id = ?",
                (username, source_id),
            )
        return source_id

    def list_all(self) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM sources ORDER BY display_name"
        ).fetchall()


class FileRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def insert_batch(
        self,
        source_id: int,
        rows: list[tuple[str, str, str, str | None, int, str | None]],
    ) -> None:
        """Sett inn filrader i én transaksjon.

        Hver rad: (full_path, relative_path, file_name, extension,
        size_bytes, modified_at).
        """
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO files"
                " (source_id, full_path, relative_path, file_name, extension,"
                "  size_bytes, modified_at, check_status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')",
                [
                    (source_id, full, rel, name, ext, size, modified)
                    for full, rel, name, ext, size, modified in rows
                ],
            )

    def set_normalization(
        self,
        file_id: int,
        normalized_name: str,
        revision_label: str | None,
    ) -> None:
        """Lagre normalisert navn og revisjonsmerke (fase 2)."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE files SET normalized_name = ?, revision_label = ?"
                " WHERE id = ?",
                (normalized_name, revision_label, file_id),
            )

    def delete_by_ids(self, file_ids: list[int]) -> None:
        """Fjern metadata for filer som ble slettet fra filsystemet."""
        if not file_ids:
            return
        with self._db.transaction() as conn:
            conn.executemany(
                "DELETE FROM files WHERE id = ?",
                [(file_id,) for file_id in file_ids],
            )
            conn.execute(
                "DELETE FROM duplicate_groups"
                " WHERE (SELECT COUNT(*) FROM duplicate_group_members"
                " WHERE duplicate_group_members.group_id = duplicate_groups.id)"
                " < 2"
            )

    def list_all(self) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM files ORDER BY file_name"
        ).fetchall()

    def count_for_source(self, source_id: int) -> int:
        row = self._db.connection.execute(
            "SELECT COUNT(*) AS n FROM files WHERE source_id = ?", (source_id,)
        ).fetchone()
        return int(row["n"])

    def list_for_source(self, source_id: int) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM files WHERE source_id = ? ORDER BY file_name",
            (source_id,),
        ).fetchall()


class ScanCacheRepository:
    """Fjerner indekserte skanneresultater uten å slette kilder eller historikk."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def clear(self) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM files")
            conn.execute("DELETE FROM duplicate_groups")
            conn.execute("DELETE FROM revision_families")
            conn.execute(
                "UPDATE scan_jobs SET resume_token = NULL, dirs_seen = 0,"
                " checkpoint_json = NULL"
            )


class ScanJobRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def start(self, mode: str, source_id: int) -> int:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO scan_jobs (mode, status) VALUES (?, 'running')",
                (mode,),
            )
            job_id = int(cursor.lastrowid)
            conn.execute(
                "INSERT INTO scan_job_sources (scan_job_id, source_id, status)"
                " VALUES (?, ?, 'running')",
                (job_id, source_id),
            )
            return job_id

    def finish(self, job_id: int, status: str, files_seen: int, bytes_seen: int,
               error_count: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE scan_jobs SET status = ?, finished_at = ?,"
                " files_seen = ?, bytes_seen = ?, error_count = ?"
                " WHERE id = ?",
                (status, _now(), files_seen, bytes_seen, error_count, job_id),
            )
            conn.execute(
                "UPDATE scan_job_sources SET status = ?"
                " WHERE scan_job_id = ?",
                (status, job_id),
            )

    def list_recent(self, limit: int = 20) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM scan_jobs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    # -- gjenopptak av avbrutte jobber (fase 6-etterslep, kap. 19) -----------

    def save_checkpoint(
        self, job_id: int, resume_token: str, dirs_seen: int,
        checkpoint_json: str,
    ) -> None:
        """Lagre løpende checkpoint slik at jobben kan gjenopptas trygt."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE scan_jobs SET resume_token = ?, dirs_seen = ?,"
                " checkpoint_json = ? WHERE id = ?",
                (resume_token, dirs_seen, checkpoint_json, job_id),
            )

    def get_interrupted(self, source_id: int) -> sqlite3.Row | None:
        """Siste avbrutte/ufullstendige jobb for en kilde som kan gjenopptas.

        Krever at jobben har et lagret checkpoint; jobber uten checkpoint
        kan ikke gjenopptas trygt og returneres derfor ikke.
        """
        return self._db.connection.execute(
            "SELECT j.* FROM scan_jobs j"
            " JOIN scan_job_sources js ON js.scan_job_id = j.id"
            " WHERE js.source_id = ? AND j.status IN ('cancelled', 'partial',"
            " 'failed') AND j.resume_token IS NOT NULL"
            " ORDER BY j.id DESC LIMIT 1",
            (source_id,),
        ).fetchone()

    def resume(self, job_id: int) -> None:
        """Merk en gjenopptatt jobb som kjørende igjen."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE scan_jobs SET status = 'running', finished_at = NULL"
                " WHERE id = ?",
                (job_id,),
            )
            conn.execute(
                "UPDATE scan_job_sources SET status = 'running'"
                " WHERE scan_job_id = ?",
                (job_id,),
            )


class ScanHistoryRepository:
    """Historikk over skanninger (fase 6, kap. 14 og 18).

    Én snapshot per fullført skanning av én kilde. Kun snapshots med
    `is_complete = 1` kan brukes som grunnlag for sammenligninger; en
    ufullstendig skanning skal aldri føre til at filer regnes som fjernet.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def record(
        self,
        job_id: int,
        source_id: int,
        mode: str,
        status: str,
        started_at: str,
        finished_at: str | None,
        files_seen: int,
        bytes_seen: int,
        errors: int,
        files: list[tuple[str, int, str | None, str | None]],
        profile_id: int | None = None,
    ) -> int:
        """Lagre et historikk-snapshot.

        `files`: [(full_path, size_bytes, modified_at, file_hash), ...].
        Returnerer history-ID.
        """
        is_complete = 1 if status == "completed" else 0
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO scan_history (scan_job_id, source_id, profile_id,"
                " mode, status, started_at, finished_at, files_seen, bytes_seen,"
                " errors, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, source_id, profile_id, mode, status, started_at,
                 finished_at, files_seen, bytes_seen, errors, is_complete),
            )
            history_id = int(cursor.lastrowid)
            conn.executemany(
                "INSERT INTO scan_history_files (history_id, full_path,"
                " size_bytes, modified_at, file_hash, present)"
                " VALUES (?, ?, ?, ?, ?, 1)",
                [
                    (history_id, path, size, modified, file_hash)
                    for path, size, modified, file_hash in files
                ],
            )
            return history_id

    def get(self, history_id: int) -> sqlite3.Row | None:
        return self._db.connection.execute(
            "SELECT * FROM scan_history WHERE id = ?", (history_id,)
        ).fetchone()

    def list_for_source(self, source_id: int, limit: int = 50) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM scan_history WHERE source_id = ? ORDER BY id DESC LIMIT ?",
            (source_id, limit),
        ).fetchall()

    def list_recent(self, limit: int = 50) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT h.*, s.display_name FROM scan_history h"
            " JOIN sources s ON s.id = h.source_id"
            " ORDER BY h.id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def latest_complete(self, source_id: int) -> sqlite3.Row | None:
        """Siste fullstendige snapshot for en kilde (kap. 14)."""
        return self._db.connection.execute(
            "SELECT * FROM scan_history WHERE source_id = ? AND is_complete = 1"
            " ORDER BY id DESC LIMIT 1",
            (source_id,),
        ).fetchone()

    def files_for(self, history_id: int) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM scan_history_files WHERE history_id = ?"
            " ORDER BY full_path",
            (history_id,),
        ).fetchall()


class ScanErrorRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def insert(self, job_id: int, source_id: int, code: str, path: str,
               message: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO scan_errors (scan_job_id, source_id, file_path,"
                " error_code, message) VALUES (?, ?, ?, ?, ?)",
                (job_id, source_id, path, code, message),
            )

    def list_for_job(self, job_id: int) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM scan_errors WHERE scan_job_id = ? ORDER BY id",
            (job_id,),
        ).fetchall()


class FileHashRepository:
    """Lagring av hashresultater (fase 3, kap. 10 og 18)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert(
        self,
        file_id: int,
        algorithm: str,
        hash_value: str,
        valid: bool = True,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO file_hashes (file_id, algorithm, hash_value, valid)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT (file_id, algorithm) DO UPDATE SET"
                " hash_value = excluded.hash_value,"
                " valid = excluded.valid,"
                " computed_at = datetime('now')",
                (file_id, algorithm, hash_value, 1 if valid else 0),
            )

    def set_check_status(self, file_id: int, status: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE files SET check_status = ?, last_checked_at = ?"
                " WHERE id = ?",
                (status, _now(), file_id),
            )

    def get_for_file(self, file_id: int, algorithm: str = "sha256"):
        return self._db.connection.execute(
            "SELECT * FROM file_hashes WHERE file_id = ? AND algorithm = ?",
            (file_id, algorithm),
        ).fetchone()

    def list_by_hash(self, hash_value: str, algorithm: str = "sha256"):
        return self._db.connection.execute(
            "SELECT f.*, h.hash_value FROM file_hashes h"
            " JOIN files f ON f.id = h.file_id"
            " WHERE h.hash_value = ? AND h.algorithm = ? AND h.valid = 1",
            (hash_value, algorithm),
        ).fetchall()


class DuplicateGroupRepository:
    """Lagring av bekreftede duplikater (fase 3, kap. 9.1 og 18)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create_group(
        self, category: str, size_bytes: int | None, explanation: str,
        file_ids: list[int],
    ) -> int:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO duplicate_groups"
                " (category, size_bytes, explanation) VALUES (?, ?, ?)",
                (category, size_bytes, explanation),
            )
            group_id = int(cursor.lastrowid)
            conn.executemany(
                "INSERT OR IGNORE INTO duplicate_group_members"
                " (group_id, file_id) VALUES (?, ?)",
                [(group_id, file_id) for file_id in file_ids],
            )
            return group_id

    def list_groups(self) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM duplicate_groups ORDER BY id"
        ).fetchall()

    def members(self, group_id: int) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT f.* FROM duplicate_group_members m"
            " JOIN files f ON f.id = m.file_id"
            " WHERE m.group_id = ? ORDER BY f.file_name",
            (group_id,),
        ).fetchall()

    def confirmed_with_files(self) -> list[sqlite3.Row]:
        """Bekreftede duplikater med filmetadata, nyest først per gruppe.

        Brukes av oppryddingsvisningen (kap. 17): filer uten tidspunkt
        sorteres sist, og nyeste fil foreslås beholdt.
        """
        return self._db.connection.execute(
            "SELECT g.id AS group_id, g.explanation, f.id AS file_id,"
            " f.full_path, f.relative_path, f.file_name, f.size_bytes,"
            " f.modified_at, s.display_name AS source_name,"
            " s.kind AS source_kind, s.location AS source_location"
            " FROM duplicate_groups g"
            " JOIN duplicate_group_members m ON m.group_id = g.id"
            " JOIN files f ON f.id = m.file_id"
            " JOIN sources s ON s.id = f.source_id"
            " WHERE g.category = 'confirmed'"
            " ORDER BY g.id,"
            " (f.modified_at IS NOT NULL) DESC, f.modified_at DESC, f.id"
        ).fetchall()

    def clear(self) -> None:
        """Fjern alle bekreftede duplikatgrupper før ny hashing."""
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM duplicate_groups")


class RevisionFamilyRepository:
    """Lagring av revisjonsfamilier (fase 2/5, kap. 11 og 18)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create_family(
        self, base_name: str, explanation: str,
        members: list[tuple[int, str | None]],
    ) -> int:
        """Opprett familie. members: [(file_id, revision_label), ...]."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO revision_families (base_name, explanation)"
                " VALUES (?, ?)",
                (base_name, explanation),
            )
            family_id = int(cursor.lastrowid)
            conn.executemany(
                "INSERT OR IGNORE INTO revision_family_members"
                " (family_id, file_id, revision_label) VALUES (?, ?, ?)",
                [(family_id, file_id, label) for file_id, label in members],
            )
            return family_id

    def list_families(self) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM revision_families ORDER BY id"
        ).fetchall()

    def members(self, family_id: int) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT f.*, rm.revision_label FROM revision_family_members rm"
            " JOIN files f ON f.id = rm.file_id"
            " WHERE rm.family_id = ? ORDER BY rm.revision_label, f.file_name",
            (family_id,),
        ).fetchall()

    def clear(self) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM revision_families")


class NormalizationRuleRepository:
    """CRUD for normaliseringsregler (fase 2, kap. 8)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def seed_defaults(self, rules: list[tuple[str, str]]) -> None:
        """Sett inn standardreglene dersom tabellen er tom."""
        existing = self._db.connection.execute(
            "SELECT COUNT(*) AS n FROM normalization_rules"
        ).fetchone()
        if existing["n"]:
            return
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO normalization_rules"
                " (name, pattern, enabled, priority) VALUES (?, ?, 1, ?)",
                [(name, pattern, 100 + i) for i, (name, pattern) in enumerate(rules)],
            )

    def list_all(self) -> list[sqlite3.Row]:
        return self._db.connection.execute(
            "SELECT * FROM normalization_rules ORDER BY priority, id"
        ).fetchall()

    def set_enabled(self, name: str, enabled: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE normalization_rules SET enabled = ? WHERE name = ?",
                (1 if enabled else 0, name),
            )
