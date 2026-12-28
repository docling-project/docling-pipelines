# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Picks the settings a store client needs from a configured connection."""

from collections.abc import Mapping, Set
from typing import Any

# The provider schemas require an index or collection name, which only a search has.
ANY_PATH = "Any"


def pick_settings(*, connection: Mapping[str, Any], names: Set[str]) -> dict[str, Any]:
    """Return the named settings that have a value.

    A connection copied from a flow also holds write settings, such as the index name, which a search must ignore.
    """
    return {name: value for name, value in connection.items() if name in names and value is not None}
