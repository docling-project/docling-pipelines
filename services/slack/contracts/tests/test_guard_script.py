# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 2.2: the pre-exec guard script that wraps the ingest worker."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from .conftest import FAKE_APP_TOKEN, GUARD_SCRIPT

WORKER = [sys.executable, "-c", "print('worker-started')"]


@pytest.fixture(scope="module")
def guard_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("guard_no_xapp", GUARD_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["guard_no_xapp"] = module
    spec.loader.exec_module(module)
    return module


def _run(
    *args: str, extra_env: dict[str, str] | None = None, drop_env: tuple[str, ...] = ()
) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key not in drop_env and not value.startswith("xapp-")}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, str(GUARD_SCRIPT), *args], capture_output=True, text=True, env=env, check=False
    )


def test_starts_the_worker_without_a_token() -> None:
    result = _run("--", *WORKER)
    assert result.returncode == 0, result.stderr
    assert "worker-started" in result.stdout


def test_command_without_double_dash_is_also_accepted() -> None:
    assert "worker-started" in _run(*WORKER).stdout


def test_refuses_an_environment_with_an_app_token() -> None:
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert result.returncode == 78
    assert "worker-started" not in result.stdout


def test_refusal_names_the_variable_but_never_the_value() -> None:
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert "SLACK_APP_TOKEN" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr + result.stdout
    assert "xapp-" not in result.stderr + result.stdout


def test_refuses_any_variable_name_holding_the_token() -> None:
    result = _run("--", *WORKER, extra_env={"INNOCENT_LOOKING": "  " + FAKE_APP_TOKEN})
    assert result.returncode == 78
    assert "INNOCENT_LOOKING" in result.stderr


def test_refuses_a_command_argument_with_the_token() -> None:
    result = _run("--", sys.executable, "-c", "print(1)", FAKE_APP_TOKEN)
    assert result.returncode == 78
    assert "argument 4" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr


def test_refuses_a_file_secret_holding_the_token(tmp_path: Path) -> None:
    secret = tmp_path / "token"
    secret.write_text(FAKE_APP_TOKEN + "\n", encoding="utf-8")
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN_FILE": str(secret)})
    assert result.returncode == 78
    assert "SLACK_APP_TOKEN_FILE" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr


def test_unreadable_or_clean_file_secret_is_allowed(tmp_path: Path) -> None:
    clean = tmp_path / "bot"
    clean.write_text("xoxb-not-an-app-token", encoding="utf-8")
    result = _run("--", *WORKER, extra_env={"SLACK_BOT_TOKEN_FILE": str(clean), "MISSING_FILE": str(tmp_path / "nope")})
    assert result.returncode == 0, result.stderr


def test_other_slack_tokens_are_not_blocked() -> None:
    assert _run("--", *WORKER, extra_env={"SLACK_BOT_TOKEN": "xoxb-1-2-3"}).returncode == 0


def test_requires_a_command() -> None:
    assert _run().returncode == 64
    assert _run("--").returncode == 64


def test_worker_exit_status_is_preserved() -> None:
    result = _run("--", sys.executable, "-c", "raise SystemExit(3)")
    assert result.returncode == 3


@pytest.mark.parametrize("value", ["xapp-", "xapp-x"])
def test_prefix_alone_is_enough_to_refuse(value: str) -> None:
    assert _run("--", *WORKER, extra_env={"ANY": value}).returncode == 78


@pytest.mark.parametrize(
    "flag", [f"--slack-app-token={FAKE_APP_TOKEN}", f"-t={FAKE_APP_TOKEN}", f"--token=  {FAKE_APP_TOKEN}"]
)
def test_refuses_flag_equals_value_argument_with_app_token(flag: str) -> None:
    result = _run("--", sys.executable, "-c", "print(1)", flag)
    assert result.returncode == 78
    assert "argument 4" in result.stderr
    assert FAKE_APP_TOKEN not in result.stderr


def test_allows_flag_equals_value_argument_without_app_token() -> None:
    result = _run("--", sys.executable, "-c", "print('worker-started')", "--slack-bot-token=xoxb-123")
    assert result.returncode == 0, result.stderr
    assert "worker-started" in result.stdout


def test_fifo_file_secret_does_not_hang(tmp_path: Path) -> None:
    if not hasattr(os, "mkfifo"):  # pragma: no cover - non-POSIX only
        pytest.skip("os.mkfifo is not available on this platform")
    fifo = tmp_path / "token.fifo"
    os.mkfifo(fifo)
    result = _run("--", *WORKER, extra_env={"SLACK_APP_TOKEN_FILE": str(fifo)})
    assert result.returncode == 0, result.stderr
    assert "worker-started" in result.stdout


def test_in_process_find_offenders_and_main_coverage(
    guard_module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = tmp_path / "secret"
    secret.write_text(FAKE_APP_TOKEN, encoding="utf-8")
    subdir = tmp_path / "dir"
    subdir.mkdir()

    offenders = guard_module.find_offenders(
        environ={
            "CLEAN": "ok",
            "DIRECT": FAKE_APP_TOKEN,
            "SECRET_FILE": str(secret),
            "DIR_FILE": str(subdir),
            "MISSING_FILE": str(tmp_path / "missing"),
            "NULL_FILE": "bad\x00path",
        },
        argv=["cmd", "--bot=xoxb-1", f"--app={FAKE_APP_TOKEN}", FAKE_APP_TOKEN],
    )
    assert offenders == [
        "env DIRECT",
        "file referenced by env SECRET_FILE",
        "argument 3",
        "argument 4",
    ]

    # Usage error
    assert guard_module.main(["guard_no_xapp.py"]) == 64
    assert guard_module.main(["guard_no_xapp.py", "--"]) == 64

    # Refusal
    monkeypatch.setattr(os, "environ", {"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert guard_module.main(["guard_no_xapp.py", "--", "worker"]) == 78
    err = capsys.readouterr().err
    assert "SLACK_APP_TOKEN" in err
    assert FAKE_APP_TOKEN not in err

    # Clean execvp
    executed: list[tuple[str, list[str]]] = []

    def fake_execvp(file: str, args: list[str]) -> None:
        executed.append((file, args))
        raise SystemExit(0)

    monkeypatch.setattr(os, "environ", {"SLACK_BOT_TOKEN": "xoxb-ok"})
    monkeypatch.setattr(os, "execvp", fake_execvp)
    with pytest.raises(SystemExit):
        guard_module.main(["guard_no_xapp.py", "--", "worker", "--flag"])
    assert executed == [("worker", ["worker", "--flag"])]
    executed.clear()
    with pytest.raises(SystemExit):
        guard_module.main(["guard_no_xapp.py", "worker"])
    assert executed == [("worker", ["worker"])]
