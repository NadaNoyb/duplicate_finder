"""Tester for lokal filkilde."""

import os
from pathlib import Path

import pytest

from sources.base_source import SourceError, SourceKind
from sources.local_source import LocalSource


@pytest.fixture()
def tree(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("innhold A", encoding="utf-8")
    (tmp_path / "sub" / "b.txt").write_text("innhold BB", encoding="utf-8")
    (tmp_path / ".hidden").write_text("skjult", encoding="utf-8")
    os.symlink(tmp_path / "a.txt", tmp_path / "lenke")
    return tmp_path


def test_connect_and_info(tree):
    source = LocalSource(tree, display_name="Test")
    source.connect()
    info = source.get_source_info()
    assert info.kind == SourceKind.LOCAL
    assert info.display_name == "Test"
    assert info.location == str(tree)
    ok, message = source.test_connection()
    assert ok
    source.disconnect()


def test_connect_missing_folder(tmp_path):
    source = LocalSource(tmp_path / "finnes-ikke")
    with pytest.raises(SourceError) as excinfo:
        source.connect()
    assert excinfo.value.code == "source_not_found"


def test_list_entries(tree):
    source = LocalSource(tree)
    source.connect()
    entries = {e.name: e for e in source.list_entries(tree)}
    assert set(entries) == {"a.txt", "sub", ".hidden", "lenke"}
    assert entries["a.txt"].size_bytes == len("innhold A")
    assert entries["sub"].is_dir
    assert entries["lenke"].is_symlink
    assert entries["a.txt"].modified_at is not None


def test_list_entries_stops_when_scan_is_cancelled(tree):
    source = LocalSource(tree)
    source.connect()
    checks = 0

    def should_continue():
        nonlocal checks
        checks += 1
        return checks < 2

    entries = source.list_entries(tree, should_continue=should_continue)

    assert len(entries) == 1
    assert checks == 2


def test_stat(tree):
    source = LocalSource(tree)
    source.connect()
    entry = source.stat(tree / "a.txt")
    assert entry.name == "a.txt"
    assert not entry.is_dir
    with pytest.raises(SourceError) as excinfo:
        source.stat(tree / "mangler.txt")
    assert excinfo.value.code == "not_found"


def test_list_entries_missing_dir(tree):
    source = LocalSource(tree)
    source.connect()
    with pytest.raises(SourceError) as excinfo:
        source.list_entries(tree / "mangler")
    assert excinfo.value.code == "list_failed"


def test_delete_file_relative_to_source_root(tree):
    source = LocalSource(tree)

    source.delete_file(Path("sub/b.txt"))

    assert not (tree / "sub" / "b.txt").exists()


def test_delete_file_rejects_path_outside_source_root(tree):
    source = LocalSource(tree)

    with pytest.raises(ValueError):
        source.delete_file(Path("../outside.txt"))