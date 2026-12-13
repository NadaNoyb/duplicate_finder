"""SMB2/SMB3-kilde via smbprotocol (Fase 4, jfr. PROJECT_SPEC.md kap. 5).

Støtter SMB2.0.2 through SMB3.1.1 med automatisk protokollforhandling.
SMB1 støttes IKKE her – det krever en separat kompatibilitetsløsning
via operativsystemets CIFS-klient (kap. 5.2) og er bevisst utelatt.

Alle nettverksfeil mapes til SourceError med maskinlesbare koder
(jfr. kap. 5.4), slik at én utilgjengelig kilde ikke krasjer programmet.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from smbprotocol import Dialects
from smbprotocol._text import to_text
from smbprotocol.connection import Connection
from smbprotocol.exceptions import SMBAuthenticationError, SMBException
from smbprotocol.file_info import FileInformationClass
from smbprotocol.open import (
    CreateDisposition,
    CreateOptions,
    DirectoryAccessMask,
    FileAttributes,
    FilePipePrinterAccessMask,
    ImpersonationLevel,
    Open,
    QueryDirectoryFlags,
    ShareAccess,
)
from smbprotocol.session import Session
from smbprotocol.tree import TreeConnect

from app.logging_setup import get_logger
from sources.base_source import BaseSource, FileEntry, SourceError, SourceInfo, SourceKind

logger = get_logger("smb_source")

_CHUNK_SIZE = 1024 * 1024  # 1 MiB per leseforespørsel – vennlig mot NAS

_DIALECT_NAMES = {
    Dialects.SMB_2_0_2: "SMB2.0.2",
    Dialects.SMB_2_1_0: "SMB2.1",
    Dialects.SMB_3_0_0: "SMB3.0",
    Dialects.SMB_3_0_2: "SMB3.0.2",
    Dialects.SMB_3_1_1: "SMB3.1.1",
}


def _format_dialect(dialect: int | None) -> str | None:
    """Lesbar protokollnavn for en forhandlet dialect, f.eks. 'SMB3.1.1'."""
    if dialect is None:
        return None
    return _DIALECT_NAMES.get(dialect, f"SMB{dialect:#06x}")


class _SmbFileHandle(io.RawIOBase):
    """Binært lesespor over en åpen SMB-fil, med streaming-read."""

    def __init__(self, smb_open: Open) -> None:
        self._open = smb_open
        self._offset = 0
        self._eof = False

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if self._eof:
            return b""
        if size is None or size < 0:
            size = _CHUNK_SIZE
        try:
            data = self._open.read(self._offset, size)
        except SMBException as exc:
            raise OSError(f"SMB-lesing feilet: {exc}") from exc
        self._offset += len(data)
        if len(data) < size:
            self._eof = True
        return data

    def close(self) -> None:
        try:
            if self._open.connected:
                self._open.close()
        except SMBException:
            pass
        finally:
            self._open = None
        super().close()


class SmbSource(BaseSource):
    """Kilde for en SMB-deling (SMB2/SMB3)."""

    def __init__(
        self,
        host: str,
        share: str,
        username: str | None = None,
        password: str | None = None,
        subfolder: str = "",
        display_name: str | None = None,
        connect_timeout: int = 30,
    ) -> None:
        self.host = host
        self.share = share
        self.username = username
        self.password = password
        self.subfolder = subfolder.strip("/")
        self.display_name = display_name or f"{host}/{share}"
        self.connect_timeout = connect_timeout

        self._connection: Connection | None = None
        self._session: Session | None = None
        self._tree: TreeConnect | None = None
        self._connected = False
        self._protocol_used: str | None = None

    # -- livssyklus ----------------------------------------------------------

    def connect(self) -> None:
        if self._connected:
            return
        try:
            # smbprotocol krever et uuid.UUID-objekt, ikke en streng.
            self._connection = Connection(
                uuid.uuid4(), self.host, port=445
            )
            self._connection.connect(timeout=self.connect_timeout)
            self._protocol_used = _format_dialect(self._connection.dialect)

            self._session = Session(
                self._connection,
                username=self.username,
                password=self.password,
                require_encryption=False,
            )
            self._session.connect()

            self._tree = TreeConnect(self._session, f"\\\\{self.host}\\{self.share}")
            self._tree.connect()
            self._connected = True
            logger.info(
                "Tilkoblet %s/%s med %s",
                self.host, self.share, self._protocol_used,
            )
        except SMBAuthenticationError as exc:
            self._cleanup()
            raise SourceError(
                "auth_failed", f"Feil brukernavn eller passord: {exc}"
            ) from exc
        except (OSError, ValueError, SMBException) as exc:
            # smbprotocol wrapper socket-feil i ValueError.
            self._cleanup()
            message = str(exc).lower()
            if "timeout" in message or "timed out" in message:
                code = "timeout"
            elif "status_object_name_bad" in message or "not found" in message:
                code = "share_not_found"
            else:
                code = "connect_failed"
            raise SourceError(
                code, f"Kunne ikke koble til smb://{self.host}/{self.share}: {exc}"
            ) from exc

    def disconnect(self) -> None:
        self._cleanup()
        self._connected = False

    def _cleanup(self) -> None:
        for closer in (self._tree, self._session, self._connection):
            if closer is None:
                continue
            try:
                closer.disconnect()
            except (SMBException, OSError, AttributeError):
                # AttributeError kan oppstå når transporten aldri ble åpnet.
                pass
        self._tree = None
        self._session = None
        self._connection = None

    def test_connection(self) -> tuple[bool, str]:
        try:
            self.connect()
            # Test lesetilgang ved å liste rotmappen.
            self.list_entries(self._root())
            return True, f"OK: smb://{self.host}/{self.share} ({self._protocol_used})"
        except SourceError as exc:
            return False, exc.message
        finally:
            self.disconnect()

    # -- filtilgang ----------------------------------------------------------

    def _root(self) -> Path:
        return Path(self.subfolder) if self.subfolder else Path("")

    def get_scan_root(self) -> Path:
        return self._root()

    def _smb_path(self, path: Path) -> str:
        """Lokal-stil sti til SMB-sti (bakovervrådde, uten ledende skråstrek)."""
        parts = [p for p in path.parts if p not in ("", ".")]
        return "\\".join(parts)

    def _open_dir(self, path: Path) -> Open:
        assert self._tree is not None
        smb_path = self._smb_path(path)
        directory = Open(self._tree, smb_path)
        directory.create(
            ImpersonationLevel.Impersonation,
            DirectoryAccessMask.FILE_LIST_DIRECTORY
            | DirectoryAccessMask.FILE_READ_ATTRIBUTES
            | DirectoryAccessMask.FILE_TRAVERSE,
            FileAttributes.FILE_ATTRIBUTE_NORMAL,
            ShareAccess.FILE_SHARE_READ | ShareAccess.FILE_SHARE_WRITE
            | ShareAccess.FILE_SHARE_DELETE,
            CreateDisposition.FILE_OPEN,
            CreateOptions.FILE_DIRECTORY_FILE,
        )
        return directory

    def list_entries(
        self,
        path: Path,
        should_continue: Callable[[], bool] | None = None,
    ) -> list[FileEntry]:
        if not self._connected:
            raise SourceError("not_connected", "Kilden er ikke tilkoblet")
        directory = self._open_dir(path)
        entries: list[FileEntry] = []
        try:
            pattern = "*"
            first = True
            while True:
                if should_continue is not None and not should_continue():
                    break
                try:
                    results = directory.query_directory(
                        pattern,
                        FileInformationClass.FILE_ID_BOTH_DIRECTORY_INFORMATION,
                        flags=QueryDirectoryFlags.SMB2_RESTART_SCANS
                        if first
                        else None,
                    )
                except SMBException as exc:
                    # Tom mappe / slutten av listen gir NO_MORE_FILES.
                    if "no_more_files" in str(exc).lower() or not first:
                        break
                    raise SourceError(
                        "list_failed", f"Kunne ikke lese {path}: {exc}"
                    ) from exc
                first = False

                cancelled = False
                for info in results:
                    if should_continue is not None and not should_continue():
                        cancelled = True
                        break
                    name = to_text(info["file_name"].get_value(), encoding="utf-16-le")
                    if name in (".", ".."):
                        continue
                    attributes = info["file_attributes"].get_value()
                    is_dir = bool(
                        attributes & FileAttributes.FILE_ATTRIBUTE_DIRECTORY
                    )
                    is_link = bool(
                        attributes & FileAttributes.FILE_ATTRIBUTE_REPARSE_POINT
                    )
                    modified = None
                    if info["last_write_time"].get_value():
                        modified = info["last_write_time"].get_value().replace(
                            tzinfo=timezone.utc
                        )
                    entries.append(
                        FileEntry(
                            name=name,
                            path=Path(self._smb_path(path), name)
                            if self._smb_path(path)
                            else Path(name),
                            is_dir=is_dir,
                            is_symlink=is_link,
                            size_bytes=(
                                None if is_dir
                                else info["end_of_file"].get_value()
                            ),
                            modified_at=modified,
                        )
                    )
                if cancelled:
                    break
                if len(results) == 0:
                    break
        except SourceError:
            raise
        except SMBException as exc:
            raise SourceError(
                "list_failed", f"Kunne ikke lese {path}: {exc}"
            ) from exc
        finally:
            try:
                if directory.connected:
                    directory.close()
            except (SMBException, OSError):
                pass
        return entries

    def stat(self, path: Path) -> FileEntry:
        if not self._connected:
            raise SourceError("not_connected", "Kilden er ikke tilkoblet")
        smb_path = self._smb_path(path)
        handle = Open(self._tree, smb_path)
        try:
            handle.create(
                ImpersonationLevel.Impersonation,
                FilePipePrinterAccessMask.FILE_READ_ATTRIBUTES,
                FileAttributes.FILE_ATTRIBUTE_NORMAL,
                ShareAccess.FILE_SHARE_READ | ShareAccess.FILE_SHARE_WRITE
                | ShareAccess.FILE_SHARE_DELETE,
                CreateDisposition.FILE_OPEN,
                CreateOptions.FILE_NON_DIRECTORY_FILE,
            )
        except SMBException as exc:
            message = str(exc).lower()
            code = (
                "not_found"
                if "name_not_found" in message or "path_not_found" in message
                else "stat_failed"
            )
            raise SourceError(code, f"Kunne ikke lese metadata for {path}: {exc}") from exc

        try:
            modified = None
            if handle.last_write_time:
                modified = handle.last_write_time.replace(tzinfo=timezone.utc)
            attributes = handle.file_attributes or 0
            is_dir = bool(attributes & FileAttributes.FILE_ATTRIBUTE_DIRECTORY)
            return FileEntry(
                name=Path(smb_path).name,
                path=Path(smb_path),
                is_dir=is_dir,
                is_symlink=bool(
                    attributes & FileAttributes.FILE_ATTRIBUTE_REPARSE_POINT
                ),
                size_bytes=None if is_dir else handle.end_of_file,
                modified_at=modified,
            )
        finally:
            try:
                if handle.connected:
                    handle.close()
            except (SMBException, OSError):
                pass

    def open_read(self, path: Path):
        """Åpne fil for streaming-lesing (brukes av hashing i fase 3)."""
        if not self._connected:
            raise SourceError("not_connected", "Kilden er ikke tilkoblet")
        smb_path = self._smb_path(path)
        handle = Open(self._tree, smb_path)
        try:
            handle.create(
                ImpersonationLevel.Impersonation,
                FilePipePrinterAccessMask.FILE_READ_DATA
                | FilePipePrinterAccessMask.FILE_READ_ATTRIBUTES
                | FilePipePrinterAccessMask.SYNCHRONIZE,
                FileAttributes.FILE_ATTRIBUTE_NORMAL,
                ShareAccess.FILE_SHARE_READ | ShareAccess.FILE_SHARE_WRITE
                | ShareAccess.FILE_SHARE_DELETE,
                CreateDisposition.FILE_OPEN,
                CreateOptions.FILE_NON_DIRECTORY_FILE
                | CreateOptions.FILE_SEQUENTIAL_ONLY,
            )
        except SMBException as exc:
            raise SourceError(
                "open_failed", f"Kunne ikke åpne {path}: {exc}"
            ) from exc
        return _SmbFileHandle(handle)

    def delete_file(self, path: Path) -> None:
        """Slett fil relativt til SMB-kildens rot etter eksplisitt valg."""
        if not self._connected or self._tree is None:
            raise SourceError("not_connected", "Kilden er ikke tilkoblet")
        relative_path = Path(str(path).replace("\\", "/"))
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError("Slettestien må være relativ til SMB-kilden.")

        smb_path = self._smb_path(self.get_scan_root() / relative_path)
        handle = Open(self._tree, smb_path)
        try:
            handle.create(
                ImpersonationLevel.Impersonation,
                FilePipePrinterAccessMask.DELETE,
                FileAttributes.FILE_ATTRIBUTE_NORMAL,
                ShareAccess.FILE_SHARE_READ
                | ShareAccess.FILE_SHARE_WRITE
                | ShareAccess.FILE_SHARE_DELETE,
                CreateDisposition.FILE_OPEN,
                CreateOptions.FILE_NON_DIRECTORY_FILE
                | CreateOptions.FILE_DELETE_ON_CLOSE,
            )
            handle.close()
        except (OSError, SMBException) as exc:
            try:
                if handle.connected:
                    handle.close()
            except (OSError, SMBException):
                pass
            raise SourceError(
                "delete_failed", f"Kunne ikke slette SMB-filen {path}: {exc}"
            ) from exc

    def get_source_info(self) -> SourceInfo:
        location = f"smb://{self.host}/{self.share}"
        if self.subfolder:
            location += f"/{self.subfolder}"
        return SourceInfo(
            kind=SourceKind.SMB,
            display_name=self.display_name,
            location=location,
        )

    @property
    def protocol_used(self) -> str | None:
        """Den protokollen som faktisk ble forhandlet, hvis kjent (kap. 5.3)."""
        return self._protocol_used