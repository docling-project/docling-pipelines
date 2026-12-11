# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PostgreSQL connection helpers shared by every PostgreSQL-backed component.

Builds the connection string from the storage ``config`` section of
``docling-pipelines-config.yaml`` and creates SQLAlchemy engines.
``get_shared_postgres_engine`` keeps one engine, and so one connection pool, per
connection configuration for the whole process.

All connection parameters are read directly from the config dict passed by the caller.
Keys are expected at the root of ``config`` (``host``, ``port``, ``database``, ``user``,
``password``, ...). Built-in defaults are used for keys that are absent, ``None``, or empty.
Environment variables are never consulted.
"""

import threading
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url

from docpipe.core.constants import DocpipeConfigKeys
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger("DOCPIPE_POSTGRES_DATABASE")

# One engine per (connection string, pool_size, max_overflow, pool_timeout).
_shared_engines: dict[tuple[str, int, int, int], Engine] = {}
_shared_engines_lock = threading.Lock()

# Built-in defaults for every connection parameter.
_POSTGRES_DEFAULTS: dict[str, Any] = {
    DocpipeConfigKeys.HOST: "localhost",
    DocpipeConfigKeys.PORT: "5432",
    DocpipeConfigKeys.DATABASE: "docpipe",
    DocpipeConfigKeys.USER: "docpipe_user",
    DocpipeConfigKeys.POOL_SIZE: 5,
    DocpipeConfigKeys.MAX_OVERFLOW: 10,
    DocpipeConfigKeys.POOL_TIMEOUT: 30,
}


def _get(config: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Return the first non-None, non-empty value from ``config`` for any of ``keys``."""
    for key in keys:
        value = config.get(key)
        if value is not None and value != "":
            return value
    return default


def get_postgres_connection_string(*, config: dict[str, Any] | None = None) -> str | None:
    """Build the PostgreSQL connection string from the config.

    All parameters are read directly from the root of ``config``.
    Built-in defaults are used for keys that are absent, ``None``, or empty.
    Returns ``None`` when no password is configured.

    Args:
        config: Storage configuration dict with flat connection keys.

    Returns:
        Connection string if a password is configured, None otherwise.
    """
    cfg = config or {}

    password = _get(cfg, DocpipeConfigKeys.PASSWORD)
    if not password:
        logger.warning("PostgreSQL password not configured in the 'password' config key")
        return None

    host = _get(cfg, DocpipeConfigKeys.HOST, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.HOST])
    port = _get(cfg, DocpipeConfigKeys.PORT, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.PORT])
    database = _get(cfg, DocpipeConfigKeys.DATABASE, "db", default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.DATABASE])
    user = _get(cfg, DocpipeConfigKeys.USER, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.USER])

    connection_string = URL.create(
        drivername="postgresql+psycopg2",
        username=str(user),
        password=str(password),
        host=str(host),
        port=int(port),
        database=str(database),
    ).render_as_string(hide_password=False)
    logger.info("PostgreSQL connection string built: %s@%s:%s/%s", user, host, port, database)

    return connection_string


def create_postgres_engine(*, connection_string: str, config: dict[str, Any] | None = None) -> Engine:
    """Create SQLAlchemy engine for PostgreSQL.

    Args:
        connection_string: PostgreSQL connection string.
        config: Storage configuration dict for pool settings.

    Returns:
        SQLAlchemy Engine instance.

    Raises:
        PostgresConnectionException: If engine creation fails.
    """
    from docpipe.exceptions.docpipe_exceptions import PostgresConnectionException

    cfg = config or {}
    pool_size = int(_get(cfg, DocpipeConfigKeys.POOL_SIZE, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.POOL_SIZE]))
    max_overflow = int(
        _get(cfg, DocpipeConfigKeys.MAX_OVERFLOW, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.MAX_OVERFLOW])
    )
    pool_timeout = int(
        _get(cfg, DocpipeConfigKeys.POOL_TIMEOUT, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.POOL_TIMEOUT])
    )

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
        url = make_url(connection_string)
        raise PostgresConnectionException(
            message=f"PostgreSQL engine creation failed: {e}",
            host=str(url.host or "unknown"),
            database=str(url.database or "unknown"),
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
        postgres: Storage configuration dict with flat connection keys.
        owner: Human-readable name of the component asking, for the log messages.

    Returns:
        The shared engine, or None if no password is configured.

    Raises:
        PostgresConnectionException: If a new engine cannot connect.
    """
    connection_string = get_postgres_connection_string(config=postgres)
    if not connection_string:
        return None

    cfg = postgres or {}
    pool_size = int(_get(cfg, DocpipeConfigKeys.POOL_SIZE, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.POOL_SIZE]))
    max_overflow = int(
        _get(cfg, DocpipeConfigKeys.MAX_OVERFLOW, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.MAX_OVERFLOW])
    )
    pool_timeout = int(
        _get(cfg, DocpipeConfigKeys.POOL_TIMEOUT, default=_POSTGRES_DEFAULTS[DocpipeConfigKeys.POOL_TIMEOUT])
    )
    cache_key = (connection_string, pool_size, max_overflow, pool_timeout)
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
