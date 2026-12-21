"""Tasks 6.1 and 6.10: the Slack services Compose layer, its Dockerfile targets, and the registration one-shot wiring.

The static checks need no container engine. They prove the layer is wired the way the runbook says: only the bridge
sees the app-level token, every service has an explicit environment list whose names the service really reads, the
router waits for the mapping registration, and every mounted file and build target exists. Starting the stack is
covered by the container tests in ``tests/e2e``.
"""

import re
import shlex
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

SERVICES_COMPOSE = SLACK_DIR / "docker-compose.slack-services.yml"
DOCKERFILE = SLACK_DIR / "Dockerfile"
CORE_DIR = CORE_COMPOSE.parent
ENV = compose_env(CORE_ENV_EXAMPLE, SLACK_ENV_EXAMPLE)
SLACK_SERVICES = ("slack-bridge", "slack-router", "slack-answerer", "slack-replay-consumer")
# Variables a Slack service reads from docpipe (the answerer reuses docpipe embeddings, LLM providers and storage paths).
DOCPIPE_VARIABLES = {
    "DOCPIPE_DATA_PATH",
    "HF_HOME",
    "OLLAMA_HOST",
    "WATSONX_API_KEY",
    "WATSONX_CONTAINER_ID",
    "WATSONX_API_BASE_URL",
    "WATSONX_CONTAINER_KIND",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
}
SETTINGS_FILES = {
    "slack-bridge": ["bridge/slack_bridge/settings.py"],
    "slack-router": ["router/slack_router/settings.py"],
    "slack-answerer": ["answerer/slack_answerer/settings.py", "answerer/slack_answerer/migrate.py"],
    "slack-answerer-migrate": ["answerer/slack_answerer/migrate.py"],
    "slack-replay-consumer": ["replay/slack_replay/settings.py"],
}


def _load(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded


@pytest.fixture(scope="module")
def layer() -> dict[str, Any]:
    return _load(SERVICES_COMPOSE)


@pytest.fixture(scope="module")
def merged(layer: dict[str, Any]) -> dict[str, Any]:
    merged_stack: dict[str, Any] = merge_compose(
        base=merge_compose(base=_load(CORE_COMPOSE), overlay=_load(SLACK_COMPOSE)),
        overlay=layer,
    )
    return merged_stack


def _read_names(*relative_paths: str) -> set[str]:
    """Return every upper-case string literal in the given source files (the environment variables they may read)."""
    names: set[str] = set()
    for relative in ("common/slack_common/settings.py", *relative_paths):
        text = (SLACK_DIR / relative).read_text(encoding="utf-8")
        names.update(re.findall(r'"([A-Z][A-Z0-9_]{2,})"', text))
    return names


def test_documented_command_layers_three_existing_files() -> None:
    header = SERVICES_COMPOSE.read_text(encoding="utf-8").split("\n\n", 1)[0].replace("#", " ").replace("\\\n", " ")
    arguments = shlex.split(header.split("docker compose", 1)[1])
    files = [arguments[index + 1] for index, argument in enumerate(arguments) if argument == "-f"]
    assert files == [
        "deployments/docker/event-streaming/docker-compose.yml",
        "services/slack/docker-compose.slack.yml",
        "services/slack/docker-compose.slack-services.yml",
    ]
    assert all((REPO_ROOT / file).is_file() for file in files)


def test_layer_adds_the_services_milvus_postgres_and_the_registration_step(layer: dict[str, Any]) -> None:
    assert set(layer["services"]) >= {
        *SLACK_SERVICES,
        "slack-answerer-migrate",
        "slack-register-mappings",
        "milvus",
        "slack-postgres",
        "docpipe",
    }


def test_layer_does_not_replace_a_core_or_overlay_service(layer: dict[str, Any]) -> None:
    core_and_overlay = set(_load(CORE_COMPOSE)["services"]) | set(_load(SLACK_COMPOSE)["services"])
    assert set(layer["services"]) & core_and_overlay == {"docpipe"}
    assert set(layer["services"]["docpipe"]) == {"image", "environment", "depends_on"}


def test_only_the_bridge_receives_the_app_token(merged: dict[str, Any]) -> None:
    holders = [name for name, service in merged["services"].items() if "SLACK_APP_TOKEN" in yaml.safe_dump(service)]
    assert holders == ["slack-bridge"]
    assert "SLACK_APP_TOKEN" in merged["services"]["slack-bridge"]["environment"]


def test_no_service_uses_an_env_file_or_inherits_the_host_environment(merged: dict[str, Any]) -> None:
    for name in (*SLACK_SERVICES, "slack-answerer-migrate", "slack-register-mappings", "milvus", "slack-postgres"):
        service = merged["services"][name]
        assert "env_file" not in service, name
        assert isinstance(service["environment"], dict), name
        assert all(value not in ("", None) for value in service["environment"].values()), name


def test_the_bot_token_never_reaches_the_bridge(merged: dict[str, Any]) -> None:
    assert "SLACK_BOT_TOKEN" not in merged["services"]["slack-bridge"]["environment"]


def test_answerer_and_register_mappings_wire_api_token_llm_credentials_and_non_root_user(
    layer: dict[str, Any],
) -> None:
    answerer_env = layer["services"]["slack-answerer"]["environment"]
    for name in (
        "DOCPIPE_API_TOKEN",
        "WATSONX_API_KEY",
        "WATSONX_CONTAINER_ID",
        "WATSONX_API_BASE_URL",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
    ):
        assert name in answerer_env, name

    reg_service = layer["services"]["slack-register-mappings"]
    assert "DOCPIPE_API_TOKEN" in reg_service["environment"]
    assert reg_service.get("user") not in (None, "", "0", "root", "0:0")

    dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
    answerer_section = dockerfile_text.split("FROM ${DOCPIPE_BASE_IMAGE} AS answerer", 1)[1]
    assert "SLACK_HEALTH_PORT" in answerer_section.split("HEALTHCHECK", 1)[1]


def test_ingest_worker_gets_the_bot_token_under_the_name_the_flow_uses(merged: dict[str, Any]) -> None:
    flow = (REPO_ROOT / "sample_flows" / "use_cases" / "slack_rag_kafka_milvus.json").read_text(encoding="utf-8")
    assert "${SLACK_TOKEN}" in flow
    environment = merged["services"]["docpipe"]["environment"]
    assert environment["SLACK_TOKEN"].startswith("${SLACK_BOT_TOKEN")
    assert "xapp" not in yaml.safe_dump(environment)


@pytest.mark.parametrize("name", [*SLACK_SERVICES, "slack-answerer-migrate"])
def test_every_environment_name_is_read_by_the_service(layer: dict[str, Any], name: str) -> None:
    allowed = _read_names(*SETTINGS_FILES[name]) | DOCPIPE_VARIABLES
    unknown = set(layer["services"][name]["environment"]) - allowed
    assert not unknown, f"{name} sets variables its code never reads: {sorted(unknown)}"


@pytest.mark.parametrize("name", [*SLACK_SERVICES, "slack-answerer-migrate"])
def test_group_ids_and_topics_are_not_overridden_in_compose(layer: dict[str, Any], name: str) -> None:
    environment = layer["services"][name]["environment"]
    assert not [variable for variable in environment if variable.endswith("_GROUP_ID")]
    assert "SLACK_QUESTIONS_TOPIC" not in environment


@pytest.mark.parametrize("name", [*SLACK_SERVICES, "slack-answerer-migrate"])
def test_build_targets_exist_in_the_dockerfile(layer: dict[str, Any], name: str) -> None:
    build = layer["services"][name]["build"]
    context = (CORE_DIR / build["context"]).resolve()
    assert context == SLACK_DIR
    assert (context / build["dockerfile"]).is_file()
    stages = re.findall(r"^FROM\s+\S+\s+AS\s+(\S+)", DOCKERFILE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    assert build["target"] in stages


def test_only_the_answerer_image_starts_from_the_docpipe_image() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    base_of = {stage: base for base, stage in re.findall(r"^FROM\s+(\S+)\s+AS\s+(\S+)", text, flags=re.MULTILINE)}
    assert base_of["answerer"] == "${DOCPIPE_BASE_IMAGE}"
    assert base_of["bridge"] == base_of["router"] == base_of["replay"] == "slack-base"
    assert base_of["slack-base"] == "${PYTHON_IMAGE}"
    # Outside the answerer-site and answerer stages no instruction mentions docpipe or the answerer extra.
    light = text.split("# Install the Slack packages and slack-sdk beside the docpipe packages", 1)[0]
    instructions = [line for line in light.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert not [line for line in instructions if not line.startswith("ARG") and "docpipe" in line.lower()]
    assert not [line for line in instructions if "--extra" in line]


def test_the_answerer_image_tag_matches_the_base_image_of_the_core_service(layer: dict[str, Any]) -> None:
    base = layer["services"]["docpipe"]["image"]
    assert layer["services"]["slack-answerer"]["build"]["args"]["DOCPIPE_BASE_IMAGE"] == base
    assert layer["services"]["slack-answerer-migrate"]["build"]["args"]["DOCPIPE_BASE_IMAGE"] == base


def test_router_starts_only_after_both_mappings_are_registered(merged: dict[str, Any]) -> None:
    depends = merged["services"]["slack-router"]["depends_on"]
    assert depends["slack-register-mappings"]["condition"] == "service_completed_successfully"
    assert depends["slack-register-schema"]["condition"] == "service_completed_successfully"


def test_registration_waits_for_the_api_and_runs_the_script(merged: dict[str, Any]) -> None:
    service = merged["services"]["slack-register-mappings"]
    assert service["depends_on"]["docpipe"]["condition"] == "service_started"
    assert service["command"] == ["python", "/app/register_mappings.py"]
    environment = {key: interpolate(text=str(value), env=ENV) for key, value in service["environment"].items()}
    assert environment["DOCPIPE_API_URL"] == "http://docpipe:8080"
    assert environment["SLACK_MILVUS_URI"] == "http://milvus:19530"
    assert int(environment["SLACK_REGISTER_WAIT_SECONDS"]) >= 60


def test_registration_mounts_resolve_to_the_script_and_both_sample_flows(merged: dict[str, Any]) -> None:
    mounts = {
        volume.split(":")[1]: (CORE_DIR / volume.split(":")[0]).resolve()
        for volume in merged["services"]["slack-register-mappings"]["volumes"]
    }
    assert mounts["/app/register_mappings.py"] == SLACK_DIR / "scripts" / "register_mappings.py"
    assert mounts["/app/register_mappings.py"].is_file()
    assert (mounts["/app/flows"] / "slack_rag_kafka_milvus.json").is_file()
    assert (mounts["/app/flows"] / "slack_delete_milvus.json").is_file()


def test_the_service_that_creates_a_mapping_is_not_the_one_that_needs_it_first(merged: dict[str, Any]) -> None:
    # The ingest worker (docpipe) must not wait for the registration, which in turn waits for it: no dependency cycle.
    assert "slack-register-mappings" not in merged["services"]["docpipe"]["depends_on"]


def test_the_answerer_waits_for_its_table_and_milvus(merged: dict[str, Any]) -> None:
    depends = merged["services"]["slack-answerer"]["depends_on"]
    assert depends["slack-answerer-migrate"]["condition"] == "service_completed_successfully"
    assert depends["milvus"]["condition"] == "service_healthy"
    assert (
        merged["services"]["slack-answerer-migrate"]["depends_on"]["slack-postgres"]["condition"] == "service_healthy"
    )


def test_the_ingest_worker_waits_for_milvus_and_keeps_its_core_dependencies(merged: dict[str, Any]) -> None:
    depends = merged["services"]["docpipe"]["depends_on"]
    assert depends["milvus"]["condition"] == "service_healthy"
    assert {"schema-registry-init", "slack-kafka-init", "slack-register-schema"} <= set(depends)


def test_replay_is_opt_in(layer: dict[str, Any]) -> None:
    assert layer["services"]["slack-replay-consumer"]["profiles"] == ["replay"]
    for name in ("slack-bridge", "slack-router", "slack-answerer"):
        assert "profiles" not in layer["services"][name]


def test_stateful_services_have_health_checks_and_named_volumes(layer: dict[str, Any]) -> None:
    for name in ("milvus", "slack-postgres"):
        assert "healthcheck" in layer["services"][name], name
    assert set(layer["volumes"]) == {"milvus-data", "slack-postgres-data"}


def test_milvus_embedded_etcd_config_is_mounted_from_an_existing_file(layer: dict[str, Any]) -> None:
    mounts = [volume for volume in layer["services"]["milvus"]["volumes"] if volume.endswith("embedEtcd.yaml:ro")]
    assert len(mounts) == 1
    assert (CORE_DIR / mounts[0].split(":")[0]).resolve().is_file()


def test_milvus_runs_in_standalone_deploy_mode_so_embedded_etcd_is_allowed(layer: dict[str, Any]) -> None:
    # Without DEPLOY_MODE the image panics with "embedded etcd can not be used under distributed mode".
    environment = layer["services"]["milvus"]["environment"]
    assert environment["ETCD_USE_EMBED"] == "true"
    assert environment["DEPLOY_MODE"] == "STANDALONE"


def test_published_ports_bind_to_loopback_only(layer: dict[str, Any]) -> None:
    for name, service in layer["services"].items():
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), (name, port)


def test_health_ports_match_the_service_defaults(layer: dict[str, Any]) -> None:
    expected = {
        "slack-bridge": (8085, 8081),
        "slack-router": (8082, 8082),
        "slack-answerer": (8083, 8083),
        "slack-replay-consumer": (8084, 8084),
    }
    dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
    for name, (host_port, container_port) in expected.items():
        assert layer["services"][name]["ports"] == [f"127.0.0.1:{host_port}:{container_port}"]
        assert f"EXPOSE {container_port}" in dockerfile_text


def test_no_published_host_port_collides_across_merged_stack(merged: dict[str, Any]) -> None:
    seen: dict[str, str] = {}
    for name, service in merged["services"].items():
        for mapping in service.get("ports", []):
            parts = str(mapping).split(":")
            host_binding = ":".join(parts[:-1]) if len(parts) >= 2 else parts[0]
            assert host_binding not in seen, f"{name} and {seen[host_binding]} both publish {host_binding}"
            seen[host_binding] = name


def test_env_example_documents_every_variable_the_layer_requires() -> None:
    text = SERVICES_COMPOSE.read_text(encoding="utf-8")
    required = set(re.findall(r"\$\{([A-Z_]+):\?", text))
    documented = SLACK_ENV_EXAMPLE.read_text(encoding="utf-8") + CORE_ENV_EXAMPLE.read_text(encoding="utf-8")
    for variable in required:
        assert variable in documented, variable
    assert not re.search(r"xapp-[A-Za-z0-9]|xoxb-[A-Za-z0-9]", documented)


def test_layered_stack_with_the_services_renders_with_compose(tmp_path: Path) -> None:
    from .test_compose_overlay import _compose_command

    compose = _compose_command()
    if compose is None:
        pytest.skip("no compose CLI available")
    import subprocess

    layered_env = tmp_path / "layered.env"
    layered_env.write_text(
        CORE_ENV_EXAMPLE.read_text(encoding="utf-8")
        + "\n"
        + SLACK_ENV_EXAMPLE.read_text(encoding="utf-8")
        + "\nOPENSEARCH_PASSWORD=render-only\nSLACK_POSTGRES_PASSWORD=render-only\nSLACK_BOT_TOKEN=render-only\nSLACK_APP_TOKEN=render-only\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            *compose,
            "--env-file",
            str(layered_env),
            "-f",
            str(CORE_COMPOSE),
            "-f",
            str(SLACK_COMPOSE),
            "-f",
            str(SERVICES_COMPOSE),
            "config",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    rendered = yaml.safe_load(result.stdout)
    assert {"slack-bridge", "slack-router", "slack-answerer", "milvus", "slack-register-mappings"} <= set(
        rendered["services"]
    )
