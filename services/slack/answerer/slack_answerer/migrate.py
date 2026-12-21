# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``python -m slack_answerer.migrate``: create or upgrade the answerer's lease table.

The migration has its own version table (``slack_answerer_alembic_version``), so it cannot collide with the job
management migrations in a shared database. Running it again changes nothing. It needs ``alembic`` (installed with the
``answerer`` extra) and a ``DATABASE_URL`` (or ``POSTGRES_URL``).
"""

import logging
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from alembic import command
from alembic.config import Config

from slack_common.logging_setup import configure_logging
from slack_common.settings import EnvReader
from slack_common.startup import guard_against_app_token

logger = logging.getLogger(__name__)

SERVICE_NAME = "slack-answerer-migrate"
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
EXIT_OK = 0
EXIT_CONFIG = 78


def build_config(*, database_url: str) -> Config:
    """Build the Alembic configuration for the packaged migrations and ``database_url``."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # Alembic reads the value through ConfigParser, where a literal percent sign must be doubled.
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def upgrade(*, database_url: str) -> None:
    """Bring the database to the latest answerer revision (a no-op when it is already there)."""
    command.upgrade(build_config(database_url=database_url), "head")


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """Run the migration against ``DATABASE_URL`` and return the process exit status."""
    del argv
    configure_logging(service=SERVICE_NAME)
    guard_against_app_token(service=SERVICE_NAME, config=env)
    reader = EnvReader(env)
    database_url = reader.secret("DATABASE_URL") or reader.secret("POSTGRES_URL")
    if not database_url:
        logger.error("Configuration error: DATABASE_URL (or POSTGRES_URL) is required")
        return EXIT_CONFIG
    upgrade(database_url=database_url)
    logger.info("answerer migrations are at head")
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
