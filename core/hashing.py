"""SHA-256-hashing av filer (Fase 3, jfr. PROJECT_SPEC.md kap. 10).

Hashing skjer med streaming/chunking – filen leses aldri hele inn i RAM.
Filstørrelse og endringstid sjekkes før og etter hashing, slik at filer
som endres underveis merkes som ugyldige (kap. 10).
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from app.logging_setup import get_logger

logger = get_logger("hashing")

DEFAULT_ALGORITHM = "sha256"
_CHUNK_SIZE = 1024 * 1024  # 1 MiB – begrenser minne og NAS-påvirkning


@dataclass(frozen=True)
class FileSnapshot:
    """Metadata snapshot brukt til å oppdage endringer under hashing."""

    size_bytes: int
    modified_at: datetime | None


@dataclass
class HashResult:
    """Resultat av hashing av én fil."""

    file_path: Path
    algorithm: str
    hash_value: str | None
    valid: bool
    error: str | None = None


class HashCancelled(Exception):
    """Kastet når hashing avbrytes av brukeren."""


def snapshot_file(path: Path) -> FileSnapshot:
    """Les metadata for en fil før/etter hashing."""
    stat = path.stat()
    modified = datetime.fromtimestamp(stat.st_mtime)
    return FileSnapshot(size_bytes=stat.st_size, modified_at=modified)


def hash_file(
    path: Path,
    open_read: Callable[[Path], object],
    algorithm: str = DEFAULT_ALGORITHM,
    cancel_event: threading.Event | None = None,
) -> HashResult:
    """Hash én fil med streaming.

    `open_read` må returnere et binært lesespor. Metadata sjekkes før og
    etter; endring underveis gir `valid=False` (kap. 10).
    """
    try:
        before = snapshot_file(path)
    except OSError as exc:
        return HashResult(path, algorithm, None, False, f"stat_feilet: {exc}")

    digest = hashlib.new(algorithm)
    try:
        with open_read(path) as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise HashCancelled()
                chunk = handle.read(_CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
    except HashCancelled:
        raise
    except OSError as exc:
        return HashResult(path, algorithm, None, False, f"lesing_feilet: {exc}")

    try:
        after = snapshot_file(path)
    except OSError as exc:
        return HashResult(path, algorithm, None, False, f"stat_feilet: {exc}")

    if before != after:
        # Filen endret seg under hashing – resultatet godkjennes ikke.
        return HashResult(
            path, algorithm, digest.hexdigest(), False, "endret_under_hashing"
        )

    return HashResult(path, algorithm, digest.hexdigest(), True)


def hash_files(
    paths: list[Path],
    open_read: Callable[[Path], object],
    algorithm: str = DEFAULT_ALGORITHM,
    cancel_event: threading.Event | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> list[HashResult]:
    """Hash en liste med filer sekvensielt, med frivillig avbrytelse."""
    results: list[HashResult] = []
    for index, path in enumerate(paths, start=1):
        if cancel_event is not None and cancel_event.is_set():
            break
        results.append(hash_file(path, open_read, algorithm, cancel_event))
        if progress is not None:
            progress(index, len(paths))
    return results