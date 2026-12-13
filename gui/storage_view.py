"""GUI for lagringsanalyse (Fase 7, kap. 15).

Viser lagringsbruk som tabeller og enkle stolpediagrammer (paint-event,
ingen eksterne diagrambibliotek). Inneholder ingen analyse-logikk: all
beregning skjer i `analysis.storage_analyzer`.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from analysis.storage_analyzer import (
    StorageReport,
    analyze_storage,
    format_bytes,
)
from database.database import Database

_BAR_COLOR = QColor(70, 130, 180)


class BarChart(QWidget):
    """Enkel horisontalt stolpe-diagram for de første N radene."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._labels: list[str] = []
        self._values: list[float] = []
        self.setMinimumHeight(120)

    def set_data(self, labels: list[str], values: list[float]) -> None:
        self._labels = labels
        self._values = values
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt-navn)
        painter = QPainter(self)
        if not self._values:
            painter.setPen(QColor(120, 120, 120))
            painter.drawText(self.rect(), 132, "Ingen data")
            return
        max_value = max(self._values) or 1
        width = self.width()
        row_height = max(14, self.height() // max(len(self._values), 1))
        painter.setPen(QColor(60, 60, 60))
        for index, (label, value) in enumerate(
            zip(self._labels, self._values)
        ):
            y = index * row_height
            bar_width = int((width - 220) * value / max_value)
            painter.setPen(QColor(60, 60, 60))
            painter.drawText(0, y + row_height - 4, 210, row_height, 132, label)
            painter.fillRect(215, y + 2, bar_width, row_height - 6, _BAR_COLOR)
            painter.setPen(QColor(60, 60, 60))
            painter.drawText(
                215 + bar_width + 5, y + row_height - 4,
                width - 220 - bar_width, row_height, 130, format_bytes(int(value)),
            )


class StoragePanel(QWidget):
    """Lagringsanalyse: oppsummering, tabeller og diagrammer."""

    def __init__(self, db: Database, parent=None) -> None:
        super().__init__(parent)
        self._db = db

        layout = QVBoxLayout(self)
        self._summary_label = QLabel("Trykk «Oppdater» for å analysere lagring.")
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)

        row = QHBoxLayout()
        refresh_btn = QPushButton("Oppdater")
        refresh_btn.clicked.connect(self.refresh)
        row.addWidget(refresh_btn)
        row.addStretch()
        layout.addLayout(row)

        # Diagram: fordeling per filtype
        self._type_chart = BarChart()
        layout.addWidget(QLabel("Lagringsbruk per filtype:"))
        layout.addWidget(self._type_chart)

        # Tabeller i fire paneler på rad
        tables = QHBoxLayout()
        self._source_table = self._make_table(
            ["Kilde", "Filer", "Størrelse"]
        )
        self._folder_table = self._make_table(["Mappe", "Filer", "Størrelse"])
        self._largest_table = self._make_table(
            ["Fil", "Størrelse", "Kilde"]
        )
        self._dup_table = self._make_table(
            ["Mappe", "Kandidater", "Størrelse"]
        )
        for title, table in (
            ("Per kilde", self._source_table),
            ("Per mappe", self._folder_table),
            ("Største filer", self._largest_table),
            ("Duplikatmapper", self._dup_table),
        ):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            column.addWidget(table)
            tables.addLayout(column)
        layout.addLayout(tables)

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget()
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        return table

    def refresh(self) -> None:
        report = analyze_storage(self._db)
        self._show(report)

    def _show(self, report: StorageReport) -> None:
        self._summary_label.setText(
            f"📦 {report.total_files:,} filer · "
            f"{format_bytes(report.total_bytes)} totalt · "
            f"{report.confirmed_duplicate_files:,} filer i bekreftede "
            f"duplikater ({format_bytes(report.confirmed_duplicate_bytes)}) · "
            f"frigjørbar plass: {format_bytes(report.reclaimable_bytes)}"
        )

        # Diagram per filtype (topp 8)
        top_types = report.file_types[:8]
        self._type_chart.set_data(
            [t.extension for t in top_types],
            [float(t.total_bytes) for t in top_types],
        )

        self._fill_table(
            self._source_table,
            [
                (s.display_name, f"{s.file_count:,}",
                 format_bytes(s.total_bytes))
                for s in report.sources
            ],
        )
        self._fill_table(
            self._folder_table,
            [
                (f.folder, f"{f.file_count:,}", format_bytes(f.total_bytes))
                for f in report.folders[:20]
            ],
        )
        self._fill_table(
            self._largest_table,
            [
                (f.file_name, format_bytes(f.size_bytes), f.source)
                for f in report.largest_files
            ],
        )
        self._fill_table(
            self._dup_table,
            [
                (d.folder, f"{d.candidate_count:,}",
                 format_bytes(d.total_bytes))
                for d in report.duplicate_folders
            ],
        )

    @staticmethod
    def _fill_table(table: QTableWidget, rows: list[tuple]) -> None:
        table.setRowCount(len(rows))
        for row_idx, values in enumerate(rows):
            for col_idx, value in enumerate(values):
                table.setItem(
                    row_idx, col_idx, QTableWidgetItem(str(value))
                )