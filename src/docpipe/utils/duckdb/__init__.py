# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""DuckDB utilities for docpipe."""

from .connection_manager import DuckDBConnectionManager, DuckDBLockTimeoutError

__all__ = ["DuckDBConnectionManager", "DuckDBLockTimeoutError"]
