"""Skannekjerner for metadata-skanning (Fase 1).

Skanning er skrivebeskyttet: ingen filer åpnes for skriving, og symlinker
følges aldri (kap. 23). Støtte for pause/fortsett/stopp og fremdrift er
bygd inn fra starten.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from app.logging_setup import get_logger
from sources.base_source import BaseSource, FileEntry, SourceError

logger = get_logger("scanner")


class ScanStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass
class ScanProgress:
    """Fremdrift for én skannejobb."""

    files_seen: int = 0
    dirs_seen: int = 0
    bytes_seen: int = 0
    errors: int = 0
    status: ScanStatus = ScanStatus.PENDING
    current_path: str = ""


@dataclass
class ScannedFile:
    """Resultat for én registrert fil."""

    entry: FileEntry
    relative_path: str


@dataclass
class ScanError:
    code: str
    path: str
    message: str


@dataclass
class ScanResult:
    files: list[ScannedFile] = field(default_factory=list)
    errors: list[ScanError] = field(default_factory=list)
    progress: ScanProgress = field(default_factory=ScanProgress)


class _Control:
    """Delt kontrolloppsett for pause/fortsett/stopp."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._event.set()  # kjører til å begynne med
        self._cancel = False
        self._lock = threading.Lock()

    def wait_if_paused(self) -> bool:
        """Blokerer ved pause. Returnerer False hvis avbrutt."""
        self._event.wait()
        return not self._cancel

    def pause(self) -> None:
        self._event.clear()

    def resume(self) -> None:
        self._event.set()

    def cancel(self) -> None:
        with self._lock:
            self._cancel = True
        self._event.set()


class MetadataScanner:
    """Går gjennom én kilde og samler metadata for alle filer."""

    def __init__(
        self,
        source: BaseSource,
        include_hidden: bool = False,
        exclude_dirs: set[str] | None = None,
        include_subfolders: bool = True,
        resume_stack: list[tuple[str, str]] | None = None,
        resume_seen_dirs: set[str] | None = None,
        resume_seen_files: set[str] | None = None,
        resume_seen_bytes: int = 0,
        resume_errors: int = 0,
        resume_files_seen: int | None = None,
        resume_dirs_seen: int | None = None,
        include_dirs: set[str] | None = None,
        exclude_extensions: set[str] | None = None,
    ) -> None:
        self.source = source
        self.include_hidden = include_hidden
        self.exclude_dirs = {
            name.strip().casefold() for name in (exclude_dirs or set())
        }
        self.include_dirs = None
        if include_dirs is not None:
            self.include_dirs = {
                normalized
                for name in include_dirs
                if (normalized := name.replace("\\", "/").strip("/"))
            }
        self.exclude_extensions = {
            f".{normalized}"
            for extension in (exclude_extensions or set())
            if (normalized := extension.strip().casefold().lstrip("."))
        }
        self.include_subfolders = include_subfolders
        self._control = _Control()
        # Gjenopptak (fase 6-etterslep, kap. 19): gjenoppta fra lagret
        # stack-posisjon og hopp over mapper som allerede er ferdigskannet.
        self._resume_stack = resume_stack or []
        self._resume_seen_dirs = resume_seen_dirs or set()
        self._resume_seen_files = resume_seen_files or set()
        self._resume_files_seen = (
            len(self._resume_seen_files)
            if resume_files_seen is None
            else resume_files_seen
        )
        self._resume_dirs_seen = (
            len(self._resume_seen_dirs)
            if resume_dirs_seen is None
            else resume_dirs_seen
        )
        self._resume_seen_bytes = resume_seen_bytes
        self._resume_errors = resume_errors
        # Stable state checkpoints restart any partially scanned directory.
        self._checkpoint_lock = threading.Lock()
        self._checkpoint_stack: list[tuple[Path, str]] = []
        self._checkpoint_files_seen = self._resume_files_seen
        self._checkpoint_dirs_seen = self._resume_dirs_seen
        self._checkpoint_bytes_seen = self._resume_seen_bytes
        self._checkpoint_errors = self._resume_errors

    # -- kontroller ---------------------------------------------------------

    def pending_stack(self) -> list[tuple[Path, str]]:
        """Stabil gjenstående stack som kan brukes til gjenopptak."""
        return self.checkpoint_state()[0]

    def checkpoint_state(
        self,
    ) -> tuple[list[tuple[Path, str]], int, int, int, int]:
        """Return one consistent, bounded checkpoint snapshot."""
        with self._checkpoint_lock:
            return (
                list(self._checkpoint_stack),
                self._checkpoint_files_seen,
                self._checkpoint_dirs_seen,
                self._checkpoint_bytes_seen,
                self._checkpoint_errors,
            )

    def _set_checkpoint_stack(self, stack: list[tuple[Path, str]]) -> None:
        with self._checkpoint_lock:
            self._checkpoint_stack = list(stack)

    def _complete_checkpoint(
        self, stack: list[tuple[Path, str]], progress: ScanProgress
    ) -> None:
        with self._checkpoint_lock:
            self._checkpoint_stack = list(stack)
            self._checkpoint_files_seen = progress.files_seen
            self._checkpoint_dirs_seen = progress.dirs_seen
            self._checkpoint_bytes_seen = progress.bytes_seen
            self._checkpoint_errors = progress.errors

    def seen_dirs(self) -> set[str]:
        """Directory paths loaded from a legacy checkpoint."""
        return set(self._resume_seen_dirs)

    def seen_files(self) -> set[str]:
        """File paths loaded from a legacy checkpoint."""
        return set(self._resume_seen_files)

    def seen_bytes(self) -> int:
        return self._resume_seen_bytes

    def seen_errors(self) -> int:
        return self._resume_errors

    def pause(self) -> None:
        self._control.pause()

    def resume(self) -> None:
        self._control.resume()

    def cancel(self) -> None:
        self._control.cancel()

    # -- skanning -----------------------------------------------------------

    def scan(self, result: ScanResult | None = None) -> ScanResult:
        result = result or ScanResult()
        progress = result.progress
        progress.status = ScanStatus.RUNNING
        # Ved gjenopptak: fortsett på de accumulatede tellerne fra
        # checkpointet, slik at totalstatistikken blir konsistent.
        progress.bytes_seen = self._resume_seen_bytes
        progress.errors = self._resume_errors
        progress.files_seen = self._resume_files_seen
        progress.dirs_seen = self._resume_dirs_seen

        root = str(self.source.get_scan_root())
        if self._resume_stack:
            stack = [(Path(path), rel) for path, rel in self._resume_stack]
        else:
            stack = [(Path(root), "")]
        self._complete_checkpoint(stack, progress)

        try:
            while stack:
                if not self._control.wait_if_paused():
                    progress.status = ScanStatus.CANCELLED
                    # Behold den gjenstående stacken som checkpoint, slik at
                    # jobben kan gjenopptas der den ble avbrutt (kap. 19).
                    self._set_checkpoint_stack(stack)
                    return result

                directory, rel_prefix = stack.pop()
                if str(directory) in self._resume_seen_dirs:
                    self._set_checkpoint_stack(stack)
                    continue
                directory_stack_size = len(stack)
                self._set_checkpoint_stack(stack + [(directory, rel_prefix)])
                progress.dirs_seen += 1
                progress.current_path = str(directory)

                try:
                    entries = self.source.list_entries(
                        directory,
                        should_continue=self._control.wait_if_paused,
                    )
                except SourceError as exc:
                    progress.errors += 1
                    result.errors.append(
                        ScanError(exc.code, str(directory), exc.message)
                    )
                    self._complete_checkpoint(stack, progress)
                    continue

                for entry in entries:
                    if not self._control.wait_if_paused():
                        progress.status = ScanStatus.CANCELLED
                        # Legg mappen tilbake: den er ikke ferdigskannet.
                        del stack[directory_stack_size:]
                        stack.append((directory, rel_prefix))
                        self._set_checkpoint_stack(stack)
                        return result

                    if not self.include_hidden and entry.name.startswith("."):
                        continue

                    if entry.is_symlink:
                        # Følg aldri symlinker (kap. 23).
                        continue

                    if entry.is_dir:
                        if not self.include_subfolders:
                            continue
                        if entry.name.casefold() in self.exclude_dirs:
                            continue
                        relative_dir = _join(rel_prefix, entry.name)
                        if not self._should_traverse(relative_dir):
                            continue
                        if str(entry.path) not in self._resume_seen_dirs:
                            stack.append(
                                (entry.path, relative_dir)
                            )
                        continue

                    if not self._is_included_directory(rel_prefix):
                        continue

                    if entry.path.suffix.casefold() in self.exclude_extensions:
                        continue

                    if str(entry.path) in self._resume_seen_files:
                        # Allerede registrert i en tidligere, avbrutt jobb.
                        continue

                    progress.files_seen += 1
                    if entry.size_bytes:
                        progress.bytes_seen += entry.size_bytes
                    result.files.append(
                        ScannedFile(
                            entry=entry,
                            relative_path=_join(rel_prefix, entry.name),
                        )
                    )

                self._complete_checkpoint(stack, progress)
        except Exception:
            progress.status = ScanStatus.RUNNING
            raise

        if progress.status != ScanStatus.CANCELLED:
            progress.status = ScanStatus.COMPLETED
        progress.current_path = ""
        logger.info(
            "Skanning fullført: %d filer, %d mapper, %d feil",
            progress.files_seen,
            progress.dirs_seen,
            progress.errors,
        )
        return result

    def _should_traverse(self, relative_dir: str) -> bool:
        if self.include_dirs is None:
            return True
        return any(
            selected == relative_dir
            or relative_dir.startswith(f"{selected}/")
            or selected.startswith(f"{relative_dir}/")
            for selected in self.include_dirs
        )

    def _is_included_directory(self, relative_dir: str) -> bool:
        if not relative_dir or self.include_dirs is None:
            return True
        return any(
            relative_dir == selected
            or relative_dir.startswith(f"{selected}/")
            for selected in self.include_dirs
        )


def _join(prefix: str, name: str) -> str:
    return f"{prefix}/{name}" if prefix else name