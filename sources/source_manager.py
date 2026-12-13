"""Administrasjon av registrerte kilder.

Fase 1: lokale mapper. Fase 4: SMB2/SMB3-shares med pålogging fra
nøkkellager (aldri klartekst).
"""

from __future__ import annotations

from pathlib import Path

from security.credentials import CredentialStore, smb_account
from sources.base_source import BaseSource, SourceKind
from sources.local_source import LocalSource
from sources.smb_source import SmbSource


class SourceManager:
    """Oppretter kildeobjekter og holder styr på registrerte kilder."""

    def __init__(self, credentials: CredentialStore | None = None) -> None:
        self._sources: dict[int, BaseSource] = {}
        self._next_id = 1
        self._credentials = credentials or CredentialStore()

    def add_local_folder(self, path: Path | str, display_name: str | None = None) -> int:
        source = LocalSource(path, display_name)
        source.connect()
        source_id = self._next_id
        self._next_id += 1
        self._sources[source_id] = source
        return source_id

    def add_smb_share(
        self,
        host: str,
        share: str,
        username: str | None = None,
        password: str | None = None,
        subfolder: str = "",
        display_name: str | None = None,
    ) -> int:
        """Registrer en SMB2/SMB3-deling.

        Passord hentes fra nøkkellager hvis ikke gitt direkte; lagres der
        når det oppgis. Aldri klartekstlagring (kap. 6).
        """
        account = smb_account(host, share, username)
        resolved = password or self._credentials.get_password(account)
        if password is not None:
            self._credentials.set_password(account, password)
        source = SmbSource(
            host=host,
            share=share,
            username=username,
            password=resolved,
            subfolder=subfolder,
            display_name=display_name,
        )
        source.connect()
        source_id = self._next_id
        self._next_id += 1
        self._sources[source_id] = source
        return source_id

    def get(self, source_id: int) -> BaseSource:
        try:
            return self._sources[source_id]
        except KeyError:
            raise KeyError(f"Ukjent kilde-ID: {source_id}") from None

    def remove(self, source_id: int) -> None:
        source = self._sources.pop(source_id, None)
        if source is not None:
            source.disconnect()

    def all(self) -> dict[int, BaseSource]:
        return dict(self._sources)

    @staticmethod
    def kind_for(source: BaseSource) -> SourceKind:
        return source.get_source_info().kind