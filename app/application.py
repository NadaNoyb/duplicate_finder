"""Applikasjonsoppsett: database, logging og hovedvindu."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from app.configuration import AppConfig, load_config
from app.logging_setup import get_logger, setup_logging
from database.database import Database
from gui.main_window import MainWindow

logger = get_logger("application")


def run(config: AppConfig | None = None) -> int:
    config = config or load_config()
    setup_logging(config)
    logger.info("Duplicate File Finder starter (Fase 1)")

    db = Database(config.database_path)
    db.connect()
    db.migrate()

    app = QApplication(sys.argv)
    app.setApplicationName("Duplicate File Finder")

    window = MainWindow(db)
    window.show()

    exit_code = app.exec()
    db.close()
    return exit_code