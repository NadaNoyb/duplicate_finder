"""Tester for metadata-skanneren."""

import os
import threading
import time
from pathlib import Path

import pytest

from core.scanner import MetadataScanner, ScanStatus
from sources.local_source import LocalSource


@pytest.fixture()
def tree(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "dyp").mkdir()
    (tmp_path / "a.txt").write_text("A", encoding="utf-8")
    (tmp_path / "sub" / "b.txt").write_text("BB", encoding="utf-8")
    (tmp_path / "sub" / "dyp" / "c.txt").write_text("CCC", encoding="utf-8")
    (tmp_path / ".hemmelig").write_text("H", encoding="utf-8")
    (tmp_path / "skip").mkdir()
    (tmp_path / "skip" / "x.txt").write_text("X", encoding="utf-8")
    os.symlink(tmp_path / "a.txt", tmp_path / "lenke.txt")
    return tmp_path


def _scan(tree, **kwargs):
    source = LocalSource(tree)
    source.connect()
    return MetadataScanner(source, **kwargs).scan()


def test_scan_finds_all_files(tree):
    result = _scan(tree)
    names = {f.entry.name for f in result.files}
    # Skjulte filer og symlinker ekskluderes som standard.
    assert names == {"a.txt", "b.txt", "c.txt", "x.txt"}
    assert result.progress.status == ScanStatus.COMPLETED
    assert result.progress.files_seen == 4
    assert result.progress.bytes_seen == len("A") + len("BB") + len("CCC") + len("X")


def test_scan_relative_paths(tree):
    result = _scan(tree)
    rels = {f.relative_path for f in result.files}
    assert "a.txt" in rels
    assert "sub/b.txt" in rels
    assert "sub/dyp/c.txt" in rels


def test_scan_include_hidden(tree):
    result = _scan(tree, include_hidden=True)
    names = {f.entry.name for f in result.files}
    assert ".hemmelig" in names
    # Symlinker følger aldri, heller ikke med skjulte filer.
    assert "lenke.txt" not in names


def test_scan_exclude_dirs(tree):
    result = _scan(tree, exclude_dirs={"skip"})
    names = {f.entry.name for f in result.files}
    assert "x.txt" not in names


def test_scan_only_selected_subfolder_and_its_contents(tree):
    result = _scan(tree, include_dirs={"sub"})

    assert {file.relative_path for file in result.files} == {
        "a.txt",
        "sub/b.txt",
        "sub/dyp/c.txt",
    }


def test_scan_selected_nested_folder_skips_files_in_ancestors(tree):
    result = _scan(tree, include_dirs={"sub/dyp"})

    assert {file.relative_path for file in result.files} == {
        "a.txt",
        "sub/dyp/c.txt",
    }


def test_scan_excludes_selected_extensions_case_insensitively(tree):
    (tree / "image.JPG").write_bytes(b"image")
    (tree / "audio.mp3").write_bytes(b"audio")
    (tree / "document.pdf").write_bytes(b"document")

    result = _scan(tree, exclude_extensions={"jpg", ".mp3"})

    names = {file.entry.name for file in result.files}
    assert "image.JPG" not in names
    assert "audio.mp3" not in names
    assert "document.pdf" in names


def test_scan_no_subfolders(tree):
    result = _scan(tree, include_subfolders=False)
    names = {f.entry.name for f in result.files}
    assert names == {"a.txt"}


def test_scan_cancel(tree):
    source = LocalSource(tree)
    source.connect()
    scanner = MetadataScanner(source)
    scanner.cancel()
    result = scanner.scan()
    assert result.progress.status == ScanStatus.CANCELLED


def test_scan_pause_resume(tree):
    source = LocalSource(tree)
    source.connect()
    scanner = MetadataScanner(source)
    scanner.pause()

    finished = threading.Event()

    def run():
        scanner.scan()
        finished.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    # Skanning skal blokkere på pause.
    assert not finished.wait(0.3)
    scanner.resume()
    assert finished.wait(5)


def test_scan_error_on_unreadable_dir(tmp_path):
    good = tmp_path / "god"
    good.mkdir()
    (good / "f.txt").write_text("f", encoding="utf-8")
    bad = good / "dalig"
    bad.mkdir()
    (bad / "g.txt").write_text("g", encoding="utf-8")
    os.chmod(bad, 0o000)
    try:
        result = _scan(good)
        # Med root-tilgang kan mappen likevel leses; hopp over da.
        if os.access(bad, os.R_OK):
            pytest.skip("kan ikke teste utilgjengelig mappe som root")
        assert result.progress.errors >= 1
        assert result.progress.status == ScanStatus.COMPLETED
    finally:
        os.chmod(bad, 0o755)