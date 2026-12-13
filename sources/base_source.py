"""Felles filkildegrensesnitt (jfr. PROJECT_SPEC.md kap. 20.1).

Alle kildetyper (lokal, montert nettverksdisk, SMB) implementerer dette
grensesnittet, slik at duplikatmotoren ikke trenger å vite hvor filene ligger.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable


class SourceError(Exception):
    """Basefeil for kildeoperasjoner, med maskinlesbar feilkode."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SourceKind(str, Enum):
    LOCAL = "local"
    MOUNTED = "mounted"
    SMB = "smb"


@dataclass(frozen=True)
class FileEntry:
    """Metadata for én fil eller mappe i en kilde."""

    name: str
    path: Path
    is_dir: bool
    is_symlink: bool
    size_bytes: int | None
    modified_at: datetime | None


@dataclass(frozen=True)
class SourceInfo:
    """Beskrivelse av en kilde."""

    kind: SourceKind
    display_name: str
    location: str


class BaseSource(ABC):
    """Grensesnitt som alle filkilder skal implementere."""

    @abstractmethod
    def connect(self) -> None:
        """Åpne kilden. Skal ikke kaste ved utilgangbarhet før test_connection."""

    @abstractmethod
    def disconnect(self) -> None:
        """Lukk kilden og frigjør ressurser."""

    @abstractmethod
    def test_connection(self) -> tuple[bool, str]:
        """Test tilkobling og lesetilgang. Returnerer (OK, melding)."""

    @abstractmethod
    def list_entries(
        self,
        path: Path,
        should_continue: Callable[[], bool] | None = None,
    ) -> list[FileEntry]:
        """List oppføringer i en mappe. Kaster SourceError ved feil."""

    @abstractmethod
    def stat(self, path: Path) -> FileEntry:
        """Hent metadata for én sti. Kaster SourceError ved feil."""

    @abstractmethod
    def delete_file(self, path: Path) -> None:
        """Slett én fil relativt til kildens rot."""

    @abstractmethod
    def get_source_info(self) -> SourceInfo:
        """Returner kildebeskrivelse."""

    def open_read(self, path: Path):  # pragma: no cover - fase 3
        """Åpne fil for lesing i binærmodus. Implementeres i fase 3 (hashing)."""
        raise NotImplementedError("open_read implementeres i fase 3")

    def get_scan_root(self) -> Path:
        """Rotsti brukt av skanneren for denne kilden."""
        return Path(self.get_source_info().location)