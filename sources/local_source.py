"""Lokal filkilde: interne disker, USB og valgte mapper.

Skanning er skrivebeskyttet og følger aldri symlinker (kap. 23).
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sources.base_source import (
    BaseSource,
    FileEntry,
    SourceError,
    SourceInfo,
    SourceKind,
)


def _entry_from_stat_result(entry: os.DirEntry) -> FileEntry:
    stat_result = entry.stat(follow_symlinks=False)
    modified = None
    if stat_result.st_mtime is not None:
        modified = datetime.fromtimestamp(stat_result.st_mtime, tz=timezone.utc)
    return FileEntry(
        name=entry.name,
        path=Path(entry.path),
        is_dir=entry.is_dir(follow_symlinks=False),
        is_symlink=entry.is_symlink(),
        size_bytes=stat_result.st_size,
        modified_at=modified,
    )


class LocalSource(BaseSource):
    """Kilde for en lokal mappe."""

    def __init__(self, root: Path | str, display_name: str | None = None) -> None:
        self.root = Path(root)
        self.display_name = display_name or self.root.name or str(self.root)
        self._connected = False

    def connect(self) -> None:
        if not self.root.is_dir():
            raise SourceError("source_not_found", f"Mappen finnes ikke: {self.root}")
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def test_connection(self) -> tuple[bool, str]:
        if not self.root.is_dir():
            return False, f"Mappen finnes ikke: {self.root}"
        if not os.access(self.root, os.R_OK | os.X_OK):
            return False, f"Manglende lesetilgang: {self.root}"
        return True, f"OK: {self.root}"

    def list_entries(
        self,
        path: Path,
        should_continue: Callable[[], bool] | None = None,
    ) -> list[FileEntry]:
        entries: list[FileEntry] = []
        try:
            with os.scandir(path) as scanner:
                for entry in scanner:
                    if should_continue is not None and not should_continue():
                        break
                    try:
                        entries.append(_entry_from_stat_result(entry))
                    except OSError as exc:
                        # Én utilgjengelig oppføring skal ikke ødelegge
                        # gjennomgangen av resten av mappen.
                        continue
        except OSError as exc:
            raise SourceError("list_failed", f"Kunne ikke lese {path}: {exc}") from exc
        return entries

    def stat(self, path: Path) -> FileEntry:
        try:
            with os.scandir(path.parent) as scanner:
                for entry in scanner:
                    if entry.name == path.name:
                        return _entry_from_stat_result(entry)
        except OSError as exc:
            raise SourceError("stat_failed", f"Kunne ikke lese {path}: {exc}") from exc
        raise SourceError("not_found", f"Finner ikke {path}")

    def delete_file(self, path: Path) -> None:
        relative_path = Path(str(path).replace("\\", "/"))
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError("Slettestien må være relativ til kilden.")
        (self.root / relative_path).unlink()

    def get_source_info(self) -> SourceInfo:
        return SourceInfo(
            kind=SourceKind.LOCAL,
            display_name=self.display_name,
            location=str(self.root),
        )

    def open_read(self, path: Path):
        """Åpne fil for lesing i binærmodus (fase 3, hashing)."""
        try:
            return open(path, "rb")
        except OSError as exc:
            raise SourceError("open_failed", f"Kunne ikke åpne {path}: {exc}") from exc