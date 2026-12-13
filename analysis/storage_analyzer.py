"""Lagringsanalyse (Fase 7, jfr. PROJECT_SPEC.md kap. 15).

Analyserer lagringsbruk per kilde, per mappe og per filtype, største
filer, mapper med mange duplikatkandidater, bekreftede duplikater og
potensielt frigjørbar plass.

All analyse er skrivebeskyttet og basert på metadata i databasen; ingen
filåpninger utover det hashingen allerede har gjort.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from app.logging_setup import get_logger
from database.database import Database

logger = get_logger("storage_analyzer")


@dataclass
class SourceUsage:
    """Lagringsbruk per kilde."""

    source_id: int
    display_name: str
    file_count: int
    total_bytes: int


@dataclass
class FolderUsage:
    """Lagringsbruk per mappe (nåværende nivå i trestrukturen)."""

    folder: str
    file_count: int
    total_bytes: int


@dataclass
class FileTypeUsage:
    """Lagringsbruk per filtype (utvidelse; tom utvidelse = 'ingen')."""

    extension: str
    file_count: int
    total_bytes: int


@dataclass
class LargestFile:
    file_id: int
    file_name: str
    relative_path: str
    size_bytes: int
    source: str


@dataclass
class DuplicateFolder:
    """Mappe med mange duplikatkandidater."""

    folder: str
    candidate_count: int
    total_bytes: int


@dataclass
class StorageReport:
    """Samlet lagringsanalyse."""

    sources: list[SourceUsage] = field(default_factory=list)
    folders: list[FolderUsage] = field(default_factory=list)
    file_types: list[FileTypeUsage] = field(default_factory=list)
    largest_files: list[LargestFile] = field(default_factory=list)
    duplicate_folders: list[DuplicateFolder] = field(default_factory=list)
    confirmed_duplicate_files: int = 0
    confirmed_duplicate_bytes: int = 0
    reclaimable_bytes: int = 0

    @property
    def total_files(self) -> int:
        return sum(s.file_count for s in self.sources)

    @property
    def total_bytes(self) -> int:
        return sum(s.total_bytes for s in self.sources)


def _folder_of(relative_path: str) -> str:
    """Mappe for en relativ sti; '(rot)' for filer i roten."""
    parent = PurePosixPath(relative_path).parent
    text = str(parent)
    return "(rot)" if text == "." else text


def analyze_storage(
    db: Database,
    top_n: int = 20,
    folder_depth: int = 1,
) -> StorageReport:
    """Kjør full lagringsanalyse mot databasen.

    `top_n`: antall største filer og duplikatmapper som rapporteres.
    `folder_depth`: hvor mange sti-nivåer som grupperes per mappe
    (1 = øverste nivå under roten).
    """
    conn = db.connection
    report = StorageReport()

    # -- per kilde -----------------------------------------------------------
    report.sources = [
        SourceUsage(
            source_id=int(row["id"]),
            display_name=row["display_name"],
            file_count=int(row["file_count"]),
            total_bytes=int(row["total_bytes"]),
        )
        for row in conn.execute(
            "SELECT s.id, s.display_name, COUNT(f.id) AS file_count,"
            " COALESCE(SUM(f.size_bytes), 0) AS total_bytes"
            " FROM sources s LEFT JOIN files f ON f.source_id = s.id"
            " GROUP BY s.id ORDER BY total_bytes DESC"
        )
    ]

    # -- per mappe -----------------------------------------------------------
    folder_rows = conn.execute(
        "SELECT relative_path, size_bytes FROM files"
    ).fetchall()
    folder_totals: dict[str, list[int]] = {}
    for row in folder_rows:
        folder = _folder_at_depth(row["relative_path"], folder_depth)
        entry = folder_totals.setdefault(folder, [0, 0])
        entry[0] += 1
        entry[1] += int(row["size_bytes"])
    report.folders = sorted(
        (
            FolderUsage(folder=folder, file_count=count, total_bytes=total)
            for folder, (count, total) in folder_totals.items()
        ),
        key=lambda f: f.total_bytes,
        reverse=True,
    )

    # -- per filtype ---------------------------------------------------------
    report.file_types = sorted(
        (
            FileTypeUsage(
                extension=row["extension"] or "(ingen)",
                file_count=int(row["file_count"]),
                total_bytes=int(row["total_bytes"]),
            )
            for row in conn.execute(
                "SELECT extension, COUNT(*) AS file_count,"
                " COALESCE(SUM(size_bytes), 0) AS total_bytes"
                " FROM files GROUP BY extension"
            )
        ),
        key=lambda t: t.total_bytes,
        reverse=True,
    )

    # -- største filer ---------------------------------------------------------
    report.largest_files = [
        LargestFile(
            file_id=int(row["id"]),
            file_name=row["file_name"],
            relative_path=row["relative_path"],
            size_bytes=int(row["size_bytes"]),
            source=row["source"],
        )
        for row in conn.execute(
            "SELECT f.id, f.file_name, f.relative_path, f.size_bytes,"
            " s.display_name AS source"
            " FROM files f JOIN sources s ON s.id = f.source_id"
            " ORDER BY f.size_bytes DESC LIMIT ?",
            (top_n,),
        )
    ]

    # -- bekreftede duplikater og frigjørbar plass ----------------------------
    # Forsiktig beregning iht. kap. 12.1: antall kopier minus én per gruppe,
    # kun for grupper der alle medlemmer har samme størrelse.
    groups = conn.execute(
        "SELECT id FROM duplicate_groups WHERE category = 'confirmed'"
    ).fetchall()
    for group in groups:
        members = conn.execute(
            "SELECT f.size_bytes FROM duplicate_group_members m"
            " JOIN files f ON f.id = m.file_id WHERE m.group_id = ?",
            (group["id"],),
        ).fetchall()
        sizes = {int(m["size_bytes"]) for m in members}
        report.confirmed_duplicate_files += len(members)
        report.confirmed_duplicate_bytes += sum(
            int(m["size_bytes"]) for m in members
        )
        if len(sizes) == 1 and len(members) > 1:
            report.reclaimable_bytes += sizes.pop() * (len(members) - 1)

    # -- mapper med mange duplikatkandidater ----------------------------------
    # Grupper alle kandidatmedlemmer på tvers av gruppene og tell per mappe.
    member_rows = conn.execute(
        "SELECT f.relative_path, f.size_bytes FROM duplicate_group_members m"
        " JOIN files f ON f.id = m.file_id"
        " JOIN duplicate_groups g ON g.id = m.group_id"
    ).fetchall()
    dup_folders: dict[str, list[int]] = {}
    for row in member_rows:
        folder = _folder_at_depth(row["relative_path"], folder_depth)
        entry = dup_folders.setdefault(folder, [0, 0])
        entry[0] += 1
        entry[1] += int(row["size_bytes"])
    report.duplicate_folders = sorted(
        (
            DuplicateFolder(folder=folder, candidate_count=count,
                            total_bytes=total)
            for folder, (count, total) in dup_folders.items()
            if count > 1
        ),
        key=lambda d: d.candidate_count,
        reverse=True,
    )[:top_n]

    logger.info(
        "Lagringsanalyse: %d filer, %d bytes, frigjørbar plass %d bytes",
        report.total_files, report.total_bytes, report.reclaimable_bytes,
    )
    return report


def _folder_at_depth(relative_path: str, depth: int) -> str:
    """Grupperingsnøkkel for mappeanalyse med gitt dyp."""
    parts = PurePosixPath(relative_path).parent.parts
    if not parts:
        return "(rot)"
    return "/".join(parts[:depth])


def format_bytes(num_bytes: int) -> str:
    """Menneskellesbar størrelse (binære prefikser)."""
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"  # pragma: no cover