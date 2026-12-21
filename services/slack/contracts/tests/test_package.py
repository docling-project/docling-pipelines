# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.1: the package is standalone and isolated from docpipe and the root workspace."""

import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import slack_kafka_contracts

from .conftest import REPO_ROOT, SLACK_DIR

PACKAGE_DIR = Path(slack_kafka_contracts.__file__).resolve().parent


def _imported_modules(path: Path) -> set[str]:
    """Return the top-level module names imported by one Python file."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_import_succeeds_without_docpipe_installed() -> None:
    code = "import sys, slack_kafka_contracts; assert 'docpipe' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_package_imports_only_stdlib_and_itself() -> None:
    allowed = set(sys.stdlib_module_names) | {"slack_kafka_contracts"}
    for source in PACKAGE_DIR.glob("*.py"):
        assert _imported_modules(source) <= allowed, source.name


def test_project_runtime_dependencies_are_only_the_client_libraries() -> None:
    # The contracts package itself stays stdlib-only (test above); the services add only Kafka and Slack clients.
    project = tomllib.loads((SLACK_DIR / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    names = {re.split(r"[=<>~!\[; ]", dependency, maxsplit=1)[0] for dependency in project["dependencies"]}
    assert names == {"confluent-kafka", "slack-sdk"}


def test_project_ships_own_lockfile() -> None:
    assert (SLACK_DIR / "pyproject.toml").is_file()
    assert (SLACK_DIR / "uv.lock").is_file()


def test_root_workspace_does_not_reference_the_project() -> None:
    root_pyproject = REPO_ROOT / "pyproject.toml"
    if not root_pyproject.is_file():  # pragma: no cover - only when the project is vendored elsewhere
        return
    text = root_pyproject.read_text(encoding="utf-8")
    assert "tool.uv.workspace" not in text
    assert "services/slack" not in text
    assert "slack_kafka_contracts" not in text
    assert "slack-kafka-services" not in (REPO_ROOT / "uv.lock").read_text(encoding="utf-8")


def test_docpipe_does_not_import_the_package() -> None:
    src = REPO_ROOT / "src" / "docpipe"
    if not src.is_dir():  # pragma: no cover - only when the project is vendored elsewhere
        return
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in src.rglob("*.py")
        if "slack_kafka_contracts" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
