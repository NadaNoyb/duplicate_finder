"""Tester for SHA-256-hashing (fase 3, kap. 10)."""

import hashlib
import threading

from core.hashing import HashCancelled, hash_file, hash_files


def _open_read(path):
    return open(path, "rb")


def test_hash_matches_sha256(tmp_path):
    f = tmp_path / "a.bin"
    data = b"hello world" * 1000
    f.write_bytes(data)
    result = hash_file(f, _open_read)
    assert result.valid
    assert result.hash_value == hashlib.sha256(data).hexdigest()
    assert result.algorithm == "sha256"


def test_hash_large_file_streaming(tmp_path):
    # Fil større enn chunk-størrelsen (1 MiB) skal hashes korrekt.
    f = tmp_path / "big.bin"
    data = bytes(range(256)) * 8192  # 2 MiB
    f.write_bytes(data)
    result = hash_file(f, _open_read)
    assert result.valid
    assert result.hash_value == hashlib.sha256(data).hexdigest()


def test_identical_files_same_hash(tmp_path):
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    a.write_bytes(b"identical")
    b.write_bytes(b"identical")
    assert hash_file(a, _open_read).hash_value == \
        hash_file(b, _open_read).hash_value


def test_missing_file_invalid(tmp_path):
    result = hash_file(tmp_path / "missing.bin", _open_read)
    assert not result.valid
    assert result.hash_value is None
    assert result.error.startswith("stat_feilet")


def test_unreadable_file_invalid(tmp_path):
    import os
    f = tmp_path / "locked.bin"
    f.write_bytes(b"data")
    os.chmod(f, 0)
    try:
        result = hash_file(f, _open_read)
        assert not result.valid
        assert result.error.startswith("lesing_feilet")
    finally:
        os.chmod(f, 0o644)


def test_cancel_before_start(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"data")
    event = threading.Event()
    event.set()
    try:
        hash_file(f, _open_read, cancel_event=event)
        assert False, "skulle kaste HashCancelled"
    except HashCancelled:
        pass


def test_hash_files_progress_and_cancel(tmp_path):
    files = []
    for i in range(5):
        f = tmp_path / f"f{i}.bin"
        f.write_bytes(b"x" * (i + 1))
        files.append(f)
    seen = []
    results = hash_files(files, _open_read,
                         progress=lambda d, t: seen.append((d, t)))
    assert len(results) == 5
    assert seen == [(1, 5), (2, 5), (3, 5), (4, 5), (5, 5)]

    # Avbrudd før første fil gir tom resultatliste.
    event = threading.Event()
    event.set()
    assert hash_files(files, _open_read, cancel_event=event) == []