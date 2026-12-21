"""Tasks 1.1 and 1.2: the standalone project layout, dependency isolation, and the lint/type/coverage gates."""

import ast
import importlib
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

SLACK_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SLACK_DIR.parents[1]
PYPROJECT = tomllib.loads((SLACK_DIR / "pyproject.toml").read_text(encoding="utf-8"))
PACKAGE_DIRS = {
    "slack_kafka_contracts": SLACK_DIR / "contracts" / "slack_kafka_contracts",
    "slack_common": SLACK_DIR / "common" / "slack_common",
    "slack_bridge": SLACK_DIR / "bridge" / "slack_bridge",
    "slack_router": SLACK_DIR / "router" / "slack_router",
    "slack_replay": SLACK_DIR / "replay" / "slack_replay",
    "slack_answerer": SLACK_DIR / "answerer" / "slack_answerer",
}
DOCPIPE_FREE = ("slack_kafka_contracts", "slack_common", "slack_bridge", "slack_router", "slack_replay")


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_all_five_service_packages_and_common_exist_and_ship_in_the_wheel() -> None:
    wheel_packages = {Path(entry).name for entry in PYPROJECT["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"]}
    assert wheel_packages == set(PACKAGE_DIRS)
    for directory in PACKAGE_DIRS.values():
        assert (directory / "__init__.py").is_file()
        assert (directory / "py.typed").is_file()


def test_console_scripts_point_at_importable_callables() -> None:
    scripts = PYPROJECT["project"]["scripts"]
    assert set(scripts) == {
        "slack-bridge",
        "slack-router",
        "slack-router-gap-fill",
        "slack-replay-consumer",
        "slack-answerer",
    }
    for target in scripts.values():
        module_name, _, function = target.partition(":")
        assert callable(getattr(importlib.import_module(module_name), function))


def test_runtime_dependencies_exclude_docpipe_and_the_answerer_extra_adds_it() -> None:
    dependencies = " ".join(PYPROJECT["project"]["dependencies"])
    assert "docling" not in dependencies
    assert "docpipe" not in dependencies
    extras = PYPROJECT["project"]["optional-dependencies"]
    assert extras["answerer"] == ["docling-pipelines"]
    assert PYPROJECT["tool"]["uv"]["sources"]["docling-pipelines"]["path"] == "../.."


def test_the_docpipe_free_packages_never_import_docpipe() -> None:
    for name in DOCPIPE_FREE:
        for source in PACKAGE_DIRS[name].rglob("*.py"):
            assert "docpipe" not in _imports(source), source.relative_to(SLACK_DIR)


def test_the_docpipe_free_packages_import_without_docpipe_installed() -> None:
    code = (
        "import sys, slack_bridge.cli, slack_router, slack_replay.cli, slack_common.kafka, slack_kafka_contracts;"
        " assert not any(m == 'docpipe' or m.startswith('docpipe.') for m in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_the_project_has_its_own_lockfile_and_the_root_is_untouched() -> None:
    lock = (SLACK_DIR / "uv.lock").read_text(encoding="utf-8")
    assert 'name = "slack-kafka-services"' in lock
    assert 'name = "confluent-kafka"' in lock
    root_pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "services/slack" not in root_pyproject
    assert "slack-kafka-services" not in root_pyproject
    assert "slack-kafka-services" not in (REPO_ROOT / "uv.lock").read_text(encoding="utf-8")


def test_coverage_covers_every_package_and_has_a_threshold() -> None:
    assert set(PYPROJECT["tool"]["coverage"]["run"]["source"]) == set(PACKAGE_DIRS) | {"scripts"}
    assert "--cov-fail-under=95" in PYPROJECT["tool"]["pytest"]["ini_options"]["addopts"]
    assert "tests" in PYPROJECT["tool"]["pytest"]["ini_options"]["testpaths"]


def test_root_pre_commit_runs_lint_format_types_and_docstrings_for_the_services() -> None:
    config = yaml.safe_load((REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = {hook["id"]: hook for repo in config["repos"] for hook in repo["hooks"]}
    assert hooks["ruff"]["files"] == r"^.*\.py$"  # picks up services/slack/pyproject.toml for those files
    assert hooks["ruff-format"]["files"] == r"^.*\.py$"
    for hook_id in ("slack-services-mypy", "slack-services-interrogate"):
        assert hooks[hook_id]["files"] == r"^services/slack/.*\.py$"
        assert "cd services/slack && uv run" in hooks[hook_id]["entry"]  # runs inside the standalone project
        assert hooks[hook_id]["pass_filenames"] is False


def test_a_deliberate_lint_error_in_a_service_file_is_reported(tmp_path: Path) -> None:
    bad = SLACK_DIR / "bridge" / "slack_bridge" / "_deliberate_lint_error.py"
    bad.write_text('"""Deliberate lint error."""\n\nimport os\n', encoding="utf-8")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--config", str(SLACK_DIR / "pyproject.toml"), str(bad)],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        bad.unlink()
    assert result.returncode == 1
    assert "F401" in result.stdout


def test_a_deliberate_type_error_in_a_service_file_is_reported() -> None:
    bad = SLACK_DIR / "bridge" / "slack_bridge" / "_deliberate_type_error.py"
    bad.write_text('"""Deliberate type error."""\n\nVALUE: int = "text"\n', encoding="utf-8")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "mypy", "--config-file", str(SLACK_DIR / "pyproject.toml"), str(bad)],
            capture_output=True,
            text=True,
            check=False,
            cwd=SLACK_DIR,
        )
    finally:
        bad.unlink()
    assert result.returncode == 1
    assert "assignment" in result.stdout


def test_service_tests_count_toward_coverage() -> None:
    # The suite runs with --cov over every package, so a service module that no test touches would show as uncovered.
    addopts = PYPROJECT["tool"]["pytest"]["ini_options"]["addopts"]
    assert "--cov " in addopts + " "
    assert "slack_bridge" in PYPROJECT["tool"]["coverage"]["run"]["source"]


@pytest.mark.parametrize("script", ["guard_no_xapp.py", "apply_kafka_acls.py"])
def test_contract_scripts_still_ship(script: str) -> None:
    assert (SLACK_DIR / "scripts" / script).is_file()
