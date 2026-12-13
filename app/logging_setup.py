"""Logging for Duplicate File Finder.

Logger skal aldri inneholde passord, autentiseringstokener eller annet
sensitivt innhold (jfr. PROJECT_SPEC.md kap. 21.1).
"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from app.configuration import AppConfig

LOGGER_NAME = "duplicate_finder"

_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


def setup_logging(config: AppConfig) -> logging.Logger:
    """Sette opp rotlogger for programmet.

    Logges til konsoll og til roterende filer i programmets loggmappe.
    Kaller denne kun én gang under oppstart.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(config.log_level)
    logger.propagate = False

    # Unngå dubliserte handtere ved gjentatt oppsett (typisk i tester).
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(_LOG_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    log_dir = config.resolved_log_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        Path(log_dir) / "duplicate_finder.log",
        maxBytes=config.log_max_bytes,
        backupCount=config.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """Hent en underlogger under programmets rotlogger."""
    if name:
        return logging.getLogger(f"{LOGGER_NAME}.{name}")
    return logging.getLogger(LOGGER_NAME)