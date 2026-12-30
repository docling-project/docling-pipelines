# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""FilesystemEdedupStore: empty registrations and unreadable registry files."""

import re
from pathlib import Path

import pyarrow as pa
import pytest

from docpipe.core.operators.quality.ededup_storage.adapters.filesystem_store import FilesystemEdedupStore
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException

_SCOPE = {"job_id": "job", "node_id": "node", "job_run_id": "run"}


def test_empty_registration_returns_nothing_and_creates_no_registry(tmp_path: Path) -> None:
    """Registering no records accepts nothing and does not create the registry directory."""
    store = FilesystemEdedupStore(config={"base_dir": str(tmp_path)})

    assert store.check_and_register_hashes(**_SCOPE, records={}) == set()
    assert list(tmp_path.iterdir()) == []


def test_unreadable_registry_fails_the_flow_and_is_left_untouched(tmp_path: Path) -> None:
    """A registry file that is not Parquet raises FlowExecutionFailedException and is neither replaced nor removed."""
    store = FilesystemEdedupStore(config={"base_dir": str(tmp_path)})
    assert store.check_and_register_hashes(**_SCOPE, records={"hash-1": "doc-1"}) == {"hash-1"}
    [registry] = (tmp_path / "ededup_registry").glob("hashes_*.parquet")
    registry.write_bytes(b"not a parquet file")

    with pytest.raises(FlowExecutionFailedException, match=re.escape("Failed to register deduplication hashes")) as exc:
        store.check_and_register_hashes(**_SCOPE, records={"hash-2": "doc-2"})

    assert isinstance(exc.value.__cause__, pa.ArrowInvalid)
    assert registry.read_bytes() == b"not a parquet file"
    assert list(registry.parent.glob("*.tmp")) == []
