# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Domain models for the dead-letter replay consumer."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DLQRecordCoordinates:
    """Coordinates identifying a record on the ingest dead-letter topic."""

    topic: str
    partition: int
    offset: int
    key: str
    source_topic: str
    source_partition: int
    source_offset: int
    replay_count: int
    is_placeholder: bool = False
    is_delete: bool = False
    original_routing_key: str = ""
    error_class: str = ""
    error_message: str = ""
