"""SQLite-database med versjonert migreringsmekanisme.

Krav iht. PROJECT_SPEC.md kap. 18:
- Databaseversjonering og migrering.
- Transaksjoner ved oppdatering.
- Ingen passord i klartekst.
- Databasen skal kunne gjenoppbygges ved ny skanning.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.logging_setup import get_logger
from database.migrations.initial_schema import CURRENT_SCHEMA_VERSION, MIGRATIONS

logger = get_logger("database")

_MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


class Database:
    """Tynn wrapper rundt SQLite-tilkoblingen med migreringsstøtte."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._connection: sqlite3.Connection | None = None

    # -- livssyklus ---------------------------------------------------------

    def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: skannetråden (QThread) trenger tilgang.
        # All tilgang fra worker-tråden skjer sekvensielt i én operasjon om
        # gangen via repositories, aldri samtidige operasjoner.
        self._connection = sqlite3.connect(
            self.path, check_same_thread=False, timeout=30
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> "Database":
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("Databasen er ikke åpen. kall connect() først.")
        return self._connection

    # -- migrering ----------------------------------------------------------

    def current_version(self) -> int:
        row = self.connection.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()
        return int(row["v"] or 0)

    def migrate(self) -> int:
        """Kjør alle ikke-appliserte migreringer. Returnerer ny versjon."""
        self.connection.execute(_MIGRATIONS_TABLE)
        self.connection.commit()

        version = self.current_version()
        for target in sorted(v for v in MIGRATIONS if v > version):
            logger.info("Migrerer database til versjon %d", target)
            with self.transaction():
                self.connection.executescript(MIGRATIONS[target])
                self.connection.execute(
                    "INSERT INTO schema_migrations (version) VALUES (?)", (target,)
                )
        return self.current_version()

    # -- generelle operasjoner ----------------------------------------------

    def transaction(self):
        """Konteksthåndterer for trygge oppdateringer (kommitter/rullback)."""
        return _Transaction(self)


class _Transaction:
    def __init__(self, db: Database) -> None:
        self._db = db

    def __enter__(self) -> sqlite3.Connection:
        return self._db.connection

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self._db.connection.commit()
        else:
            self._db.connection.rollback()
        return False


def rebuild_database(db: Database) -> None:
    """Gjenoppbygg databasen (kap. 18): fjern alt innhold og migrer på nytt.

    Kilder, skannejobber og resultater mistes; dette skal bare skje bevisst.
    """
    # Slett alle tabeller, ikke bare migrasjonshistorikken, slik at
    # migreringene kan kjøres på nytt fra bunnen.
    db.connection.execute("PRAGMA foreign_keys = OFF")
    try:
        tables = [
            row["name"]
            for row in db.connection.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for name in tables:
            db.connection.execute(f'DROP TABLE IF EXISTS "{name}"')
        db.connection.commit()
    finally:
        db.connection.execute("PRAGMA foreign_keys = ON")
    db.close()
    db.connect()
    db.migrate()