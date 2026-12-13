"""Programoppstart for Duplicate File Finder.

Starter GUI-applikasjonen (Fase 1). Med --check kjøres kun en
grunnlagsverifisering uten GUI (fra Fase 0).
"""

from __future__ import annotations

import sys


def main() -> int:
    if "--check" in sys.argv:
        from app.configuration import load_config
        from app.logging_setup import get_logger, setup_logging
        from database.database import Database

        config = load_config()
        setup_logging(config)
        logger = get_logger("main")
        logger.info("Grunnlagsjekk (--check)")
        with Database(config.database_path) as db:
            version = db.migrate()
            logger.info("Database versjon %d ved %s", version, db.path)
        return 0

    from app.application import run

    return run()


if __name__ == "__main__":
    sys.exit(main())