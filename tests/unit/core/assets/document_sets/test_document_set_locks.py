# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the per-document-set lock registry."""

import gc
import threading
import uuid

from docpipe.core.assets.document_sets.application.services import document_set_locks
from docpipe.core.assets.document_sets.application.services.document_set_locks import document_set_lock

_WAIT_SECONDS = 5


def _unique_id() -> str:
    return f"set-{uuid.uuid4()}"


def test_same_id_returns_the_same_lock() -> None:
    document_set_id = _unique_id()

    assert document_set_lock(document_set_id=document_set_id) is document_set_lock(document_set_id=document_set_id)


def test_different_ids_return_different_locks() -> None:
    assert document_set_lock(document_set_id=_unique_id()) is not document_set_lock(document_set_id=_unique_id())


def test_lock_is_reentrant() -> None:
    document_set_id = _unique_id()

    with document_set_lock(document_set_id=document_set_id), document_set_lock(document_set_id=document_set_id):
        pass


def test_two_threads_on_one_id_are_serialized() -> None:
    document_set_id = _unique_id()
    first_inside = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()

    def first() -> None:
        with document_set_lock(document_set_id=document_set_id):
            first_inside.set()
            release_first.wait(_WAIT_SECONDS)

    def second() -> None:
        first_inside.wait(_WAIT_SECONDS)
        with document_set_lock(document_set_id=document_set_id):
            second_entered.set()

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    assert first_inside.wait(_WAIT_SECONDS)

    assert second_entered.wait(0.2) is False

    release_first.set()
    assert second_entered.wait(_WAIT_SECONDS)
    for thread in threads:
        thread.join(_WAIT_SECONDS)


def test_two_ids_do_not_block_each_other() -> None:
    id_a, id_b = _unique_id(), _unique_id()
    a_inside = threading.Event()
    release_a = threading.Event()
    b_entered = threading.Event()

    def hold_a() -> None:
        with document_set_lock(document_set_id=id_a):
            a_inside.set()
            release_a.wait(_WAIT_SECONDS)

    def enter_b() -> None:
        a_inside.wait(_WAIT_SECONDS)
        with document_set_lock(document_set_id=id_b):
            b_entered.set()

    threads = [threading.Thread(target=hold_a), threading.Thread(target=enter_b)]
    for thread in threads:
        thread.start()

    assert b_entered.wait(_WAIT_SECONDS)

    release_a.set()
    for thread in threads:
        thread.join(_WAIT_SECONDS)


def test_concurrent_first_use_creates_one_lock() -> None:
    document_set_id = _unique_id()
    barrier = threading.Barrier(16)
    locks: list[object] = []

    def fetch() -> None:
        barrier.wait(_WAIT_SECONDS)
        locks.append(document_set_lock(document_set_id=document_set_id))

    threads = [threading.Thread(target=fetch) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(_WAIT_SECONDS)

    assert len(locks) == 16
    assert all(lock is locks[0] for lock in locks)


def test_idle_lock_is_dropped_from_the_registry() -> None:
    document_set_id = _unique_id()
    lock = document_set_lock(document_set_id=document_set_id)
    assert document_set_id in document_set_locks._locks

    del lock
    gc.collect()

    assert document_set_id not in document_set_locks._locks


def test_unknown_ids_do_not_accumulate() -> None:
    before = len(document_set_locks._locks)

    for _ in range(500):
        with document_set_lock(document_set_id=_unique_id()):
            pass
    gc.collect()

    assert len(document_set_locks._locks) <= before


def test_a_waiting_thread_keeps_the_lock_registered() -> None:
    document_set_id = _unique_id()
    holder_inside = threading.Event()
    release_holder = threading.Event()
    waiter_asked = threading.Event()
    waiter_entered = threading.Event()

    def holder() -> None:
        with document_set_lock(document_set_id=document_set_id):
            holder_inside.set()
            release_holder.wait(_WAIT_SECONDS)

    def waiter() -> None:
        holder_inside.wait(_WAIT_SECONDS)
        lock = document_set_lock(document_set_id=document_set_id)
        waiter_asked.set()
        with lock:
            waiter_entered.set()

    threads = [threading.Thread(target=holder), threading.Thread(target=waiter)]
    for thread in threads:
        thread.start()
    assert waiter_asked.wait(_WAIT_SECONDS)
    gc.collect()

    assert document_set_lock(document_set_id=document_set_id) is document_set_locks._locks[document_set_id]
    assert waiter_entered.wait(0.2) is False

    release_holder.set()
    assert waiter_entered.wait(_WAIT_SECONDS)
    for thread in threads:
        thread.join(_WAIT_SECONDS)
