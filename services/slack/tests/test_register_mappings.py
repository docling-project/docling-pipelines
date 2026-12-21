"""Task 6.10: the one-shot that saves both Slack flows and registers the ``slack.ingest`` and ``slack.delete`` keys.

Two layers of evidence: a stdlib fake of the flow and event-mapping API covers the edge cases (races, a conflicting
mapping, authentication), and the real docpipe FastAPI app served over HTTP proves a fresh stack resolves both keys,
a second run adds nothing, and the ingest worker's dispatcher runs the right flow for each key.
"""

import importlib.util
import json
import sys
import threading
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

SLACK_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SLACK_DIR.parents[1]
SAMPLE_FLOWS = REPO_ROOT / "sample_flows" / "use_cases"
SCRIPT = SLACK_DIR / "scripts" / "register_mappings.py"
TOKEN = "docpipe-token-" + "0123456789"  # pragma: allowlist secret


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("register_mappings", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rm = _load_script()


class FakeDocpipe:
    """In-memory flows and mappings behind the same HTTP routes the real API exposes."""

    def __init__(self) -> None:
        self.flows: dict[str, dict[str, Any]] = {}
        self.mappings: dict[str, str] = {}
        self.requests: list[tuple[str, str]] = []
        self.auth_headers: list[str | None] = []
        self.health_failures = 0
        self.create_flow_conflict_once = False
        self.create_mapping_conflict_once = False
        self.status_override: dict[tuple[str, str], int] = {}

    def handle(self, *, method: str, path: str, auth: str | None, body: Any) -> tuple[int, Any]:
        self.requests.append((method, path))
        self.auth_headers.append(auth)
        parts = urlsplit(path)
        override = self.status_override.get((method, parts.path))
        if override is not None:
            return override, {"errors": []}
        if parts.path == "/health":
            if self.health_failures > 0:
                self.health_failures -= 1
                return 503, None
            return 200, {"status": "ok"}
        if parts.path == "/api/v1/flows" and method == "GET":
            return self._list_flows(query=parse_qs(parts.query))
        if parts.path == "/api/v1/flows" and method == "POST":
            return self._create_flow(body=body)
        if parts.path == "/api/v1/event_mappings" and method == "GET":
            return 200, [{"key": key, "flow_id": flow_id} for key, flow_id in self.mappings.items()]
        if parts.path == "/api/v1/event_mappings" and method == "POST":
            return self._create_mapping(body=body)
        return 404, None

    def _list_flows(self, *, query: dict[str, list[str]]) -> tuple[int, Any]:
        name = query.get("name", [""])[0]
        offset = int(query.get("offset", ["0"])[0])
        limit = int(query.get("limit", ["100"])[0])
        matching = [flow for flow in self.flows.values() if name in flow["flow_name"]]
        return 200, {"flows": matching[offset : offset + limit], "total_count": len(matching), "offset": offset}

    def _create_flow(self, *, body: dict[str, Any]) -> tuple[int, Any]:
        if self.create_flow_conflict_once:
            self.create_flow_conflict_once = False
            winner = str(uuid.uuid4())
            self.flows[winner] = {"flow_id": winner, "flow_name": body["flow_name"]}
            return 409, {"errors": []}
        if any(flow["flow_name"] == body["flow_name"] for flow in self.flows.values()):
            return 409, {"errors": []}
        flow_id = str(uuid.uuid4())
        self.flows[flow_id] = {"flow_id": flow_id, "flow_name": body["flow_name"], "definition": body}
        return 201, {"flow_id": flow_id, "flow_name": body["flow_name"]}

    def _create_mapping(self, *, body: dict[str, Any]) -> tuple[int, Any]:
        if self.create_mapping_conflict_once:
            self.create_mapping_conflict_once = False
            self.mappings[body["key"]] = body["flow_id"]
            return 409, {"errors": []}
        if body["key"] in self.mappings:
            return 409, {"errors": []}
        self.mappings[body["key"]] = body["flow_id"]
        return 201, body


@pytest.fixture
def fake_api() -> Iterator[tuple[FakeDocpipe, str]]:
    state = FakeDocpipe()

    class Handler(BaseHTTPRequestHandler):
        def _serve(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length)) if length else None
            status, payload = state.handle(
                method=self.command, path=self.path, auth=self.headers.get("Authorization"), body=body
            )
            raw = b"" if payload is None else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = _serve  # noqa: N815
        do_POST = _serve  # noqa: N815

        def log_message(self, format: str, *args: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _api(url: str, *, token: str = "") -> Any:
    return rm.DocpipeApi(base_url=url, token=token, timeout=5.0)


def test_fresh_run_saves_both_flows_and_registers_both_keys(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api

    lines = rm.register(api=_api(url), flows_dir=SAMPLE_FLOWS)

    assert sorted(state.mappings) == ["slack.delete", "slack.ingest"]
    names = {flow["flow_name"] for flow in state.flows.values()}
    assert names == {"slack-rag-kafka-milvus", "slack-delete-milvus"}
    assert all("created" in line for line in lines)
    ingest_id = state.mappings["slack.ingest"]
    assert state.flows[ingest_id]["flow_name"] == "slack-rag-kafka-milvus"
    assert state.flows[state.mappings["slack.delete"]]["flow_name"] == "slack-delete-milvus"


def test_second_run_creates_nothing(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    rm.register(api=_api(url), flows_dir=SAMPLE_FLOWS)
    before = (dict(state.flows), dict(state.mappings))
    state.requests.clear()

    lines = rm.register(api=_api(url), flows_dir=SAMPLE_FLOWS)

    assert (state.flows, state.mappings) == before
    assert not [request for request in state.requests if request[0] == "POST"]
    assert all("exists" in line and "created" not in line for line in lines)


def test_a_lost_flow_create_race_reuses_the_winning_flow(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    state.create_flow_conflict_once = True

    flow_id, created = rm.ensure_flow(api=_api(url), definition={"flow_name": "slack-delete-milvus", "flow": []})

    assert created is False
    assert list(state.flows) == [flow_id]


def test_a_lost_mapping_create_race_to_the_same_flow_is_not_an_error(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    flow_id = str(uuid.uuid4())
    state.create_mapping_conflict_once = True

    created = rm.ensure_mapping(api=_api(url), key="slack.ingest", flow_id=flow_id)

    assert created is False
    assert state.mappings == {"slack.ingest": flow_id}


def test_a_mapping_to_a_different_flow_fails_without_overwriting(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    state.mappings["slack.ingest"] = "11111111-1111-1111-1111-111111111111"

    with pytest.raises(rm.RegistrationError, match=r"slack\.ingest.*already points at flow 11111111"):
        rm.ensure_mapping(api=_api(url), key="slack.ingest", flow_id="22222222-2222-2222-2222-222222222222")

    assert state.mappings["slack.ingest"] == "11111111-1111-1111-1111-111111111111"


def test_a_mapping_key_matches_case_insensitively(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    state.mappings["Slack.Ingest"] = "flow-1"

    assert rm.find_mapping_flow_id(api=_api(url), key="slack.ingest") == "flow-1"


def test_flow_lookup_pages_through_every_result(
    fake_api: tuple[FakeDocpipe, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake_api
    monkeypatch.setattr(rm, "_FLOWS_PAGE_SIZE", 2)
    for index in range(5):
        flow_id = str(uuid.uuid4())
        state.flows[flow_id] = {"flow_id": flow_id, "flow_name": f"slack-delete-milvus-{index}"}
    target = str(uuid.uuid4())
    state.flows[target] = {"flow_id": target, "flow_name": "slack-delete-milvus"}

    assert rm.find_flow_id(api=_api(url), flow_name="slack-delete-milvus") == target
    assert rm.find_flow_id(api=_api(url), flow_name="missing") is None


@pytest.mark.parametrize(
    ("method", "path", "call"),
    [
        ("GET", "/api/v1/flows", lambda api: rm.find_flow_id(api=api, flow_name="x")),
        ("POST", "/api/v1/flows", lambda api: rm.ensure_flow(api=api, definition={"flow_name": "x", "flow": []})),
        ("GET", "/api/v1/event_mappings", lambda api: rm.find_mapping_flow_id(api=api, key="slack.ingest")),
    ],
)
def test_unexpected_http_statuses_fail_with_the_status(
    fake_api: tuple[FakeDocpipe, str], method: str, path: str, call: Callable[[Any], Any]
) -> None:
    state, url = fake_api
    state.status_override[(method, path)] = 500

    with pytest.raises(rm.RegistrationError, match="HTTP 500"):
        call(_api(url))


def test_a_failed_mapping_create_fails_with_the_status(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    state.status_override[("POST", "/api/v1/event_mappings")] = 422

    with pytest.raises(rm.RegistrationError, match=r"slack\.ingest failed with HTTP 422"):
        rm.ensure_mapping(api=_api(url), key="slack.ingest", flow_id="flow-1")


def test_the_bearer_token_is_sent_but_never_printed(
    fake_api: tuple[FakeDocpipe, str], capsys: pytest.CaptureFixture[str]
) -> None:
    state, url = fake_api

    code = rm.main(
        ["--api-url", url, "--flows-dir", str(SAMPLE_FLOWS), "--wait-seconds", "5"],
        environ={"DOCPIPE_API_TOKEN": TOKEN},
    )

    assert code == 0
    assert set(state.auth_headers) == {"Bearer " + TOKEN}
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "mapping slack.ingest: created" in captured.out


def test_main_reports_failures_without_the_token(
    fake_api: tuple[FakeDocpipe, str], capsys: pytest.CaptureFixture[str]
) -> None:
    state, url = fake_api
    state.mappings["slack.ingest"] = "other-flow"

    code = rm.main(["--api-url", url, "--flows-dir", str(SAMPLE_FLOWS)], environ={"DOCPIPE_API_TOKEN": TOKEN})

    assert code == 1
    captured = capsys.readouterr()
    assert "register_mappings failed" in captured.err
    assert TOKEN not in captured.out + captured.err


def test_main_requires_an_api_url(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        rm.main([], environ={})

    assert exit_info.value.code == 2
    assert "--api-url" in capsys.readouterr().err


def test_main_reads_its_settings_from_the_environment(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api

    code = rm.main(
        [], environ={"DOCPIPE_API_URL": url, "SLACK_FLOWS_DIR": str(SAMPLE_FLOWS), "SLACK_REGISTER_WAIT_SECONDS": "5"}
    )

    assert code == 0
    assert len(state.mappings) == 2


def test_wait_until_ready_retries_until_healthy(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    state.health_failures = 2

    _api(url).wait_until_ready(timeout_seconds=10, interval_seconds=0.01)

    assert state.health_failures == 0


def test_wait_until_ready_gives_up_after_the_timeout(fake_api: tuple[FakeDocpipe, str]) -> None:
    state, url = fake_api
    state.health_failures = 10_000

    with pytest.raises(rm.RegistrationError, match="did not become healthy"):
        _api(url).wait_until_ready(timeout_seconds=0.05, interval_seconds=0.01)


def test_an_unreachable_api_is_a_registration_error() -> None:
    with pytest.raises(rm.RegistrationError, match="failed: "):
        rm.DocpipeApi(base_url="http://127.0.0.1:1", timeout=0.5).request(method="GET", path="/health")


def test_wait_until_ready_treats_an_unreachable_api_as_not_ready() -> None:
    api = rm.DocpipeApi(base_url="http://127.0.0.1:1", timeout=0.2)

    with pytest.raises(rm.RegistrationError, match="did not become healthy"):
        api.wait_until_ready(timeout_seconds=0.05, interval_seconds=0.01)


def test_only_http_and_https_urls_are_accepted() -> None:
    with pytest.raises(rm.RegistrationError, match="http"):
        rm.DocpipeApi(base_url="file:///etc/passwd")


def test_milvus_uri_override_points_vectordb_nodes_at_the_network() -> None:
    ingest = rm.load_flow(flows_dir=SAMPLE_FLOWS, file_name=rm.FLOW_INGEST_FILE, milvus_uri="http://milvus:19530")
    delete = rm.load_flow(flows_dir=SAMPLE_FLOWS, file_name=rm.FLOW_DELETE_FILE, milvus_uri="http://milvus:19530")
    untouched = rm.load_flow(flows_dir=SAMPLE_FLOWS, file_name=rm.FLOW_INGEST_FILE)

    for flow in (ingest, delete):
        configs = [node["config"]["provider_config"] for node in flow["flow"] if node["type"] == "vectordb"]
        assert configs
        assert all(config["uri"] == "http://milvus:19530" and config["auth_type"] == "uri" for config in configs)
        assert all(config["collection_name"] == "slack_messages" for config in configs)
    lite = [node["config"]["provider_config"] for node in untouched["flow"] if node["type"] == "vectordb"]
    assert all(config["auth_type"] == "lite" for config in lite)


def test_both_flows_target_the_same_collection() -> None:
    collections = set()
    for file_name in (rm.FLOW_INGEST_FILE, rm.FLOW_DELETE_FILE):
        flow = rm.load_flow(flows_dir=SAMPLE_FLOWS, file_name=file_name)
        collections |= {
            node["config"]["provider_config"]["collection_name"] for node in flow["flow"] if node["type"] == "vectordb"
        }
    assert collections == {"slack_messages"}


# --- the real docpipe API --------------------------------------------------------------------------------------

fastapi_testclient = pytest.importorskip("fastapi.testclient")
uvicorn = pytest.importorskip("uvicorn")
pytest.importorskip("docpipe")


class _RecordingOrchestrator:
    """Stands in for the streaming orchestrator and records the compiled flow it is asked to run."""

    def __init__(self) -> None:
        self.flows: list[dict[str, Any]] = []

    def execute(self, *, flow: dict[str, Any], params: dict[str, Any], cancel_signal: Any = None) -> None:
        self.flows.append(flow)


@pytest.fixture
def real_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[tuple[str, Any], None, None]:
    """Serve the real docpipe app over HTTP with filesystem storage in ``tmp_path``."""
    dependencies = importlib.import_module("docpipe.api.dependencies")
    get_event_mapping_service = dependencies.get_event_mapping_service
    get_flow_repository = dependencies.get_flow_repository
    app = importlib.import_module("docpipe.api.main").app
    local_repository = importlib.import_module(
        "docpipe.core.assets.common.adapters.repositories.local_asset_repository"
    )
    repository_class = local_repository.LocalAssetRepository
    flow_class = importlib.import_module("docpipe.core.assets.flows.domain.models.flow").Flow
    config_loader = importlib.import_module("docpipe.utils.infrastructure.config_utils").DocpipeConfigLoader

    flow_repository = repository_class(asset_type=flow_class, storage_path=str(tmp_path / "flows"))
    config_path = tmp_path / "docling-pipelines-config.yaml"
    config_path.write_text(
        json.dumps(
            {"global_storage": {"type": "filesystem", "config": {"base_dir": str(tmp_path / "event-mappings")}}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    config_loader.reset()
    get_event_mapping_service.cache_clear()
    monkeypatch.setitem(app.dependency_overrides, get_flow_repository, lambda: flow_repository)

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "the docpipe API did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", flow_repository
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        get_event_mapping_service.cache_clear()
        config_loader.reset()


def _dispatcher(flow_repository: Any, orchestrator: _RecordingOrchestrator) -> Any:
    flow_service = importlib.import_module("docpipe.core.assets.flows.application.services").FlowService
    dispatch = importlib.import_module("docpipe.core.event_streaming.dispatch_service").EventDispatchService
    factory = importlib.import_module("docpipe.core.event_streaming.factory").EventStreamingFactory

    return dispatch(
        mapping_service=factory.create_event_mapping_service(),
        flow_service=flow_service(repository=flow_repository),
        orchestrator=orchestrator,
    )


def _event(*, routing_key: str, operation: str) -> Any:
    input_event = importlib.import_module("docpipe.core.event_streaming.models").InputEvent

    return input_event.model_validate(
        {
            "event_id": str(uuid.uuid4()),
            "routing_key": routing_key,
            "operation": operation,
            "event_timestamp": "2026-01-01T00:00:00Z",
            "file_reference": "slack://T1/C1/1700000000.000100",
        }
    )


def test_real_api_fresh_run_second_run_and_dispatch(
    real_api: tuple[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    url, flow_repository = real_api
    api = rm.DocpipeApi(base_url=url, timeout=30.0)

    first = rm.register(api=api, flows_dir=SAMPLE_FLOWS)

    assert all("flow" in line and "created" in line for line in first)
    status, mappings = api.request(method="GET", path="/api/v1/event_mappings")
    assert status == 200
    assert sorted(mapping["key"] for mapping in mappings) == ["slack.delete", "slack.ingest"]
    ids = {mapping["key"]: mapping["flow_id"] for mapping in mappings}
    assert ids["slack.ingest"] != ids["slack.delete"]

    second = rm.register(api=api, flows_dir=SAMPLE_FLOWS)

    assert all("exists" in line and "created" not in line for line in second)
    status, mappings_again = api.request(method="GET", path="/api/v1/event_mappings")
    assert sorted((m["key"], m["flow_id"]) for m in mappings_again) == sorted(
        (m["key"], m["flow_id"]) for m in mappings
    )
    status, listing = api.request(method="GET", path="/api/v1/flows?limit=100")
    assert sorted(flow["flow_name"] for flow in listing["flows"]) == ["slack-delete-milvus", "slack-rag-kafka-milvus"]

    # The command line entry point also succeeds and stays quiet about secrets on a third run.
    assert rm.main(["--api-url", url, "--flows-dir", str(SAMPLE_FLOWS)], environ={}) == 0
    capsys.readouterr()

    orchestrator = _RecordingOrchestrator()
    dispatcher = _dispatcher(flow_repository, orchestrator)
    dispatcher.dispatch(event=_event(routing_key="slack.delete", operation="delete"))
    dispatcher.dispatch(event=_event(routing_key="slack.ingest", operation="create"))

    delete_flow, ingest_flow = orchestrator.flows
    assert delete_flow["name"] == "slack-delete-milvus"
    assert ingest_flow["name"] == "slack-rag-kafka-milvus"
    assert _vectordb_operations(delete_flow) == ["delete"]
    assert _vectordb_operations(ingest_flow) != ["delete"]
    assert _node_types(delete_flow) == ["vectordb"]
    assert "ingest_source" in _node_types(ingest_flow)


def test_real_api_accepts_a_dotted_key_in_the_path_and_listing_finds_it(
    real_api: tuple[str, Any],
) -> None:
    url, _ = real_api
    api = rm.DocpipeApi(base_url=url, timeout=30.0)
    rm.register(api=api, flows_dir=SAMPLE_FLOWS)

    status, payload = api.request(method="GET", path="/api/v1/event_mappings/slack.ingest")

    assert status == 200
    assert payload["key"] == "slack.ingest"
    assert rm.find_mapping_flow_id(api=api, key="slack.ingest") == payload["flow_id"]


def _node_types(flow: dict[str, Any]) -> list[str]:
    return [str(node["operator"]) for node in flow["dag"]]


def _vectordb_operations(flow: dict[str, Any]) -> list[str]:
    return [str(node["config"].get("operation", "insert")) for node in flow["dag"] if node["operator"] == "vectordb"]


def test_the_default_flows_dir_does_not_index_past_a_container_root_path() -> None:
    # Compose mounts the script as /app/register_mappings.py, which has no parents[3]; the import used to raise IndexError.
    assert rm.default_flows_dir(source=Path("/app/register_mappings.py")) == Path("/app/flows")
    assert rm.default_flows_dir(source=SCRIPT) == SAMPLE_FLOWS
