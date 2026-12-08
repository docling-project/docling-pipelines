# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Parent side of process isolation, with the worker process replaced by an in-process fake.

``IsolatedWorker`` normally starts ``worker_main`` with ``subprocess.Popen``. Here ``Popen`` is replaced by a fake that
runs the real ``worker_main.serve`` loop in a thread on the child end of a real ``multiprocessing`` pipe, so the
parent's start, request, stderr and stop handling are checked on any platform and without a child interpreter.
"""

import io
import logging
import multiprocessing
import os
import re
import subprocess  # nosec B404 - only the TimeoutExpired type is used; no process is started
import sys
import tempfile
import threading
from collections.abc import Generator
from multiprocessing.connection import Connection
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.orchestration.operator_loader.isolation import worker_client, worker_main
from docpipe.core.orchestration.operator_loader.isolation.worker_client import (
    WORKER_MODULE,
    IsolatedWorker,
    IsolatedWorkerError,
    build_worker_environment,
)

OPERATOR_SOURCE = """
import pyarrow as pa
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.abstract_operator import AbstractOperator, OperatorCategory


class ClientOp(AbstractOperator):
    short_name = "client_op"
    category = OperatorCategory.Functional
    owner = DocpipeConstants.OWNER_CUSTOM

    def __init__(self, config):
        super().__init__(config)
        self.config = config
        self.updated_features = ["upper"]

    def transform(self, table, file_name=None):
        out = table.append_column("upper", pa.array([str(v).upper() for v in table.column(0).to_pylist()]))
        return [out], {"rows": table.num_rows, "secret": self.config["api_key"].reveal()}

    @staticmethod
    def get_metadata():
        return {"label": "Client"}
"""


class _ChildEnd:
    """The child pipe end as the parent sees it: closing it does not close the end the fake worker serves on."""

    def __init__(self, *, conn: Connection) -> None:
        self._conn = conn

    def fileno(self) -> int:
        return self._conn.fileno()

    def close(self) -> None:
        """The real worker process keeps its own copy of the descriptor; so does the fake."""


class _StderrStream(io.BytesIO):
    """A worker stderr pipe holding fixed lines; ``drained`` is set once the reader reached its end."""

    def __init__(self, *, lines: list[bytes]) -> None:
        super().__init__(b"".join(lines))
        self.drained = threading.Event()

    def __next__(self) -> bytes:
        try:
            return super().__next__()
        except StopIteration:
            self.drained.set()
            raise


class _FakeWorkerProcess:
    """Stands in for the ``Popen`` object: serves ``worker_main.serve`` on the child end in a thread."""

    def __init__(self, *, conn: Connection, stderr: io.BytesIO | None, ignores_stop: bool) -> None:
        self._conn = conn
        self.stderr = stderr
        self._ignores_stop = ignores_stop
        self.killed = False
        self.wait_timeouts: list[float | None] = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        try:
            worker_main.serve(conn=self._conn)
        finally:
            self._conn.close()

    def poll(self) -> int | None:
        return None if self._thread.is_alive() else 0

    def wait(self, timeout: float | None = None) -> int:
        self.wait_timeouts.append(timeout)
        if self._ignores_stop and not self.killed and timeout is not None:
            raise subprocess.TimeoutExpired(cmd="worker", timeout=timeout)
        self._thread.join(timeout)
        return 0

    def kill(self) -> None:
        self.killed = True


class _Launcher:
    """Replaces ``multiprocessing.Pipe`` and ``subprocess.Popen`` for ``worker_client`` and records the start."""

    def __init__(self) -> None:
        self.stderr_lines: list[bytes] | None = []
        self.ignores_stop = False
        self.start_error: BaseException | None = None
        # ``Connection`` on POSIX, ``PipeConnection`` on Windows.
        self.parent: Any = None
        self.child: Any = None
        self.argv: list[str] = []
        self.options: dict[str, Any] = {}
        self.process: _FakeWorkerProcess | None = None

    def pipe(self, duplex: bool = True) -> tuple[Any, _ChildEnd]:
        self.parent, self.child = multiprocessing.Pipe(duplex=duplex)
        return self.parent, _ChildEnd(conn=self.child)

    def popen(self, argv: list[str], **options: Any) -> _FakeWorkerProcess:
        self.argv = argv
        self.options = options
        if self.start_error is not None:
            raise self.start_error
        assert self.child is not None
        stderr = None if self.stderr_lines is None else _StderrStream(lines=self.stderr_lines)
        self.process = _FakeWorkerProcess(conn=self.child, stderr=stderr, ignores_stop=self.ignores_stop)
        return self.process

    def close(self) -> None:
        for conn in (self.parent, self.child):
            if conn is not None:
                conn.close()


@pytest.fixture(autouse=True)
def _forget_loaded_operator_modules() -> Generator[None, None, None]:
    """The fake worker loads the operator file in this process; do not leave its module behind."""
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        if name.startswith("custom_operator_client_op_"):
            del sys.modules[name]


@pytest.fixture
def temp_root(*, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Directory in which the worker's private directories are created, so their removal can be checked."""
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def launcher(*, monkeypatch: pytest.MonkeyPatch, temp_root: Path) -> Generator[_Launcher, None, None]:
    """Fake process start on a POSIX-looking platform; the rest of ``os`` is the real module."""
    del temp_root
    fake = _Launcher()
    monkeypatch.setattr(worker_client, "os", SimpleNamespace(name="posix", environ=os.environ))
    monkeypatch.setattr(worker_client, "multiprocessing", SimpleNamespace(Pipe=fake.pipe))
    monkeypatch.setattr(
        worker_client,
        "subprocess",
        SimpleNamespace(
            Popen=fake.popen,
            DEVNULL=subprocess.DEVNULL,
            PIPE=subprocess.PIPE,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    yield fake
    fake.close()


@pytest.fixture
def load_header(*, tmp_path: Path) -> dict[str, Any]:
    """The load request for an operator file that defines ``client_op``."""
    path = tmp_path / "client_op.py"
    path.write_text(OPERATOR_SOURCE, encoding="utf-8")
    return {
        "class_name": "ClientOp",
        "short_name": "client_op",
        "module_path": "client_op",
        "category": "Functional",
        "source_file": str(path),
    }


@pytest.fixture
def docpipe_log_propagation(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let ``caplog`` see docpipe records even after ``setup_logging`` stopped their propagation."""
    monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)


def _start(*, load_header: dict[str, Any]) -> IsolatedWorker:
    return IsolatedWorker(label="client_op", source_file=load_header["source_file"], load_header=load_header)


def _worker_dirs(*, root: Path) -> list[Path]:
    return sorted(root.glob("docpipe-worker-*"))


class TestPlatform:
    """Process isolation is POSIX-only."""

    def test_non_posix_platform_is_refused_before_anything_starts(
        self, *, launcher: _Launcher, monkeypatch: pytest.MonkeyPatch, load_header: dict[str, Any], temp_root: Path
    ) -> None:
        """On a non-POSIX ``os.name`` the constructor raises, no process is started and no directory is created."""
        monkeypatch.setattr(worker_client, "os", SimpleNamespace(name="nt", environ=os.environ))

        with pytest.raises(IsolatedWorkerError, match=re.escape("requires a POSIX platform")):
            _start(load_header=load_header)

        assert launcher.argv == []
        assert _worker_dirs(root=temp_root) == []


class TestStart:
    """Starting a worker: the command line, the failure clean-up and the load request."""

    def test_worker_is_started_with_a_fixed_command_line_and_only_the_pipe_descriptor(
        self, *, launcher: _Launcher, load_header: dict[str, Any], temp_root: Path
    ) -> None:
        """The worker module gets ``--fd`` of the child end, which is the only passed descriptor, in a private cwd."""
        worker = _start(load_header=load_header)
        try:
            assert launcher.child is not None
            descriptor = launcher.child.fileno()
            assert launcher.argv == [sys.executable, "-m", WORKER_MODULE, "--fd", str(descriptor)]
            assert launcher.options["pass_fds"] == (descriptor,)
            assert launcher.options["close_fds"] is True
            assert launcher.options["env"] == build_worker_environment(parent_environment=dict(os.environ))
            assert [str(path) for path in _worker_dirs(root=temp_root)] == [launcher.options["cwd"]]
            assert worker.alive is True
        finally:
            worker.stop()

    def test_failed_process_start_closes_the_pipe_and_removes_the_private_directory(
        self, *, launcher: _Launcher, load_header: dict[str, Any], temp_root: Path
    ) -> None:
        """An exception from ``Popen`` propagates unchanged after the parent end is closed and the cwd removed."""
        launcher.start_error = OSError("cannot start")

        with pytest.raises(OSError, match=re.escape("cannot start")):
            _start(load_header=load_header)

        assert launcher.parent is not None and launcher.parent.closed
        assert _worker_dirs(root=temp_root) == []

    def test_failed_load_stops_the_worker_and_reports_the_reason(
        self, *, launcher: _Launcher, load_header: dict[str, Any], temp_root: Path
    ) -> None:
        """A load error reply raises ``IsolatedWorkerError`` with the worker's message; the worker has exited."""
        load_header["short_name"] = "other_op"

        with pytest.raises(IsolatedWorkerError, match=re.escape("'client_op' failed: ImportError")):
            _start(load_header=load_header)

        assert launcher.process is not None and launcher.process.poll() == 0
        assert _worker_dirs(root=temp_root) == []


class TestRequests:
    """Batches sent to a running worker."""

    def test_run_returns_the_tables_metadata_and_remaining_reply_fields(
        self, *, launcher: _Launcher, load_header: dict[str, Any]
    ) -> None:
        """The batch output, the metadata (with the handed-over secret revealed by the operator) and the features."""
        del launcher
        worker = _start(load_header=load_header)
        try:
            tables, metadata, reply = worker.run(
                config={"api_key": None},
                table=pa.table({"text": ["a", "b"]}),
                secrets={'["api_key"]': "handed-over"},  # pragma: allowlist secret
            )
        finally:
            worker.stop()

        assert [table.column("upper").to_pylist() for table in tables] == [["A", "B"]]
        assert metadata == {"rows": 2, "secret": "handed-over"}  # pragma: allowlist secret
        assert reply["updated_features"] == ["upper"]
        assert "metadata" not in reply

    def test_request_after_stop_is_refused(self, *, launcher: _Launcher, load_header: dict[str, Any]) -> None:
        """``run`` on a stopped worker raises ``IsolatedWorkerError`` saying it is stopped."""
        del launcher
        worker = _start(load_header=load_header)
        worker.stop()

        with pytest.raises(IsolatedWorkerError, match=re.escape("isolated worker for 'client_op' is stopped")):
            worker.run(config={"api_key": None}, table=pa.table({"text": ["a"]}))


class TestStop:
    """Stopping a worker: idempotence, the kill after the grace period, and the private directory."""

    def test_stop_is_idempotent(self, *, launcher: _Launcher, load_header: dict[str, Any], temp_root: Path) -> None:
        """A second ``stop`` does not wait for the process again; the worker is not alive and its cwd is gone."""
        worker = _start(load_header=load_header)

        worker.stop()
        worker.stop()

        assert launcher.process is not None and launcher.process.wait_timeouts == [pytest.approx(5.0)]
        assert worker.alive is False
        assert _worker_dirs(root=temp_root) == []

    def test_worker_that_does_not_exit_in_the_grace_period_is_killed(
        self, *, launcher: _Launcher, load_header: dict[str, Any], temp_root: Path
    ) -> None:
        """When the timed wait expires the process is killed and then waited for without a timeout."""
        launcher.ignores_stop = True
        worker = _start(load_header=load_header)

        worker.stop()

        assert launcher.process is not None and launcher.process.killed is True
        assert launcher.process.wait_timeouts[1:] == [None]
        assert _worker_dirs(root=temp_root) == []

    def test_worker_without_a_stderr_stream_still_serves_and_stops(
        self, *, launcher: _Launcher, load_header: dict[str, Any], temp_root: Path
    ) -> None:
        """A process object without ``stderr`` neither breaks the stderr reader nor ``stop``."""
        launcher.stderr_lines = None
        worker = _start(load_header=load_header)

        tables, _, _ = worker.run(
            config={"api_key": None}, table=pa.table({"text": ["x"]}), secrets={'["api_key"]': "v"}
        )
        worker.stop()

        assert tables[0].column("upper").to_pylist() == ["X"]
        assert _worker_dirs(root=temp_root) == []


class TestStderr:
    """The worker's stderr is logged as warnings, up to a fixed number of lines."""

    @pytest.mark.parametrize(("line_count", "logged_count"), [(200, 200), (201, 200)])
    def test_stderr_lines_are_logged_up_to_the_limit(
        self,
        *,
        launcher: _Launcher,
        load_header: dict[str, Any],
        caplog: pytest.LogCaptureFixture,
        docpipe_log_propagation: None,
        line_count: int,
        logged_count: int,
    ) -> None:
        """Each line becomes one warning naming the worker (bad bytes replaced); lines past 200 are dropped."""
        del docpipe_log_propagation
        launcher.stderr_lines = [b"bad \xff line 0\n"] + [f"line {index}\n".encode() for index in range(1, line_count)]
        caplog.set_level(logging.WARNING, logger=worker_client.logger.name)

        worker = _start(load_header=load_header)
        assert launcher.process is not None and isinstance(launcher.process.stderr, _StderrStream)
        assert launcher.process.stderr.drained.wait(timeout=10)
        worker.stop()

        messages = [record.getMessage() for record in caplog.records if record.name == worker_client.logger.name]
        assert len(messages) == logged_count
        assert messages[0] == "isolated worker client_op: bad � line 0"
        assert messages[-1] == f"isolated worker client_op: line {logged_count - 1}"
