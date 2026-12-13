"""Valg og sletting av duplikater (kap. 17: sikker opprydding).

Foreslår hvilke filer som kan slettes i en bekreftet duplikatgruppe:
den nyeste filen (nyeste `modified_at`) foreslås beholdt, mens de eldste
kopiene markeres for sletting. Sletting skjer aldri automatisk – brukeren
velger eksplisitt hva som skal slettes, og alle handlinger logges.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

logger = logging.getLogger("cleanup")


@dataclass(frozen=True)
class CleanupFile:
    """Én fil i en duplikatgruppe, med metadata til slettevalg."""

    file_id: int
    full_path: str
    relative_path: str
    file_name: str
    size_bytes: int
    modified_at: str | None  # "YYYY-MM-DD HH:MM:SS" (UTC) eller None
    source_name: str = ""
    source_kind: str = "local"
    source_location: str = ""


@dataclass(frozen=True)
class CleanupGroup:
    """Bekreftet gruppe eller navnebasert kandidat som kan gjennomgås."""

    group_id: int | None
    explanation: str
    files: list[CleanupFile] = field(default_factory=list)
    category: str = "confirmed"

    @property
    def size_bytes(self) -> int:
        sizes = {f.size_bytes for f in self.files}
        return sizes.pop() if len(sizes) == 1 else 0


def _time_key(f: CleanupFile) -> tuple[int, str]:
    """Sorteringsnøkkel per fil: nyest først, deretter lavest file_id.

    Filer uten tidspunkt plasseres sist. ISO-tidsstempler er
    leksegrikke, så strengsammenligning gir riktig kronologisk rekkefølge.
    """
    return (f.modified_at or "", -f.file_id)


def suggest_keep(files: list[CleanupFile]) -> CleanupFile | None:
    """Filen som foreslås beholdt: den med nyest `modified_at`.

    Ved likt tidspunkt velges laveste `file_id`, slik at valget er
    deterministisk.
    """
    if not files:
        return None
    return max(files, key=_time_key)


def build_cleanup_groups(
    groups: list[tuple[int, str, list[CleanupFile]]],
) -> list[CleanupGroup]:
    """Bygg oppryddingsgrupper fra (group_id, forklaring, filer).

    Filene i hver gruppe sorteres nyest først.
    """
    result = []
    for group_id, explanation, files in groups:
        result.append(
            CleanupGroup(
                group_id=group_id,
                explanation=explanation,
                files=sorted(files, key=_time_key, reverse=True),
            )
        )
    return result


def delete_files(paths: list[str]) -> tuple[list[str], list[str]]:
    """Slett filene på `paths`. Returnerer slettede stier og feilmeldinger.

    Sletting skjer aldri automatisk: kallet må komme fra et eksplisitt
    brukervalg med forhåndsvisning og bekreftelse (kap. 17).
    """
    deleted_paths: list[str] = []
    errors: list[str] = []
    for path in paths:
        try:
            os.remove(path)
            deleted_paths.append(path)
            logger.info("Slettet duplikat: %s", path)
        except OSError as exc:
            message = f"{path}: {exc}"
            errors.append(message)
            logger.error("Kunne ikke slette %s: %s", path, exc)
    return deleted_paths, errors