# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Guards for cross-package conventions: shared topic defaults and the AGENTS.md style rules the review flagged."""

import ast
import tomllib
from pathlib import Path

import pytest

from slack_answerer.settings import AnswererSettings
from slack_replay.settings import ReplaySettings
from slack_router.settings import RouterSettings

ROOT = Path(__file__).resolve().parents[1]
ENV = {
    "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
    "SLACK_BOT_TOKEN": "xoxb-fake",
    "SCHEMA_REGISTRY_URL": "http://schema-registry:8081",
}


def test_the_router_and_the_replay_consumer_default_to_the_same_input_topic() -> None:
    router = RouterSettings.from_environment(env=ENV)
    replay = ReplaySettings.from_environment(env=ENV)

    assert router.input_topic == replay.input_topic == "docpipe-input"
    assert replay.dlq_topic == f"{router.input_topic}.dlq"
    assert AnswererSettings.from_environment(env=ENV).questions_topic == "slack.questions"


def _function(*, path: str, qualified_name: str) -> ast.FunctionDef:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    scopes: list[ast.AST] = [tree]
    for part in qualified_name.split("."):
        found = next(
            node
            for scope in scopes
            for node in ast.iter_child_nodes(scope)
            if isinstance(node, ast.FunctionDef | ast.ClassDef) and node.name == part
        )
        scopes = [found]
    function = scopes[0]
    assert isinstance(function, ast.FunctionDef)
    return function


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("router/slack_router/cli.py", "build_lag"),
        ("replay/slack_replay/cli.py", "build_lag"),
        ("answerer/slack_answerer/cli.py", "build_lag"),
        ("answerer/slack_answerer/application/embedding_cache.py", "EmbeddingClientCache._default_adapter_factory"),
    ],
)
def test_functions_with_two_or_more_parameters_are_keyword_only(path: str, name: str) -> None:
    function = _function(path=path, qualified_name=name)

    assert [arg.arg for arg in function.args.args if arg.arg not in {"self", "cls"}] == []
    assert len(function.args.kwonlyargs) >= 2


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("router/slack_router/service.py", "RouterService._team_id"),
        ("router/slack_router/service.py", "RouterService._on_assign"),
        ("router/slack_router/service.py", "RouterService._on_lost"),
        ("answerer/slack_answerer/application/prompt_builder.py", "PromptBudgetBuilder._render"),
    ],
)
def test_helpers_that_do_not_read_self_are_static_methods(path: str, name: str) -> None:
    function = _function(path=path, qualified_name=name)

    assert [decorator.id for decorator in function.decorator_list if isinstance(decorator, ast.Name)] == [
        "staticmethod"
    ]
    assert "self" not in {arg.arg for arg in function.args.args}


def test_bridge_state_declares_properties_before_its_public_instance_methods() -> None:
    tree = ast.parse((ROOT / "bridge/slack_bridge/state.py").read_text(encoding="utf-8"))
    state = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "BridgeState")
    methods = [node for node in state.body if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")]
    is_property = [any(isinstance(d, ast.Name) and d.id == "property" for d in node.decorator_list) for node in methods]

    assert any(is_property)
    last_property = max(index for index, flag in enumerate(is_property) if flag)
    assert not any(is_property[last_property + 1 :])
    assert is_property[: last_property + 1] == [True] * (last_property + 1)


def test_the_confluent_json_extra_is_a_runtime_dependency_of_the_slack_images() -> None:
    # The wheelhouse installs only non-dev dependencies. confluent_kafka's JSON serializer imports jsonschema, which the
    # [schemaregistry] extra does not install, so the router container failed with ModuleNotFoundError until [json] was added.
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    confluent = next(entry for entry in project["project"]["dependencies"] if entry.startswith("confluent-kafka"))
    extras = confluent.split("[", 1)[1].split("]", 1)[0].split(",")

    assert {"schemaregistry", "json"} <= set(extras)
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    package = next(entry for entry in lock["package"] if entry["name"] == "slack-kafka-services")
    kafka = next(entry for entry in package["dependencies"] if entry["name"] == "confluent-kafka")
    assert "json" in kafka["extra"]
