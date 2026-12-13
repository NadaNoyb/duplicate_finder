"""Sentral konfigurasjon for Duplicate File Finder.

Konfigurasjonen leses fra en lokal konfigurasjonsfil (INI-format) i
programmets dataområde. Passord og andre hemmeligheter skal aldri lagres her
(jfr. PROJECT_SPEC.md kap. 6 og 23); legitimasjon lagres i operativsystemets
nøkkellager via `keyring`.
"""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path

# Standard plassering for programmets dataområde på Linux.
_DEFAULT_DATA_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "duplicate-file-finder"

_CONFIG_FILENAME = "config.ini"


@dataclass
class AppConfig:
    """Konfigurasjon for hele programmet."""

    data_dir: Path = field(default_factory=lambda: _DEFAULT_DATA_DIR)
    log_level: str = "INFO"
    log_dir: Path | None = None
    log_max_bytes: int = 1_000_000
    log_backup_count: int = 3

    @property
    def database_path(self) -> Path:
        """Databasefilen skal være lokal for programmet (kap. 18)."""
        return self.data_dir / "duplicate_finder.db"

    @property
    def config_path(self) -> Path:
        return self.data_dir / _CONFIG_FILENAME

    @property
    def resolved_log_dir(self) -> Path:
        return self.log_dir if self.log_dir is not None else self.data_dir / "logs"


def load_config(data_dir: Path | None = None) -> AppConfig:
    """Les konfigurasjon fra disk, med fornuftige standardverdier."""
    config = AppConfig()
    if data_dir is not None:
        config.data_dir = data_dir

    parser = configparser.ConfigParser()
    if config.config_path.is_file():
        parser.read(config.config_path, encoding="utf-8")

    if parser.has_option("logging", "level"):
        config.log_level = parser.get("logging", "level").upper()
    if parser.has_option("logging", "dir"):
        config.log_dir = Path(parser.get("logging", "dir"))
    if parser.has_option("logging", "max_bytes"):
        config.log_max_bytes = parser.getint("logging", "max_bytes")
    if parser.has_option("logging", "backup_count"):
        config.log_backup_count = parser.getint("logging", "backup_count")

    return config


def save_config(config: AppConfig) -> None:
    """Lagre konfigurasjon til disk. Lagrer aldri hemmeligheter."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    parser = configparser.ConfigParser()
    parser["logging"] = {
        "level": config.log_level,
        "dir": str(config.resolved_log_dir),
        "max_bytes": str(config.log_max_bytes),
        "backup_count": str(config.log_backup_count),
    }
    with config.config_path.open("w", encoding="utf-8") as fh:
        parser.write(fh)