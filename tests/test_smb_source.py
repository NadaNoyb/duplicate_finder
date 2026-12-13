"""Tester for SMB-kilde og pålogging (fase 4, kap. 5 og 6)."""

import pytest

from security.credentials import CredentialStore, smb_account
from sources.base_source import SourceError
from sources.smb_source import SmbSource


# -- pålogging (kap. 6) -------------------------------------------------------


def test_smb_account_format():
    assert smb_account("nas.local", "roms", "admin") == "nas.local/roms:admin"
    assert smb_account("nas.local", "roms") == "nas.local/roms"


def test_credential_store_roundtrip(monkeypatch):
    import keyring

    store_dict: dict[str, str] = {}
    monkeypatch.setattr(
        keyring, "set_password",
        lambda service, account, pw: store_dict.__setitem__(account, pw),
    )
    monkeypatch.setattr(
        keyring, "get_password", lambda service, account: store_dict.get(account)
    )

    class _FakeDeleteError(Exception):
        pass

    def _delete(service, account):
        store_dict.pop(account, None)

    monkeypatch.setattr(keyring, "delete_password", _delete)

    store = CredentialStore()
    store.set_password("nas.local/roms:admin", "hemmelig")
    assert store.get_password("nas.local/roms:admin") == "hemmelig"
    store.delete_password("nas.local/roms:admin")
    assert store.get_password("nas.local/roms:admin") is None


def test_credential_store_no_plaintext_fallback(monkeypatch):
    import keyring.errors

    def _boom(service, account):
        raise keyring.errors.KeyringError("utilgjengelig")

    monkeypatch.setattr("keyring.get_password", _boom)
    store = CredentialStore()
    # Skal returnere None i stedet for å krasje eller lagre klartekst.
    assert store.get_password("noen") is None


# -- SMB-brukerkode -----------------------------------------------------------


def test_parse_smb_location():
    from core.scan_jobs import parse_smb_location

    assert parse_smb_location("smb://nas.local/roms/c64") == (
        "nas.local", "roms", "c64",
    )
    assert parse_smb_location("smb://nas.local/roms") == ("nas.local", "roms", "")
    assert parse_smb_location("smb://10.0.0.5/deling/a/b/c") == (
        "10.0.0.5", "deling", "a/b/c",
    )


def test_parse_smb_browser_location_requires_share_and_stays_within_share():
    from gui.network_browser import parse_smb_browser_location

    assert parse_smb_browser_location("smb://nas.local/Media/photos/") == (
        "nas.local", "Media", "photos",
    )
    with pytest.raises(ValueError):
        parse_smb_browser_location("smb://nas.local")
    with pytest.raises(ValueError):
        parse_smb_browser_location("smb://nas.local/Media/../private")


def test_smb_source_info():
    source = SmbSource("nas.local", "roms", subfolder="c64")
    info = source.get_source_info()
    assert info.location == "smb://nas.local/roms/c64"
    assert info.kind.value == "smb"


def test_smb_path_mapping():
    from pathlib import Path

    source = SmbSource("nas.local", "roms", subfolder="c64")
    assert source._smb_path(Path("c64/rom/fil.zip")) == "c64\\rom\\fil.zip"
    assert source._smb_path(Path("c64")) == "c64"


def test_smb_scan_root_uses_subfolder_not_location_uri():
    from pathlib import Path

    source = SmbSource("nas.local", "roms", subfolder="c64/rom")
    assert source.get_scan_root() == Path("c64/rom")


def test_delete_file_uses_smb_path_and_delete_on_close(monkeypatch):
    from pathlib import Path

    import sources.smb_source as smb_module
    from smbprotocol.open import CreateOptions, FilePipePrinterAccessMask

    calls = {}

    class FakeOpen:
        connected = True

        def __init__(self, tree, path):
            calls["path"] = path

        def create(self, *args):
            calls["create_args"] = args

        def close(self):
            calls["closed"] = True

    monkeypatch.setattr(smb_module, "Open", FakeOpen)
    source = SmbSource("nas.local", "games", subfolder="roms/amiga500")
    source._connected = True
    source._tree = object()

    source.delete_file(Path("SimonTheSorcerer.hdf"))

    args = calls["create_args"]
    assert calls["path"] == r"roms\amiga500\SimonTheSorcerer.hdf"
    assert args[1] == FilePipePrinterAccessMask.DELETE
    assert args[5] & CreateOptions.FILE_DELETE_ON_CLOSE
    assert calls["closed"]


def test_smb_delete_rejects_path_outside_source_root():
    from pathlib import Path

    source = SmbSource("nas.local", "games")
    source._connected = True
    source._tree = object()

    with pytest.raises(ValueError):
        source.delete_file(Path("../private.hdf"))


def test_list_without_connect_raises():
    source = SmbSource("nas.local", "roms")
    with pytest.raises(SourceError) as exc_info:
        source.list_entries(__import__("pathlib").Path("x"))
    assert exc_info.value.code == "not_connected"


def test_connect_failure_maps_to_source_error(monkeypatch):
    # Simuler utilgjengelig NAS: Connection.connect kaster OSError.
    import smbprotocol.connection

    def _fail(self, *args, **kwargs):
        raise OSError("Network is unreachable")

    monkeypatch.setattr(smbprotocol.connection.Connection, "connect", _fail)
    source = SmbSource("10.0.0.99", "roms")
    with pytest.raises(SourceError) as exc_info:
        source.connect()
    assert exc_info.value.code == "connect_failed"


def test_connect_timeout_maps_to_timeout_code(monkeypatch):
    import smbprotocol.connection

    def _fail(self, *args, **kwargs):
        raise OSError("Connection timed out")

    monkeypatch.setattr(smbprotocol.connection.Connection, "connect", _fail)
    source = SmbSource("10.0.0.99", "roms")
    with pytest.raises(SourceError) as exc_info:
        source.connect()
    assert exc_info.value.code == "timeout"


def test_auth_failure_maps_to_auth_code(monkeypatch):
    import smbprotocol.connection
    from smbprotocol.exceptions import SMBAuthenticationError
    from smbprotocol.session import Session
    from smbprotocol.tree import TreeConnect

    # Forbindelsen opprettes, men autentiseringen feiler.
    monkeypatch.setattr(
        smbprotocol.connection.Connection, "connect", lambda self, *a, **k: None
    )
    monkeypatch.setattr(
        smbprotocol.connection.Connection, "disconnect", lambda self, *a, **k: None
    )

    def _auth_fail(self):
        raise SMBAuthenticationError("LOGON_FAILURE")

    monkeypatch.setattr(Session, "connect", _auth_fail)
    source = SmbSource("nas.local", "roms", username="admin", password="feil")
    with pytest.raises(SourceError) as exc_info:
        source.connect()
    assert exc_info.value.code == "auth_failed"


def test_test_connection_returns_tuple(monkeypatch):
    import smbprotocol.connection

    def _fail(self, *args, **kwargs):
        raise OSError("Network is unreachable")

    monkeypatch.setattr(smbprotocol.connection.Connection, "connect", _fail)
    source = SmbSource("10.0.0.99", "roms")
    ok, message = source.test_connection()
    assert ok is False
    assert "smb://10.0.0.99/roms" in message