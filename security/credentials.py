"""Legitimasjon for SMB-kilder (Fase 4, jfr. PROJECT_SPEC.md kap. 6).

Passord lagres kun i operativsystemets nøkkellager via `keyring`.
Aldri klartekstlagring – hvis nøkkellager ikke er tilgjengelig, spørres
brukeren på nytt ved tilkobling.
"""

from __future__ import annotations

import keyring

from app.logging_setup import get_logger

logger = get_logger("credentials")

_SERVICE_NAME = "duplicate-file-finder"


class CredentialStore:
    """Lagrer og henter passord for SMB-kilder via keyring."""

    def __init__(self, service_name: str = _SERVICE_NAME) -> None:
        self._service = service_name

    def set_password(self, account: str, password: str) -> None:
        keyring.set_password(self._service, account, password)
        logger.info("Lagret pålogging for %s i nøkkellager", account)

    def get_password(self, account: str) -> str | None:
        try:
            return keyring.get_password(self._service, account)
        except keyring.errors.KeyringError as exc:
            # Ingen klartekst-fallback: kaller skal spørre brukeren på nytt.
            logger.warning("Nøkkellager utilgjengelig for %s: %s", account, exc)
            return None

    def delete_password(self, account: str) -> None:
        try:
            keyring.delete_password(self._service, account)
        except keyring.errors.PasswordDeleteError:
            pass


def smb_account(host: str, share: str, username: str | None = None) -> str:
    """Bygg nøkkel for en SMB-kilde, f.eks. 'nas.local/deling:admin'."""
    if username:
        return f"{host}/{share}:{username}"
    return f"{host}/{share}"