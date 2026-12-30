# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Per-document-set locks for read-modify-write of the stored document set.

Several writers update the same stored ``DocumentSet`` record: the metrics refresh that follows a
data write, description updates, and the data card service. Each one reads the whole record and writes
it back, so without a lock two of them in one process can overwrite each other's change.

The registry holds one re-entrant lock per document set ID. A lock is created on first use and is
held weakly: it stays registered while any thread holds or waits on it, because each of them keeps a
reference, and it is dropped once none does. A lock is therefore never removed from under a waiting
thread, and IDs that never exist (for example random IDs in a 404 flood) do not accumulate.

The locks serialize writers inside one process only. They do not cover several API replicas or
process workers.
"""

import threading
import weakref
from contextlib import AbstractContextManager

_registry_guard = threading.Lock()
_locks: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()


def document_set_lock(*, document_set_id: str) -> AbstractContextManager[bool]:
    """Return the lock of a document set, to be used as a context manager.

    The lock is re-entrant, so a method holding it may call another that takes it too.

    Args:
        document_set_id: Identifier of the document set.

    Returns:
        The context manager that holds the lock of the document set.
    """
    with _registry_guard:
        lock = _locks.get(document_set_id)
        if lock is None:
            lock = threading.RLock()
            _locks[document_set_id] = lock
    return lock
