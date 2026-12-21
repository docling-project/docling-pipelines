# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tasks 2.2, 3.1, 3.2, 3.3 and 3.4 (static): the Slack Compose overlay layered over the core stack."""

import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest
import yaml

from .conftest import (
    CORE_COMPOSE,
    CORE_ENV_EXAMPLE,
    REPO_ROOT,
    SLACK_COMPOSE,
    SLACK_DIR,
    SLACK_ENV_EXAMPLE,
    compose_env,
    interpolate,
    merge_compose,
)

CORE_DIR = CORE_COMPOSE.parent
CORE_ENV = compose_env(CORE_ENV_EXAMPLE)
SLACK_ENV = compose_env(CORE_ENV_EXAMPLE, SLACK_ENV_EXAMPLE)


@pytest.fixture(scope="module")
def core() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(CORE_COMPOSE.read_text(encoding="utf-8"))
    return loaded


@pytest.fixture(scope="module")
def overlay() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(SLACK_COMPOSE.read_text(encoding="utf-8"))
    return loaded


@pytest.fixture(scope="module")
def merged(core: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = merge_compose(base=core, overlay=overlay)
    return result


def _resolved_registration(*, compose: dict[str, Any], env: dict[str, str], service: str) -> tuple[str, list[str]]:
    """Return the schema file and topics a registration service would pass to register_schema.py."""
    command = [interpolate(text=str(part), env=env) for part in compose["services"][service]["command"]]
    schema_file = command[command.index("--schema-file") + 1]
    topics = [part for part in command[command.index("--schema-file") + 2 :] if part]
    return schema_file, topics


def _host_path(volume: str) -> str:
    """Return the host side of a ``host:container[:mode]`` bind mount."""
    return volume.split(":")[0]


# --- 3.1 env file and subject names -------------------------------------------------------------------------------


def test_slack_env_file_sets_the_slack_input_topic() -> None:
    assert compose_env(SLACK_ENV_EXAMPLE)["KAFKA_INPUT_TOPIC"] == "docpipe.input"


def test_core_env_example_keeps_its_default_topic() -> None:
    assert CORE_ENV["KAFKA_INPUT_TOPIC"] == "docpipe-input"
    assert "docpipe.input" not in CORE_ENV_EXAMPLE.read_text(encoding="utf-8")


def test_layered_stack_registers_the_dotted_subject(core: dict[str, Any]) -> None:
    _, topics = _resolved_registration(compose=core, env=SLACK_ENV, service="schema-registry-init")
    assert [f"{topic}-value" for topic in topics] == ["docpipe.input-value", "docpipe.input.dlq-value"]


def test_core_stack_alone_still_uses_the_default_subject(core: dict[str, Any]) -> None:
    _, topics = _resolved_registration(compose=core, env=CORE_ENV, service="schema-registry-init")
    assert [f"{topic}-value" for topic in topics] == ["docpipe-input-value", "docpipe-input.dlq-value"]


def test_layered_ingest_worker_listens_on_the_slack_input_topic(merged: dict[str, Any]) -> None:
    worker_env = merged["services"]["docpipe"]["environment"]
    assert interpolate(text=worker_env["KAFKA_INPUT_TOPIC"], env=SLACK_ENV) == "docpipe.input"
    assert (
        interpolate(text=merged["services"]["kafka-init"]["environment"]["KAFKA_INPUT_TOPIC"], env=SLACK_ENV)
        == "docpipe.input"
    )


def test_slack_env_keeps_the_dead_letter_topic_aligned_with_the_input_topic() -> None:
    assert SLACK_ENV["DOCPIPE_EVENT_DLQ_TOPIC"] == f"{SLACK_ENV['KAFKA_INPUT_TOPIC']}.dlq"


# --- 3.2 topic creation -------------------------------------------------------------------------------------------


def test_overlay_adds_slack_services_without_replacing_core_ones(core: dict[str, Any], overlay: dict[str, Any]) -> None:
    new = set(overlay["services"]) - set(core["services"])
    assert new == {"slack-kafka-init", "slack-register-schema"}
    assert set(overlay["services"]) & set(core["services"]) == {"docpipe"}


def test_overlay_only_adds_guard_wiring_to_the_core_worker(overlay: dict[str, Any]) -> None:
    assert set(overlay["services"]["docpipe"]) == {"entrypoint", "command", "volumes", "depends_on"}


def test_topic_init_runs_after_core_kafka_init_and_broker(overlay: dict[str, Any]) -> None:
    depends = overlay["services"]["slack-kafka-init"]["depends_on"]
    assert depends["kafka-init"]["condition"] == "service_completed_successfully"
    assert depends["kafka"]["condition"] == "service_healthy"


def test_topic_init_mounts_the_script_that_exists(overlay: dict[str, Any]) -> None:
    service = overlay["services"]["slack-kafka-init"]
    assert service["entrypoint"] == ["/bin/sh", "/kafka-init-slack.sh"]
    (volume,) = service["volumes"]
    host = (CORE_DIR / _host_path(volume)).resolve()
    assert host == SLACK_DIR / "scripts" / "kafka-init-slack.sh"
    assert host.is_file()


def test_topic_init_default_retention_values(overlay: dict[str, Any]) -> None:
    env = overlay["services"]["slack-kafka-init"]["environment"]
    assert interpolate(text=env["SLACK_WORKING_RETENTION_MS"], env={}) == str(7 * 24 * 3600 * 1000)
    assert interpolate(text=env["SLACK_DLQ_RETENTION_MS"], env={}) == str(14 * 24 * 3600 * 1000)
    assert SLACK_ENV["SLACK_WORKING_RETENTION_MS"] == "604800000"
    assert SLACK_ENV["SLACK_DLQ_RETENTION_MS"] == "1209600000"


# --- 3.3 schema registration --------------------------------------------------------------------------------------


def test_overlay_registers_the_question_schema_for_the_questions_subject(overlay: dict[str, Any]) -> None:
    schema_file, topics = _resolved_registration(compose=overlay, env=SLACK_ENV, service="slack-register-schema")
    assert topics == ["slack.questions"]  # subject slack.questions-value
    assert schema_file == "/app/schemas/question_event.v1.json"


def test_registration_service_runs_as_non_root(overlay: dict[str, Any]) -> None:
    user = str(overlay["services"]["slack-register-schema"].get("user", ""))
    assert user
    assert not user.startswith("0")
    assert user != "root"


def test_registration_mounts_resolve_to_real_files(overlay: dict[str, Any]) -> None:
    hosts = {_host_path(volume): volume for volume in overlay["services"]["slack-register-schema"]["volumes"]}
    resolved = {(CORE_DIR / host).resolve() for host in hosts}
    assert SLACK_DIR / "contracts" / "slack_kafka_contracts" / "schemas" in resolved
    assert CORE_DIR / "helpers" / "register_schema.py" in resolved
    assert all(path.exists() for path in resolved)
    assert (SLACK_DIR / "contracts" / "slack_kafka_contracts" / "schemas" / "question_event.v1.json").is_file()


def test_registration_runs_after_topics_and_registry(overlay: dict[str, Any]) -> None:
    depends = overlay["services"]["slack-register-schema"]["depends_on"]
    assert depends["slack-kafka-init"]["condition"] == "service_completed_successfully"
    assert depends["schema-registry"]["condition"] == "service_healthy"


def test_slack_setup_completes_before_any_slack_consumer_starts(merged: dict[str, Any]) -> None:
    depends = merged["services"]["docpipe"]["depends_on"]
    assert depends["slack-kafka-init"]["condition"] == "service_completed_successfully"
    assert depends["slack-register-schema"]["condition"] == "service_completed_successfully"
    # The core dependencies stay in place after the merge (schema-registry-init waits on kafka-init & schema-registry).
    assert depends["schema-registry-init"]["condition"] == "service_completed_successfully"


# --- 3.4 core stack alone -----------------------------------------------------------------------------------------


def test_core_compose_defines_no_slack_service_or_topic(core: dict[str, Any]) -> None:
    assert not [name for name in core["services"] if "slack" in name]
    assert "slack" not in CORE_COMPOSE.read_text(encoding="utf-8").lower()


def test_core_alone_resolves_to_only_the_input_topic_and_its_dead_letter_topic(core: dict[str, Any]) -> None:
    init_env = core["services"]["kafka-init"]["environment"]
    topic = interpolate(text=init_env["KAFKA_INPUT_TOPIC"], env=CORE_ENV)
    dlq = interpolate(text=init_env["DOCPIPE_EVENT_DLQ_TOPIC"], env=CORE_ENV)
    assert (topic, dlq) == ("docpipe-input", "docpipe-input.dlq")
    assert "slack-kafka-init" not in core["services"]


# --- 2.2 ingest worker guard wiring -------------------------------------------------------------------------------


def test_worker_entrypoint_is_the_guard_and_keeps_the_image_command(merged: dict[str, Any]) -> None:
    worker = merged["services"]["docpipe"]
    assert worker["entrypoint"] == ["python", "/opt/slack/guard_no_xapp.py", "--"]
    dockerfile = (CORE_DIR.parent / "Dockerfile").read_text(encoding="utf-8")
    image_cmd = re.search(r"^CMD (\[.*\])$", dockerfile, re.MULTILINE)
    assert image_cmd is not None
    assert worker["command"] == yaml.safe_load(image_cmd.group(1))


def test_guard_mount_resolves_to_the_script(overlay: dict[str, Any]) -> None:
    (volume,) = overlay["services"]["docpipe"]["volumes"]
    assert (CORE_DIR / _host_path(volume)).resolve() == SLACK_DIR / "scripts" / "guard_no_xapp.py"
    assert volume.split(":")[1] == "/opt/slack/guard_no_xapp.py"


def test_worker_volumes_merge_without_target_collisions(core: dict[str, Any], merged: dict[str, Any]) -> None:
    core_targets = [volume.split(":")[1] for volume in core["services"]["docpipe"]["volumes"]]
    merged_targets = [volume.split(":")[1] for volume in merged["services"]["docpipe"]["volumes"]]
    assert len(merged_targets) == len(set(merged_targets))
    assert set(core_targets) < set(merged_targets)
    assert "/opt/slack/guard_no_xapp.py" in merged_targets


def test_worker_has_an_explicit_environment_without_the_app_token(merged: dict[str, Any]) -> None:
    worker = merged["services"]["docpipe"]
    assert "env_file" not in worker
    environment = worker["environment"]
    assert isinstance(environment, dict)  # an explicit map, not a list that could forward host variables
    assert not [name for name in environment if "APP_TOKEN" in name.upper() or name.upper() == "SLACK_APP_TOKEN"]
    assert not [value for value in environment.values() if str(value).lstrip().startswith("xapp-")]
    # Every value is a literal or a documented compose variable, never a bare host pass-through such as "${SLACK_APP_TOKEN}".
    assert "SLACK_APP_TOKEN" not in yaml.safe_dump(worker)


def test_no_service_in_the_layered_stack_receives_the_app_token(merged: dict[str, Any]) -> None:
    for name, service in merged["services"].items():
        assert "env_file" not in service, name
        assert "SLACK_APP_TOKEN" not in yaml.safe_dump(service), name
    # Only comments may mention the variable, never a key or value.
    assert "SLACK_APP_TOKEN" not in yaml.safe_dump(yaml.safe_load(SLACK_COMPOSE.read_text(encoding="utf-8")))


def test_env_files_never_hold_an_app_token() -> None:
    for path in (SLACK_ENV_EXAMPLE, CORE_ENV_EXAMPLE):
        assert not re.search(r"xapp-[A-Za-z0-9]", path.read_text(encoding="utf-8")), path


def test_documented_layered_command_references_existing_files() -> None:
    header = SLACK_COMPOSE.read_text(encoding="utf-8").split("\n\n", 1)[0].replace("#", " ").replace("\\\n", " ")
    arguments = shlex.split(header.split("docker compose", 1)[1])
    files = [arguments[index + 1] for index, argument in enumerate(arguments) if argument == "-f"]
    assert files == [
        "deployments/docker/event-streaming/docker-compose.yml",
        "services/slack/docker-compose.slack.yml",
    ]
    assert all((REPO_ROOT / file).is_file() for file in files)


def _compose_probe(command: list[str]) -> bool:
    return subprocess.run([*command, "version"], capture_output=True, check=False, timeout=60).returncode == 0


def _first_working_compose(
    *, candidates: Iterable[str | None], probe: Callable[[list[str]], bool] = _compose_probe
) -> list[str] | None:
    """Return ``[<engine>, "compose"]`` for the first installed engine whose compose plugin answers, else None."""
    for candidate in candidates:
        path = shutil.which(candidate) if candidate else None
        if path and probe([path, "compose"]):
            return [path, "compose"]
    return None


def _compose_command() -> list[str] | None:
    """Find a Compose CLI: ``CONTAINER_ENGINE`` first, then docker, then podman (same order as test_container)."""
    return _first_working_compose(candidates=[os.environ.get("CONTAINER_ENGINE"), "docker", "podman"])


@pytest.fixture(scope="module")
def compose_command() -> list[str]:
    command = _compose_command()
    if command is None:
        pytest.skip("neither docker compose nor podman compose is available")
    return command


def test_compose_lookup_falls_back_to_podman_when_docker_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    installed = {"podman": "/usr/bin/podman"}
    monkeypatch.setattr(shutil, "which", installed.get)
    assert _first_working_compose(candidates=[None, "docker", "podman"], probe=lambda _command: True) == [
        "/usr/bin/podman",
        "compose",
    ]


def test_compose_lookup_skips_an_engine_whose_compose_plugin_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    installed = {"docker": "/usr/bin/docker", "podman": "/usr/bin/podman"}
    monkeypatch.setattr(shutil, "which", installed.get)
    found = _first_working_compose(candidates=["docker", "podman"], probe=lambda command: command[0].endswith("podman"))
    assert found == ["/usr/bin/podman", "compose"]


def test_compose_lookup_prefers_the_first_working_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    installed = {"docker": "/usr/bin/docker", "podman": "/usr/bin/podman"}
    monkeypatch.setattr(shutil, "which", installed.get)
    assert _first_working_compose(candidates=["podman", "docker"], probe=lambda _command: True) == [
        "/usr/bin/podman",
        "compose",
    ]


def test_compose_lookup_returns_none_without_an_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    assert _first_working_compose(candidates=[None, "docker", "podman"], probe=lambda _command: True) is None


def test_layered_stack_renders_with_compose(compose_command: list[str], tmp_path: Path) -> None:
    # One merged env file (core first, Slack last wins): podman-compose honours only a single --env-file.
    layered_env = tmp_path / "layered.env"
    layered_env.write_text(
        CORE_ENV_EXAMPLE.read_text(encoding="utf-8")
        + "\n"
        + SLACK_ENV_EXAMPLE.read_text(encoding="utf-8")
        + "\nOPENSEARCH_PASSWORD=render-only\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            *compose_command,
            "--env-file",
            str(layered_env),
            "-f",
            str(CORE_COMPOSE),
            "-f",
            str(SLACK_COMPOSE),
            "config",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    rendered = yaml.safe_load(result.stdout)
    assert {"slack-kafka-init", "slack-register-schema"} <= set(rendered["services"])
    assert rendered["services"]["docpipe"]["environment"]["KAFKA_INPUT_TOPIC"] == "docpipe.input"
