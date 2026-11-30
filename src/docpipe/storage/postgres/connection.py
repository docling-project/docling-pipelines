# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PostgreSQL connection helpers shared by every PostgreSQL-backed component.

Builds the connection string from the ``postgres`` config section and the
``DOCPIPE_POSTGRES_*`` environment variables, and creates SQLAlchemy engines.
``get_shared_postgres_engine`` keeps one engine, and so one connection pool, per
connection configuration for the whole process.

Configuration precedence (see ``get_postgres_settings``):
1. Environment variables (``DOCPIPE_POSTGRES_*``), when non-empty
2. Nested ``postgres`` mapping in the config dict (from YAML)
3. Root keys of the config dict
4. Built-in defaults
"""

import os
import threading
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from docpipe.core.constants import DocpipeConfigKeys, EnvironmentVariables
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger("DOCPIPE_POSTGRES_DATABASE")

# One engine per (connection string, pool_size, max_overflow, pool_timeout).
_shared_engines: dict[tuple[str, int, int, int], Engine] = {}
_shared_engines_lock = threading.Lock()


def get_postgres_settings(*, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve PostgreSQL settings: environment first, then nested over root config, then defaults.

    Every setting follows the same rule. A value that is ``None`` or an empty string counts as
    not set and falls through to the next source. Sources, highest priority first:

    1. Environment variable (``DOCPIPE_POSTGRES_*``), when it is set
    2. Key in the nested ``config['postgres']`` mapping
    3. Key at the root of ``config``
    4. Built-in default

    ``schema`` has no environment variable here: components that honor a YAML ``schema`` read it from
    this result, and the job stats store reads ``DOCPIPE_POSTGRES_SCHEMA`` on its own.

    Args:
        config: Storage configuration with flat keys, a nested ``postgres`` mapping, or both.

    Returns:
        Dict with ``host``, ``port``, ``database`` (also under ``db``), ``user``, ``password``,
        ``schema``, ``pool_size``, ``max_overflow`` and ``pool_timeout``. ``password`` and
        ``schema`` are None when not configured.
    """
    config = config or {}
    nested_value = config.get(DocpipeConfigKeys.POSTGRES)
    nested: dict[str, Any] = nested_value if isinstance(nested_value, dict) else {}

    def _resolve(*, keys: tuple[str, ...], env_var: str | None = None, default: Any = None) -> Any:
        if env_var:
            env_val = os.getenv(env_var)
            if env_val is not None and env_val != "":
                return env_val
        for source in (nested, config):
            for key in keys:
                value = source.get(key)
                if value is not None and value != "":
                    return value
        return default

    # Database name can be specified as 'database' or 'db'
    database = _resolve(
        keys=(DocpipeConfigKeys.DATABASE, "db"),
        env_var=EnvironmentVariables.DOCPIPE_POSTGRES_DB,
        default="docpipe",
    )
    password = _resolve(
        keys=(DocpipeConfigKeys.PASSWORD,),
        env_var=EnvironmentVariables.DOCPIPE_POSTGRES_PASSWORD,
    )
    host = _resolve(
        keys=(DocpipeConfigKeys.HOST,), env_var=EnvironmentVariables.DOCPIPE_POSTGRES_HOST, default="localhost"
    )
    port = _resolve(keys=(DocpipeConfigKeys.PORT,), env_var=EnvironmentVariables.DOCPIPE_POSTGRES_PORT, default="5432")
    user = _resolve(
        keys=(DocpipeConfigKeys.USER,),
        env_var=EnvironmentVariables.DOCPIPE_POSTGRES_USER,
        default="docpipe_user",
    )
    schema = _resolve(keys=("schema",))
    pool_size = _resolve(keys=(DocpipeConfigKeys.POOL_SIZE,), default=5)
    max_overflow = _resolve(keys=(DocpipeConfigKeys.MAX_OVERFLOW,), default=10)
    pool_timeout = _resolve(keys=(DocpipeConfigKeys.POOL_TIMEOUT,), default=30)

    return {
        DocpipeConfigKeys.HOST: str(host),
        DocpipeConfigKeys.PORT: str(port),
        DocpipeConfigKeys.DATABASE: str(database),
        "db": str(database),
        DocpipeConfigKeys.USER: str(user),
        DocpipeConfigKeys.PASSWORD: password,
        "schema": schema,
        DocpipeConfigKeys.POOL_SIZE: int(pool_size),
        DocpipeConfigKeys.MAX_OVERFLOW: int(max_overflow),
        DocpipeConfigKeys.POOL_TIMEOUT: int(pool_timeout),
    }


def get_postgres_connection_string(*, config: dict[str, Any] | None = None) -> str | None:
    """Build PostgreSQL connection string from config or environment variables.

    Configuration precedence (see ``get_postgres_settings``):
    1. Environment variables: DOCPIPE_POSTGRES_HOST, etc.
    2. Nested config: config['postgres']['host'], etc.
    3. Root config: config['host'], etc.
    4. Built-in defaults

    Args:
        config: Optional configuration dict from YAML (flat, nested, or mixed)

    Environment Variables (take precedence over config):
        DOCPIPE_POSTGRES_HOST: Database host (default: localhost)
        DOCPIPE_POSTGRES_PORT: Database port (default: 5432)
        DOCPIPE_POSTGRES_DB: Database name (default: docpipe)
        DOCPIPE_POSTGRES_USER: Database user (default: docpipe_user)
        DOCPIPE_POSTGRES_PASSWORD: Database password (required)

    Returns:
        Connection string if password is available, None otherwise
    """
    settings = get_postgres_settings(config=config)

    password = settings.get(DocpipeConfigKeys.PASSWORD)
    if not password:
        logger.warning(
            "PostgreSQL password not configured (YAML or %s)", EnvironmentVariables.DOCPIPE_POSTGRES_PASSWORD
        )
        return None

    host = settings[DocpipeConfigKeys.HOST]
    port = settings[DocpipeConfigKeys.PORT]
    database = settings[DocpipeConfigKeys.DATABASE]
    user = settings[DocpipeConfigKeys.USER]

    connection_string = f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{database}"
    logger.info("PostgreSQL connection string built: %s@%s:%s/%s", user, host, port, database)

    return connection_string


def create_postgres_engine(*, connection_string: str, config: dict[str, Any] | None = None) -> Engine:
    """Create SQLAlchemy engine for PostgreSQL.

    Args:
        connection_string: PostgreSQL connection string
        config: Optional configuration dict for pool settings

    Returns:
        SQLAlchemy Engine instance

    Raises:
        PostgresConnectionException: If engine creation fails
    """
    from docpipe.exceptions.docpipe_exceptions import PostgresConnectionException

    settings = get_postgres_settings(config=config)
    pool_size = settings[DocpipeConfigKeys.POOL_SIZE]
    max_overflow = settings[DocpipeConfigKeys.MAX_OVERFLOW]
    pool_timeout = settings[DocpipeConfigKeys.POOL_TIMEOUT]

    try:
        engine = create_engine(
            connection_string,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_pre_ping=True,  # Verify connections before using
            echo=False,  # Set to True for SQL debugging
        )

        # Test connection
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        logger.info(
            "PostgreSQL engine created: pool_size=%s, max_overflow=%s, pool_timeout=%s",
            pool_size,
            max_overflow,
            pool_timeout,
        )
        return engine
    except Exception as e:
        logger.error("Failed to create PostgreSQL engine: %s", e)
        raise PostgresConnectionException(
            message=f"PostgreSQL engine creation failed: {e}",
            host=settings.get(DocpipeConfigKeys.HOST, "unknown"),
            database=settings.get(DocpipeConfigKeys.DATABASE, "unknown"),
        ) from e


def get_shared_postgres_engine(
    *, postgres: dict[str, Any] | None = None, owner: str = "PostgreSQL storage"
) -> Engine | None:
    """Return the engine for these connection settings, shared by the whole process.

    The first call for a connection string and pool settings creates and checks the
    engine with ``create_postgres_engine``; later calls return the same engine, so
    every component that connects with the same settings uses one connection pool.
    A cached engine is returned without taking the lock, so a slow or failing
    connection attempt never blocks the components whose engine already exists.

    Args:
        postgres: The storage configuration or ``postgres`` section. A non-empty ``DOCPIPE_POSTGRES_*``
            environment variable wins over the nested and root config values; settings that are neither
            in the environment nor in the config use the built-in defaults.
        owner: Human-readable name of the component asking, for the log messages.

    Returns:
        The shared engine, or None if no password is configured.

    Raises:
        PostgresConnectionException: If a new engine cannot connect.
    """
    connection_string = get_postgres_connection_string(config=postgres)
    if not connection_string:
        return None

    settings = get_postgres_settings(config=postgres)
    cache_key = (
        connection_string,
        settings[DocpipeConfigKeys.POOL_SIZE],
        settings[DocpipeConfigKeys.MAX_OVERFLOW],
        settings[DocpipeConfigKeys.POOL_TIMEOUT],
    )
    url = make_url(connection_string)
    target = f"{url.username}@{url.host}:{url.port}/{url.database}"

    # Fast path without the lock: a cached engine is only removed by dispose_shared_postgres_engines().
    engine = _shared_engines.get(cache_key)
    if engine is not None:
        logger.debug("Reusing shared PostgreSQL engine for %s: %s", owner, target)
        return engine

    with _shared_engines_lock:
        # Another thread may have created the engine while this one waited for the lock.
        engine = _shared_engines.get(cache_key)
        if engine is None:
            engine = create_postgres_engine(connection_string=connection_string, config=postgres)
            _shared_engines[cache_key] = engine
            logger.info("Created shared PostgreSQL engine for %s: %s", owner, target)
    return engine


def dispose_shared_postgres_engines() -> None:
    """Dispose and forget every shared engine (used on shutdown and in tests)."""
    with _shared_engines_lock:
        engines = list(_shared_engines.values())
        _shared_engines.clear()
    for engine in engines:
        engine.dispose()
