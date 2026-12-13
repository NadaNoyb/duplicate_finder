"""Scanprofiler: gjenbrukbare skanneoppsett (Fase 6, kap. 13).

En profil lagrer navn, beskrivelse og innstillinger som JSON:
- kilder (lokale mapper og SMB-adresser),
- undermapper, ekskluderte mapper og filtypefilter,
- skannemodus og hashinnstillinger,
- nettverksbegrensninger,
- planlagt tidspunkt (reservert for seinere planlagte skanninger).

Profiler kan opprettes, redigeres, kopieres, aktiveres, deaktiveres og
slettes. Innstillingene valideres mot et fast skjema før lagring.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.logging_setup import get_logger
from database.database import Database

logger = get_logger("profiles")

# Gyldige verdier iht. PROJECT_SPEC.md kap. 13 og 7.
VALID_MODES = {"metadata", "candidate", "full", "incremental"}
VALID_HASH_ALGORITHMS = {"sha256"}

_DEFAULT_SETTINGS: dict = {
    "sources": [],            # [{"location": "...", "subfolder": ""}, ...]
    "exclude_dirs": [],       # mappenavn som ekskluderes
    "include_dirs": None,     # direkte undermapper som skannes rekursivt
    "exclude_extensions": [],  # filendelser som utelates
    "include_hidden": False,
    "file_types": [],         # ["txt", "pdf"] eller ["*"] for alle
    "scan_mode": "metadata",
    "hash": {
        "algorithm": "sha256",
        "enabled": False,
    },
    "network": {
        "max_parallel": 2,
        "timeout_seconds": 30,
    },
    "schedule": None,         # reservert: ISO-tidspunkt for planlagt skanning
}


class ProfileError(Exception):
    """Feil ved profilhåndtering, med maskinlesbar feilkode."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ScanProfile:
    """Gjenbrukbar skanneprofil."""

    name: str
    description: str = ""
    settings: dict = field(default_factory=dict)
    active: bool = True
    profile_id: int | None = None

    def to_row(self) -> dict:
        return {
            "id": self.profile_id,
            "name": self.name,
            "description": self.description,
            "settings": self.settings,
            "active": self.active,
        }


def default_settings() -> dict:
    """Dyp kopi av standardinnstillingene."""
    return json.loads(json.dumps(_DEFAULT_SETTINGS))


def validate_settings(settings: dict) -> dict:
    """Valider og normaliser innstillinger. Kaster ProfileError ved feil.

    Ukjente nøkler behandles som feil slik at profiler ikke kan inneholde
    data programmet ikke forstår.
    """
    if not isinstance(settings, dict):
        raise ProfileError("invalid_settings", "Innstillinger må være et objekt.")

    unknown = set(settings) - set(_DEFAULT_SETTINGS)
    if unknown:
        raise ProfileError(
            "unknown_setting",
            "Ukjente innstillinger: " + ", ".join(sorted(unknown)),
        )

    merged = default_settings()
    merged.update(settings)

    mode = merged["scan_mode"]
    if mode not in VALID_MODES:
        raise ProfileError(
            "invalid_mode",
            f"Ugyldig skannemodus: {mode!r}. Gyldige: {sorted(VALID_MODES)}",
        )

    sources = merged["sources"]
    if not isinstance(sources, list):
        raise ProfileError("invalid_sources", "Kilder må være en liste.")
    for entry in sources:
        if not isinstance(entry, dict) or not entry.get("location"):
            raise ProfileError(
                "invalid_source", "Hver kilde må ha en 'location'."
            )

    exclude_dirs = merged["exclude_dirs"]
    if not isinstance(exclude_dirs, list) or not all(
        isinstance(name, str) for name in exclude_dirs
    ):
        raise ProfileError(
            "invalid_exclude_dirs", "Ekskluderte mappenavn må være en liste."
        )

    include_dirs = merged["include_dirs"]
    if include_dirs is not None and (
        not isinstance(include_dirs, list)
        or not all(isinstance(path, str) for path in include_dirs)
    ):
        raise ProfileError(
            "invalid_include_dirs", "Inkluderte mapper må være en liste eller tom."
        )

    exclude_extensions = merged["exclude_extensions"]
    if not isinstance(exclude_extensions, list) or not all(
        isinstance(extension, str) for extension in exclude_extensions
    ):
        raise ProfileError(
            "invalid_exclude_extensions",
            "Utelatte filendelser må være en liste.",
        )

    file_types = merged["file_types"]
    if not isinstance(file_types, list) or not all(
        isinstance(t, str) for t in file_types
    ):
        raise ProfileError("invalid_file_types", "Filtypefilter må være en liste.")

    hash_settings = merged["hash"]
    algorithm = hash_settings.get("algorithm", "sha256")
    if algorithm not in VALID_HASH_ALGORITHMS:
        raise ProfileError(
            "invalid_hash_algorithm",
            f"Ugyldig hashalgoritme: {algorithm!r}",
        )

    network = merged["network"]
    if not isinstance(network.get("max_parallel", 1), int) or network["max_parallel"] < 1:
        raise ProfileError("invalid_network", "max_parallel må være et heltall ≥ 1.")

    return merged


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class ProfileManager:
    """CRUD for scanprofiler lagret i `scan_profiles`."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # -- lesing -------------------------------------------------------------

    def list_all(self, include_inactive: bool = True) -> list[ScanProfile]:
        sql = "SELECT * FROM scan_profiles"
        if not include_inactive:
            sql += " WHERE active = 1"
        sql += " ORDER BY name"
        return [self._from_row(row) for row in self._db.connection.execute(sql)]

    def get(self, profile_id: int) -> ScanProfile:
        row = self._db.connection.execute(
            "SELECT * FROM scan_profiles WHERE id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            raise ProfileError("not_found", f"Profil finnes ikke: {profile_id}")
        return self._from_row(row)

    def get_by_name(self, name: str) -> ScanProfile | None:
        row = self._db.connection.execute(
            "SELECT * FROM scan_profiles WHERE name = ?", (name,)
        ).fetchone()
        return self._from_row(row) if row else None

    # -- skriving -----------------------------------------------------------

    def create(self, profile: ScanProfile) -> int:
        settings = validate_settings(profile.settings)
        name = profile.name.strip()
        if not name:
            raise ProfileError("invalid_name", "Profilen må ha et navn.")
        if self.get_by_name(name) is not None:
            raise ProfileError("duplicate_name", f"Profilen finnes allerede: {name}")
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO scan_profiles (name, description, settings_json, active)"
                " VALUES (?, ?, ?, ?)",
                (name, profile.description,
                 json.dumps(settings, ensure_ascii=False),
                 1 if profile.active else 0),
            )
            profile_id = int(cursor.lastrowid)
        logger.info("Opprettet scanprofil %r (id %d)", name, profile_id)
        return profile_id

    def update(self, profile: ScanProfile) -> None:
        if profile.profile_id is None:
            raise ProfileError("not_found", "Profilen har ikke noe ID.")
        settings = validate_settings(profile.settings)
        name = profile.name.strip()
        if not name:
            raise ProfileError("invalid_name", "Profilen må ha et navn.")
        existing = self.get_by_name(name)
        if existing is not None and existing.profile_id != profile.profile_id:
            raise ProfileError("duplicate_name", f"Profilen finnes allerede: {name}")
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE scan_profiles SET name = ?, description = ?,"
                " settings_json = ?, active = ?, updated_at = ?"
                " WHERE id = ?",
                (name, profile.description,
                 json.dumps(settings, ensure_ascii=False),
                 1 if profile.active else 0, _now(), profile.profile_id),
            )

    def copy(self, profile_id: int, new_name: str) -> int:
        """Kopier en profil til et nytt navn (kap. 13)."""
        original = self.get(profile_id)
        new_name = new_name.strip()
        if not new_name:
            raise ProfileError("invalid_name", "Profilen må ha et navn.")
        if self.get_by_name(new_name) is not None:
            raise ProfileError("duplicate_name", f"Profilen finnes allerede: {new_name}")
        copy = ScanProfile(
            name=new_name,
            description=original.description,
            settings=dict(original.settings),
            active=original.active,
        )
        return self.create(copy)

    def set_active(self, profile_id: int, active: bool) -> None:
        """Aktiver eller deaktiver en profil (kap. 13)."""
        self.get(profile_id)  # verifiser at profilen finnes
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE scan_profiles SET active = ?, updated_at = ? WHERE id = ?",
                (1 if active else 0, _now(), profile_id),
            )

    def delete(self, profile_id: int) -> None:
        self.get(profile_id)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM scan_profiles WHERE id = ?", (profile_id,))

    # -- tilknyttede kilder ---------------------------------------------------

    def set_sources(self, profile_id: int, source_ids: list[int]) -> None:
        self.get(profile_id)
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM profile_sources WHERE profile_id = ?", (profile_id,)
            )
            conn.executemany(
                "INSERT OR IGNORE INTO profile_sources (profile_id, source_id)"
                " VALUES (?, ?)",
                [(profile_id, sid) for sid in source_ids],
            )

    def source_ids(self, profile_id: int) -> list[int]:
        rows = self._db.connection.execute(
            "SELECT source_id FROM profile_sources WHERE profile_id = ?",
            (profile_id,),
        ).fetchall()
        return [int(row["source_id"]) for row in rows]

    # -- internt -------------------------------------------------------------

    @staticmethod
    def _from_row(row: sqlite3.Row) -> ScanProfile:
        try:
            settings = json.loads(row["settings_json"])
        except json.JSONDecodeError:
            settings = default_settings()
        return ScanProfile(
            name=row["name"],
            description=row["description"] or "",
            settings=settings,
            active=bool(row["active"]),
            profile_id=int(row["id"]),
        )