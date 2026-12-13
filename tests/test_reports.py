"""Tester for rapporteksport (fase 5, kap. 22)."""

import json

import pytest

from database.database import Database
from database.repositories import (
    DuplicateGroupRepository,
    FileRepository,
    ScanJobRepository,
    SourceRepository,
)
from reports.report import (
    collect_report_data,
    export_csv,
    export_html,
    export_json,
    export_report,
    reclaimable_bytes,
)
from sources.base_source import SourceInfo, SourceKind


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    database.connect()
    database.migrate()
    yield database
    database.close()


@pytest.fixture()
def populated(db):
    """Database med kilde, filer, fullført jobb og bekreftet duplikatgruppe."""
    info = SourceInfo(kind=SourceKind.LOCAL, display_name="Test", location="/tmp/test")
    source_id = SourceRepository(db).get_or_insert(info)
    FileRepository(db).insert_batch(source_id, [
        ("/tmp/test/a.txt", "a.txt", "a.txt", "txt", 100, None),
        ("/tmp/test/b.txt", "b.txt", "b.txt", "txt", 100, None),
        ("/tmp/test/c.txt", "c.txt", "c.txt", "txt", 50, None),
    ])
    ids = [int(r["id"]) for r in db.connection.execute(
        "SELECT id FROM files ORDER BY id"
    )]
    job_id = ScanJobRepository(db).start("metadata", source_id)
    ScanJobRepository(db).finish(job_id, "completed", 3, 250, 0)
    DuplicateGroupRepository(db).create_group(
        "confirmed", 100, "Identisk sha256", ids[:2]
    )
    return db


def test_collect_report_data(populated):
    data = collect_report_data(populated)
    assert data.scan_status == "completed"
    assert len(data.sources) == 1
    assert len(data.files) == 3
    assert len(data.confirmed_duplicates) == 2


def test_reclaimable_bytes_counts_copies_minus_one(populated):
    data = collect_report_data(populated)
    # To kopier på 100 bytes gir 100 bytes frigjørbar plass.
    assert reclaimable_bytes(data) == 100


def test_reclaimable_ignores_mixed_sizes(populated):
    ids = [int(r["id"]) for r in populated.connection.execute(
        "SELECT id FROM files ORDER BY id"
    )]
    DuplicateGroupRepository(populated).create_group(
        "confirmed", None, "Blandet", ids  # 100, 100, 50 – ulik størrelse
    )
    data = collect_report_data(populated)
    # Blandede størrelser i en gruppe teller ikke med.
    assert reclaimable_bytes(data) == 100


def test_export_csv_contains_sections(populated):
    text = export_csv(collect_report_data(populated))
    assert "# Skannestatus" in text
    assert "completed" in text
    assert "a.txt" in text
    assert "Bekreftede duplikater" in text


def test_export_json_valid(populated):
    payload = json.loads(export_json(collect_report_data(populated)))
    assert payload["scan_status"] == "completed"
    assert payload["reclaimable_bytes"] == 100
    assert len(payload["files"]) == 3


def test_export_html_escapes_and_marks_status(populated):
    html_text = export_html(collect_report_data(populated))
    assert "completed" in html_text
    assert 'class="ok"' in html_text
    assert "<table>" in html_text


def test_export_html_partial_status_class():
    from reports.report import ReportData

    data = ReportData(scan_status="partial")
    html_text = export_html(data)
    assert 'class="partial"' in html_text


def test_export_report_writes_file(populated, tmp_path):
    for fmt in ("csv", "json", "html"):
        path = tmp_path / f"rapport.{fmt}"
        export_report(populated, path)
        assert path.exists()
        assert path.stat().st_size > 0


def test_export_report_rejects_unknown_format(populated, tmp_path):
    with pytest.raises(ValueError):
        export_report(populated, tmp_path / "rapport.txt")


def test_empty_database_report(db):
    data = collect_report_data(db)
    assert data.scan_status == "ingen skanning"
    assert data.files == []
    assert reclaimable_bytes(data) == 0