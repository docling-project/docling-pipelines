# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The docpipe side of the end-to-end harness: the real REST API, the real dispatcher and the real Kafka listener.

The harness serves the real docpipe FastAPI app over HTTP with filesystem storage, registers the two Slack flows and
their ``slack.ingest`` and ``slack.delete`` event mappings through ``scripts/register_mappings.py`` exactly as the
Compose one-shot does, and runs the core ``KafkaEventListener`` in this process against the Kafka and Schema Registry
containers. Only the Slack HTTP endpoint is replaced (by ``FakeSlack``), through the adapter's base-URL constant.

This module imports docpipe, so it belongs to the test harness only and is never imported by a service.
"""

import importlib
import importlib.util
import json
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

SLACK_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = SLACK_DIR.parents[1]
SAMPLE_FLOWS = REPO_ROOT / "sample_flows" / "use_cases"
REGISTER_SCRIPT = SLACK_DIR / "scripts" / "register_mappings.py"
SLACK_ADAPTER_MODULE = "docpipe.core.operators.ingest.adapters.outbound.sources.slack.adapter"
FAKE_BOT_TOKEN = "e2e-" + "token"  # not a Slack token shape; the fake accepts anything  # pragma: allowlist secret


def load_register_script() -> ModuleType:
    """Import ``scripts/register_mappings.py`` (it is a script, not a package module)."""
    spec = importlib.util.spec_from_file_location("register_mappings", REGISTER_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class DocpipeApiHandle:
    """The running API: its URL, the flow repository saved flows are read from, and the Milvus Lite file."""

    url: str
    flow_repository: Any
    milvus_uri: str


@contextmanager
def docpipe_api(*, workdir: Path, slack_base_url: str) -> Iterator[DocpipeApiHandle]:
    """Serve the docpipe API, register the Slack flows and mappings, and point the Slack adapter at the fake.

    Process-wide state is changed for the duration (environment, adapter base URL, adapter caches) and restored on exit.
    """
    import uvicorn

    dependencies = importlib.import_module("docpipe.api.dependencies")
    app = importlib.import_module("docpipe.api.main").app
    repository_class = importlib.import_module(
        "docpipe.core.assets.common.adapters.repositories.local_asset_repository"
    ).LocalAssetRepository
    flow_class = importlib.import_module("docpipe.core.assets.flows.domain.models.flow").Flow
    config_loader = importlib.import_module("docpipe.utils.infrastructure.config_utils").DocpipeConfigLoader
    adapter_module: Any = importlib.import_module(SLACK_ADAPTER_MODULE)

    (workdir / "milvus").mkdir(parents=True, exist_ok=True)
    milvus_uri = str(workdir / "milvus" / "slack_rag.db")
    flow_repository = repository_class(asset_type=flow_class, storage_path=str(workdir / "flows"))
    config_path = workdir / "docling-pipelines-config.yaml"
    config_path.write_text(
        json.dumps({"global_storage": {"type": "filesystem", "config": {"base_dir": str(workdir / "event-mappings")}}}),
        encoding="utf-8",
    )
    saved_env = {name: os.environ.get(name) for name in ("DOCPIPE_CONFIG_PATH", "DOCPIPE_AUTH_ENABLED", "SLACK_TOKEN")}
    os.environ["DOCPIPE_CONFIG_PATH"] = str(config_path)
    os.environ["DOCPIPE_AUTH_ENABLED"] = "false"
    os.environ["SLACK_TOKEN"] = FAKE_BOT_TOKEN
    saved_base_url = adapter_module.SLACK_API_BASE_URL
    adapter_module.SLACK_API_BASE_URL = slack_base_url
    adapter_module.SlackSourceAdapter._clear_all_caches()
    config_loader.reset()
    dependencies.get_event_mapping_service.cache_clear()
    app.dependency_overrides[dependencies.get_flow_repository] = lambda: flow_repository

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, name="docpipe-api", daemon=True)
    thread.start()
    deadline = time.monotonic() + 60
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "the docpipe API did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    try:
        register = load_register_script()
        register.register(
            api=register.DocpipeApi(base_url=url, timeout=60.0), flows_dir=SAMPLE_FLOWS, milvus_uri=milvus_uri
        )
        yield DocpipeApiHandle(url=url, flow_repository=flow_repository, milvus_uri=milvus_uri)
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        app.dependency_overrides.pop(dependencies.get_flow_repository, None)
        dependencies.get_event_mapping_service.cache_clear()
        config_loader.reset()
        adapter_module.SLACK_API_BASE_URL = saved_base_url
        adapter_module.SlackSourceAdapter._clear_all_caches()
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def build_dispatcher(*, handle: DocpipeApiHandle) -> Any:
    """Create the core dispatcher over the saved flows, the stored mappings and the real streaming orchestrator."""
    flow_service = importlib.import_module("docpipe.core.assets.flows.application.services").FlowService
    dispatch = importlib.import_module("docpipe.core.event_streaming.dispatch_service").EventDispatchService
    factory = importlib.import_module("docpipe.core.event_streaming.factory").EventStreamingFactory
    orchestrator = importlib.import_module(
        "docpipe.core.orchestration.streaming.streaming_orchestrator"
    ).StreamingOrchestrator
    return dispatch(
        mapping_service=factory.create_event_mapping_service(),
        flow_service=flow_service(repository=handle.flow_repository),
        orchestrator=orchestrator(),
    )


def build_listener(
    *, dispatcher: Any, bootstrap: str, registry_url: str, topic: str, group_id: str, dlq_topic: str
) -> Any:
    """Create the core Kafka listener (not started) for the input topic, with its dead-letter topic."""
    listener_class = importlib.import_module("docpipe.core.event_streaming.kafka_listener").KafkaEventListener
    return listener_class(
        dispatch_service=dispatcher,
        bootstrap_servers=bootstrap,
        topic=topic,
        group_id=group_id,
        schema_registry_url=registry_url,
        dlq_topic=dlq_topic,
    )
