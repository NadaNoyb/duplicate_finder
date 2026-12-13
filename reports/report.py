"""Eksport og rapportering (Fase 5, jfr. PROJECT_SPEC.md kap. 22).

Rapporter kan eksporteres som CSV, JSON og HTML. Alle rapporter angir
tydelig om skanningen var fullført eller delvis, og inneholder aldri
hemmeligheter (kap. 21.1 og 23).
"""

from __future__ import annotations

import csv
import html
import io
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from database.database import Database


@dataclass
class ReportData:
    """Samlet datagrunnlag for en rapport."""

    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc)
        .strftime("%Y-%m-%d %H:%M:%S UTC")
    )
    scan_status: str = "ukjent"
    sources: list[dict] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    candidate_groups: list[dict] = field(default_factory=list)
    confirmed_duplicates: list[dict] = field(default_factory=list)
    revision_families: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)


def collect_report_data(db: Database, job_id: int | None = None) -> ReportData:
    """Hent alt trengs for en rapport fra databasen."""
    conn = db.connection
    data = ReportData()

    if job_id is not None:
        job = conn.execute(
            "SELECT * FROM scan_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if job is not None:
            data.scan_status = job["status"]
    else:
        latest = conn.execute(
            "SELECT status FROM scan_jobs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        data.scan_status = latest["status"] if latest else "ingen skanning"

    data.sources = [
        dict(row) for row in conn.execute(
            "SELECT id, kind, display_name, location FROM sources ORDER BY id"
        )
    ]
    data.files = [
        dict(row) for row in conn.execute(
            "SELECT f.id, f.file_name, f.relative_path, f.full_path,"
            " f.size_bytes, f.modified_at, f.normalized_name,"
            " f.revision_label, f.check_status, s.display_name AS source"
            " FROM files f JOIN sources s ON s.id = f.source_id"
            " ORDER BY f.file_name"
        )
    ]
    data.candidate_groups = [
        dict(row) for row in conn.execute(
            "SELECT g.id, g.category, g.size_bytes, g.explanation,"
            " COUNT(m.file_id) AS file_count"
            " FROM duplicate_groups g"
            " LEFT JOIN duplicate_group_members m ON m.group_id = g.id"
            " GROUP BY g.id ORDER BY g.id"
        )
    ]
    data.confirmed_duplicates = [
        dict(row) for row in conn.execute(
            "SELECT g.id AS group_id, g.explanation, f.id AS file_id,"
            " f.file_name, f.full_path, f.size_bytes"
            " FROM duplicate_groups g"
            " JOIN duplicate_group_members m ON m.group_id = g.id"
            " JOIN files f ON f.id = m.file_id"
            " WHERE g.category = 'confirmed'"
            " ORDER BY g.id, f.file_name"
        )
    ]
    data.revision_families = [
        dict(row) for row in conn.execute(
            "SELECT rf.id, rf.base_name, rf.explanation,"
            " rm.revision_label, f.file_name, f.full_path, f.size_bytes"
            " FROM revision_families rf"
            " JOIN revision_family_members rm ON rm.family_id = rf.id"
            " JOIN files f ON f.id = rm.file_id"
            " ORDER BY rf.id, rm.revision_label"
        )
    ]
    data.errors = [
        dict(row) for row in conn.execute(
            "SELECT id, scan_job_id, file_path, error_code, message"
            " FROM scan_errors ORDER BY id"
        )
    ]
    return data


def reclaimable_bytes(data: ReportData) -> int:
    """Forsiktig beregning: antall kopier minus én per gruppe (kap. 12.1).

    Revisjonsfamilier teller aldri med.
    """
    total = 0
    by_group: dict[int, list[dict]] = {}
    for row in data.confirmed_duplicates:
        by_group.setdefault(row["group_id"], []).append(row)
    for members in by_group.values():
        sizes = {m["size_bytes"] for m in members}
        if len(sizes) == 1:
            total += sizes.pop() * (len(members) - 1)
    return total


# -- CSV ----------------------------------------------------------------------


def export_csv(data: ReportData) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["# Duplicate File Finder-rapport"])
    writer.writerow(["# Generert", data.generated_at])
    writer.writerow(["# Skannestatus", data.scan_status])
    writer.writerow([])

    writer.writerow(["Kilder"])
    writer.writerow(["id", "type", "navn", "plassering"])
    for source in data.sources:
        writer.writerow(
            [source["id"], source["kind"], source["display_name"],
             source["location"]]
        )
    writer.writerow([])

    writer.writerow(["Filer"])
    writer.writerow(
        ["id", "filnavn", "relativ sti", "størrelse", "kilde",
         "normalisert navn", "revisjon", "hashstatus"]
    )
    for f in data.files:
        writer.writerow(
            [f["id"], f["file_name"], f["relative_path"], f["size_bytes"],
             f["source"], f["normalized_name"] or "",
             f["revision_label"] or "", f["check_status"] or ""]
        )
    writer.writerow([])

    writer.writerow(["Bekreftede duplikater"])
    writer.writerow(["gruppe", "filnavn", "sti", "størrelse", "begrunnelse"])
    for row in data.confirmed_duplicates:
        writer.writerow(
            [row["group_id"], row["file_name"], row["full_path"],
             row["size_bytes"], row["explanation"]]
        )
    writer.writerow([])
    writer.writerow(["Frigjørbar plass (bytes)", reclaimable_bytes(data)])

    if data.errors:
        writer.writerow([])
        writer.writerow(["Feil"])
        writer.writerow(["id", "jobb", "sti", "kode", "melding"])
        for err in data.errors:
            writer.writerow(
                [err["id"], err["scan_job_id"], err["file_path"],
                 err["error_code"], err["message"]]
            )
    return buffer.getvalue()


# -- JSON ---------------------------------------------------------------------


def export_json(data: ReportData) -> str:
    payload = {
        "generated_at": data.generated_at,
        "scan_status": data.scan_status,
        "reclaimable_bytes": reclaimable_bytes(data),
        "sources": data.sources,
        "files": data.files,
        "candidate_groups": data.candidate_groups,
        "confirmed_duplicates": data.confirmed_duplicates,
        "revision_families": data.revision_families,
        "errors": data.errors,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, default=str)


# -- HTML ---------------------------------------------------------------------


def export_html(data: ReportData) -> str:
    status_class = "ok" if data.scan_status == "completed" else "partial"
    parts = [
        "<!DOCTYPE html>",
        '<html lang="no"><head><meta charset="utf-8">',
        "<title>Duplicate File Finder-rapport</title>",
        "<style>",
        "body{font-family:sans-serif;margin:2em;}",
        "table{border-collapse:collapse;margin:1em 0;}",
        "th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;}",
        ".ok{color:green;}.partial{color:orange;}",
        "</style></head><body>",
        "<h1>Duplicate File Finder-rapport</h1>",
        f"<p>Generert: {html.escape(data.generated_at)}</p>",
        f'<p>Skannestatus: <span class="{status_class}">'
        f"{html.escape(data.scan_status)}</span></p>",
        f"<p>Filer: {len(data.files)} – "
        f"Bekreftede duplikater: {len(data.confirmed_duplicates)} – "
        f"Frigjørbar plass: {reclaimable_bytes(data):,} bytes</p>",
    ]

    def _table(headers: list[str], rows: list[list]) -> str:
        out = ["<table><tr>"]
        out += [f"<th>{html.escape(h)}</th>" for h in headers]
        out.append("</tr>")
        for row in rows:
            out.append("<tr>")
            out += [f"<td>{html.escape(str(c))}</td>" for c in row]
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    parts.append("<h2>Kilder</h2>")
    parts.append(_table(
        ["ID", "Type", "Navn", "Plassering"],
        [[s["id"], s["kind"], s["display_name"], s["location"]]
         for s in data.sources],
    ))

    parts.append("<h2>Bekreftede duplikater</h2>")
    parts.append(_table(
        ["Gruppe", "Filnavn", "Sti", "Størrelse", "Begrunnelse"],
        [[r["group_id"], r["file_name"], r["full_path"], r["size_bytes"],
          r["explanation"]] for r in data.confirmed_duplicates],
    ))

    if data.revision_families:
        parts.append("<h2>Revisjonsfamilier</h2>")
        parts.append(_table(
            ["Familie", "Filnavn", "Revisjon", "Størrelse"],
            [[r["id"], r["file_name"], r["revision_label"] or "",
              r["size_bytes"]] for r in data.revision_families],
        ))

    if data.errors:
        parts.append("<h2>Feil og advarsler</h2>")
        parts.append(_table(
            ["ID", "Sti", "Kode", "Melding"],
            [[e["id"], e["file_path"] or "", e["error_code"], e["message"]]
             for e in data.errors],
        ))

    parts.append("</body></html>")
    return "\n".join(parts)


EXPORTERS = {"csv": export_csv, "json": export_json, "html": export_html}


def export_report(db: Database, path, job_id: int | None = None):
    """Eksporter rapport til fil. Støtter .csv, .json og .html."""
    from pathlib import Path

    suffix = Path(path).suffix.lower().lstrip(".")
    if suffix not in EXPORTERS:
        raise ValueError(f"Ukjent rapportformat: {suffix}")
    data = collect_report_data(db, job_id)
    Path(path).write_text(EXPORTERS[suffix](data), encoding="utf-8")
    return Path(path)