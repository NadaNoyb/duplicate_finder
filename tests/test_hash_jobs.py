"""Tester for full innholdskontroll av registrerte filer."""

from core.hash_jobs import HashWorker
from database.database import Database
from database.repositories import (
    DuplicateGroupRepository,
    FileRepository,
    SourceRepository,
)
from sources.local_source import LocalSource


def test_hash_worker_checks_all_extensions_and_finds_cross_type_duplicates(
    tmp_path,
):
    root = tmp_path / "source"
    root.mkdir()
    extensions = [
        ".pdf", ".jpg", ".docx", ".zip", ".mp4", ".bin", ".txt",
        ".csv", ".json", ".odt", ".xlsx", ".tar", ".gz", ".png",
        ".epub", ".rtf", ".wav", ".psd", ".sqlite", ".webm", "",
    ]
    contents = [b"dup", b"dup"] + [bytes([index]) * 3 for index in range(19)]
    source = LocalSource(root)

    db = Database(tmp_path / "test.db")
    db.connect()
    db.migrate()
    try:
        source_id = SourceRepository(db).get_or_insert(source.get_source_info())
        batch = []
        duplicate_names = {"file_00.pdf", "file_01.jpg"}
        for index, (extension, content) in enumerate(zip(extensions, contents)):
            path = root / f"file_{index:02d}{extension}"
            path.write_bytes(content)
            batch.append(
                (
                    str(path),
                    path.name,
                    path.name,
                    path.suffix or None,
                    len(content),
                    None,
                )
            )
        FileRepository(db).insert_batch(source_id, batch)

        HashWorker(db, str(root), source=source).run()

        rows = db.connection.execute(
            "SELECT file_name, check_status FROM files"
        ).fetchall()
        assert len(rows) == len(extensions)
        assert all(row["check_status"] == "ok" for row in rows)

        groups = DuplicateGroupRepository(db).confirmed_with_files()
        assert {row["file_name"] for row in groups} == duplicate_names
    finally:
        db.close()
