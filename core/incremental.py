"""Inkrementell skanning og historisk sammenligning (Fase 6, kap. 14).

Sammenligner en fersk skanning mot siste fullstendige historikk-snapshot
for samme kilde og klassifiserer filer som:

- `new`:     ikke sett i forrige snapshot,
- `changed`: sett tidligere, men størrelse eller endringstidspunkt er annerledes,
- `missing`: lå i snapshotet, men ikke i den nye skanningen,
- `moved`:   fjernet ét sted og lagt til ett annet med samme størrelse,
             hash og endringstidspunkt (mulig flytting/omdøping),
- `unchanged`: som før.

Sikkerhetsregel (kap. 14): filer skal aldri registreres som fjernet fra en
ufullstendig skanning. Sammenligningen krever derfor at både det nye
skanneresultatet og snapshotet er fullstendige.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.logging_setup import get_logger
from database.repositories import ScanHistoryRepository

logger = get_logger("incremental")


class ChangeKind(str, Enum):
    NEW = "new"
    CHANGED = "changed"
    MISSING = "missing"
    MOVED = "moved"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class FileChange:
    """Én endring mellom to skannesnapshots."""

    kind: ChangeKind
    path: str
    size_bytes: int | None = None
    previous_path: str | None = None  # for MOVED: den gamle plassen


@dataclass
class ScanDiff:
    """Resultat av sammenligningen av én kilde over tid."""

    source_id: int
    baseline_history_id: int | None
    changes: list[FileChange] = field(default_factory=list)

    def by_kind(self, kind: ChangeKind) -> list[FileChange]:
        return [c for c in self.changes if c.kind == kind]

    @property
    def new_files(self) -> list[FileChange]:
        return self.by_kind(ChangeKind.NEW)

    @property
    def changed_files(self) -> list[FileChange]:
        return self.by_kind(ChangeKind.CHANGED)

    @property
    def missing_files(self) -> list[FileChange]:
        return self.by_kind(ChangeKind.MISSING)

    @property
    def moved_files(self) -> list[FileChange]:
        return self.by_kind(ChangeKind.MOVED)

    def summary(self) -> str:
        return (
            f"{len(self.new_files)} nye, {len(self.changed_files)} endret, "
            f"{len(self.missing_files)} fjernet, {len(self.moved_files)} flyttet"
        )


@dataclass(frozen=True)
class _SnapshotEntry:
    size_bytes: int
    modified_at: str | None
    file_hash: str | None


def diff_scans(
    history_repo: ScanHistoryRepository,
    source_id: int,
    current_files: list[tuple[str, int, str | None, str | None]],
    current_is_complete: bool,
) -> ScanDiff | None:
    """Sammenlign en fersk skanning mot siste fullstendige snapshot.

    `current_files`: [(full_path, size_bytes, modified_at, file_hash), ...].
    Returnerer None når det ikke finnes noe fullstendig snapshot å
    sammenligne med (første skanning av kilden).
    """
    baseline = history_repo.latest_complete(source_id)
    if baseline is None:
        logger.info(
            "Ingen fullstendig snapshot for kilde %d; ingen sammenligning", source_id
        )
        return None

    # Kap. 14: en ufullstendig skanning kan ikke konkludere med fjerning.
    allow_missing = current_is_complete

    previous: dict[str, _SnapshotEntry] = {
        row["full_path"]: _SnapshotEntry(
            size_bytes=int(row["size_bytes"]),
            modified_at=row["modified_at"],
            file_hash=row["file_hash"],
        )
        for row in history_repo.files_for(int(baseline["id"]))
    }
    current: dict[str, _SnapshotEntry] = {
        path: _SnapshotEntry(size, modified, file_hash)
        for path, size, modified, file_hash in current_files
    }

    seen_paths = set(previous)

    removed = {p: e for p, e in previous.items() if p not in current}

    # Mulige flyttinger/omdøpinger: samme størrelse, hash og tidspunkt.
    # En sti kan bare matches én gang; første sti (sortert) vinner.
    candidates: dict[tuple, list[str]] = {}
    for path, entry in removed.items():
        key = (entry.size_bytes, entry.file_hash, entry.modified_at)
        candidates.setdefault(key, []).append(path)

    claimed_old: set[str] = set()
    claimed_new: set[str] = set()
    moves: dict[str, str] = {}
    for path in sorted(current):
        entry = current[path]
        if entry.file_hash is None:
            continue
        key = (entry.size_bytes, entry.file_hash, entry.modified_at)
        for old_path in candidates.get(key, []):
            if old_path not in claimed_old:
                claimed_old.add(old_path)
                claimed_new.add(path)
                moves[path] = old_path
                break

    changes: list[FileChange] = []
    for path, entry in sorted(current.items()):
        if path in moves:
            changes.append(
                FileChange(ChangeKind.MOVED, path, entry.size_bytes, moves[path])
            )
            continue
        old = previous.get(path)
        if old is None:
            changes.append(FileChange(ChangeKind.NEW, path, entry.size_bytes))
        elif old.size_bytes != entry.size_bytes or old.modified_at != entry.modified_at:
            changes.append(FileChange(ChangeKind.CHANGED, path, entry.size_bytes))

    for old_path in sorted(removed):
        if old_path in claimed_old:
            continue
        if allow_missing:
            changes.append(FileChange(ChangeKind.MISSING, old_path))
        # Uten fullstendig skanning: utelat, ikke registrer som fjernet.

    changes.sort(key=lambda c: (c.kind.value, c.path))
    diff = ScanDiff(
        source_id=source_id,
        baseline_history_id=int(baseline["id"]),
        changes=changes,
    )
    logger.info("Historikksammenligning for kilde %d: %s", source_id, diff.summary())
    return diff