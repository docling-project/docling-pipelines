# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 3.5: the Kafka ACL definition file matches the spec's access table."""

import importlib.util
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from .conftest import ACL_FILE, APPLY_ACLS_SCRIPT

ENV = {"KAFKA_INPUT_TOPIC": "docpipe.input", "KAFKA_GROUP_ID": "docpipe-event-consumer"}

# The access table from the spec ("Least-privilege service access"), as (read topics, write topics).
ACCESS_TABLE: dict[str, tuple[set[str], set[str]]] = {
    "User:slack-bridge": (set(), {"slack.raw"}),
    "User:slack-router": ({"slack.raw"}, {"docpipe.input", "slack.questions"}),
    "User:docpipe-ingest-worker": ({"docpipe.input"}, {"docpipe.input.dlq"}),
    "User:slack-answerer": ({"slack.questions"}, {"slack.questions.dlq"}),
    "User:slack-replay-consumer": ({"docpipe.input.dlq", "docpipe.input"}, {"docpipe.input"}),
}
GROUPS = {
    "User:slack-router": "slack-router",
    "User:docpipe-ingest-worker": "docpipe-event-consumer",
    "User:slack-answerer": "slack-answerer",
    "User:slack-replay-consumer": "slack-replay-consumer",
}


@pytest.fixture(scope="module")
def apply_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("apply_kafka_acls", APPLY_ACLS_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["apply_kafka_acls"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def acls(apply_module: ModuleType) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = apply_module.load_acls(acl_file=ACL_FILE, environ=ENV)
    return loaded


def _grants(acls: list[dict[str, Any]], resource_type: str) -> dict[str, dict[str, set[str]]]:
    """Map principal -> operation -> resource names for one resource type."""
    grants: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for acl in acls:
        if acl["resource_type"] == resource_type:
            for operation in acl["operations"]:
                grants[acl["principal"]][operation].add(acl["resource_name"])
    return grants


def test_exactly_the_five_service_principals_are_defined(acls: list[dict[str, Any]]) -> None:
    assert {acl["principal"] for acl in acls} == set(ACCESS_TABLE)


def test_topic_read_and_write_match_the_access_table(acls: list[dict[str, Any]]) -> None:
    topics = _grants(acls, "Topic")
    for principal, (reads, writes) in ACCESS_TABLE.items():
        assert topics[principal].get("Read", set()) == reads, principal
        assert topics[principal].get("Write", set()) == writes, principal


def test_topic_describe_is_limited_to_topics_the_principal_uses(acls: list[dict[str, Any]]) -> None:
    topics = _grants(acls, "Topic")
    for principal, (reads, writes) in ACCESS_TABLE.items():
        assert topics[principal]["Describe"] == reads | writes, principal


def test_consumers_read_only_their_own_group(acls: list[dict[str, Any]]) -> None:
    groups = _grants(acls, "Group")
    assert {principal: ops["Read"] for principal, ops in groups.items()} == {
        principal: {group} for principal, group in GROUPS.items()
    }
    assert all(set(ops) == {"Read"} for ops in groups.values())
    assert "User:slack-bridge" not in groups


def test_replay_consumer_reads_the_dead_letter_and_input_topics_but_not_the_raw_topic(
    acls: list[dict[str, Any]],
) -> None:
    reads = _grants(acls, "Topic")["User:slack-replay-consumer"]["Read"]
    assert {"docpipe.input.dlq", "docpipe.input"} <= reads
    assert "slack.raw" not in reads


def test_no_broad_grants(acls: list[dict[str, Any]]) -> None:
    allowed_operations = {"Read", "Write", "Describe"}
    for acl in acls:
        assert set(acl["operations"]) <= allowed_operations, acl
        assert acl["resource_type"] in {"Topic", "Group"}
        assert "*" not in acl["resource_name"]
        assert "$" not in acl["resource_name"]


def test_file_documents_that_it_is_not_enforced_locally() -> None:
    header = ACL_FILE.read_text(encoding="utf-8").split("version:", 1)[0]
    assert "NOT ENFORCED" in header
    assert "local Compose broker" in header


def test_file_is_valid_yaml_with_placeholders_for_the_topic_names() -> None:
    document = yaml.safe_load(ACL_FILE.read_text(encoding="utf-8"))
    assert document["version"] == 1
    names = {acl["resource_name"] for acl in document["acls"]}
    assert "${KAFKA_INPUT_TOPIC}" in names
    assert "${KAFKA_INPUT_TOPIC}.dlq" in names


def test_custom_input_topic_flows_through_every_entry(apply_module: ModuleType) -> None:
    custom = apply_module.load_acls(
        acl_file=ACL_FILE, environ={"KAFKA_INPUT_TOPIC": "my.topic", "KAFKA_GROUP_ID": "my-group"}
    )
    names = {acl["resource_name"] for acl in custom}
    assert {"my.topic", "my.topic.dlq", "my-group"} <= names
    assert not [name for name in names if "docpipe" in name]


def test_missing_variable_is_an_error(apply_module: ModuleType) -> None:
    with pytest.raises(KeyError, match="KAFKA_GROUP_ID"):
        apply_module.load_acls(acl_file=ACL_FILE, environ={"KAFKA_INPUT_TOPIC": "x"})


def test_build_commands_render_kafka_acls_arguments(apply_module: ModuleType, acls: list[dict[str, Any]]) -> None:
    commands = apply_module.build_commands(
        acls=acls[:1], bootstrap_server="broker:9092", command_config="admin.properties", kafka_acls="kafka-acls.sh"
    )
    assert commands == [
        [
            "kafka-acls.sh",
            "--bootstrap-server",
            "broker:9092",
            "--command-config",
            "admin.properties",
            "--add",
            "--allow-principal",
            "User:slack-bridge",
            "--operation",
            "Write",
            "--operation",
            "Describe",
            "--topic",
            "slack.raw",
        ]
    ]


def test_dry_run_prints_one_command_per_entry(tmp_path: Path, acls: list[dict[str, Any]]) -> None:
    result = subprocess.run(
        [sys.executable, str(APPLY_ACLS_SCRIPT), "--bootstrap-server", "broker:9092", "--dry-run"],
        capture_output=True,
        text=True,
        env={**ENV, "PATH": ""},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == len(acls)
    assert all(line.startswith("kafka-acls.sh --bootstrap-server broker:9092 --add") for line in lines)


def test_apply_runs_the_given_tool_for_every_entry(tmp_path: Path, acls: list[dict[str, Any]]) -> None:
    log = tmp_path / "calls.log"
    tool = tmp_path / "fake-kafka-acls.sh"
    tool.write_text(f'#!/bin/sh\necho "$@" >> {log}\n', encoding="utf-8")
    tool.chmod(0o755)
    result = subprocess.run(
        [sys.executable, str(APPLY_ACLS_SCRIPT), "--bootstrap-server", "b:1", "--kafka-acls", str(tool)],
        capture_output=True,
        text=True,
        env=ENV,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert len(log.read_text(encoding="utf-8").splitlines()) == len(acls)
