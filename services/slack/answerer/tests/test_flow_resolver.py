# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the docpipe REST flow resolver, run against a local HTTP server (no mocks of urllib)."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from slack_answerer.adapters.flow_resolver import DocpipeApiFlowResolver
from slack_answerer.application.embedding_cache import EmbeddingClientCache
from slack_answerer.domain.exceptions import FlowLookupError

TOKEN = "api-token-" + "z" * 12  # pragma: allowlist secret
FLOW = {
    "flow_name": "slack-rag-kafka-milvus",
    "flow": [
        {
            "type": "embeddings",
            "name": "embed",
            "config": {"provider": "huggingface", "provider_config": {"model_id": "model-a"}},
        }
    ],
}


class _Api:
    """A scripted docpipe API: path -> (status, body)."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, Any]] = {}
        self.seen: list[tuple[str, str]] = []
        self.server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        assert self.server is not None
        return f"http://127.0.0.1:{self.server.server_address[1]}"


@pytest.fixture
def api() -> Iterator[_Api]:
    state = _Api()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            state.seen.append((self.path, self.headers.get("Authorization", "")))
            status, body = state.routes.get(self.path, (404, {"detail": "not found"}))
            raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.server = server
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _map(api: _Api, *, flow_id: str = "f-1", definition: Any = FLOW, routing_key: str = "slack.ingest") -> None:
    api.routes["/api/v1/event_mappings"] = (200, [{"key": routing_key, "flow_id": flow_id}])
    api.routes[f"/api/v1/flows/{flow_id}"] = (200, {"flow_id": flow_id, "name": "n", "definition": definition})


def test_resolves_the_flow_mapped_to_the_routing_key_with_its_flow_id(api: _Api) -> None:
    _map(api, routing_key="SLACK.INGEST")

    flow = DocpipeApiFlowResolver(base_url=api.url, token=TOKEN)("slack.ingest")

    assert flow is not None
    assert flow["flow_id"] == "f-1"
    assert flow["flow"] == FLOW["flow"]
    assert [path for path, _ in api.seen] == ["/api/v1/event_mappings", "/api/v1/flows/f-1"]
    assert all(auth == f"Bearer {TOKEN}" for _, auth in api.seen)


def test_an_unmapped_key_or_a_missing_flow_gives_none(api: _Api) -> None:
    resolver = DocpipeApiFlowResolver(base_url=api.url)
    assert resolver("slack.ingest") is None

    api.routes["/api/v1/event_mappings"] = (200, [{"key": "other.key", "flow_id": "f-2"}])
    assert resolver("slack.ingest") is None

    api.routes["/api/v1/event_mappings"] = (200, [{"key": "slack.ingest", "flow_id": "gone"}])
    assert resolver("slack.ingest") is None


@pytest.mark.parametrize(
    ("mapping", "flow"),
    [
        ((500, {}), None),
        ((200, b"not json"), None),
        ((200, {"not": "a list"}), None),
        ((200, [{"key": "slack.ingest"}]), None),
        ((200, [{"key": "slack.ingest", "flow_id": "f-1"}]), (500, {})),
        ((200, [{"key": "slack.ingest", "flow_id": "f-1"}]), (200, ["not a dict"])),
        ((200, [{"key": "slack.ingest", "flow_id": "f-1"}]), (200, {"definition": "not an object"})),
    ],
)
def test_other_failures_raise_a_lookup_error_without_leaking_the_token(
    api: _Api, mapping: tuple[int, Any], flow: tuple[int, Any] | None
) -> None:
    api.routes["/api/v1/event_mappings"] = mapping
    if flow is not None:
        api.routes["/api/v1/flows/f-1"] = flow

    with pytest.raises(FlowLookupError) as error:
        DocpipeApiFlowResolver(base_url=api.url, token=TOKEN)("slack.ingest")

    assert TOKEN not in str(error.value)


def test_an_unreachable_api_raises_a_lookup_error_naming_only_the_error_class() -> None:
    resolver = DocpipeApiFlowResolver(base_url="http://127.0.0.1:9", token=TOKEN, timeout=1.0)

    with pytest.raises(FlowLookupError, match="failed: "):
        resolver("slack.ingest")


def test_only_http_and_https_urls_are_accepted() -> None:
    with pytest.raises(FlowLookupError, match="http"):
        DocpipeApiFlowResolver(base_url="file:///etc/passwd")


def test_the_embedding_cache_picks_up_a_changed_flow_after_its_refresh_interval(api: _Api) -> None:
    _map(api)
    built: list[str] = []
    clock = {"now": 0.0}

    def factory(provider: str, model_id: str, provider_config: dict[str, Any]) -> Any:
        built.append(model_id)
        return lambda text: [1.0]

    cache = EmbeddingClientCache(
        flow_resolver=DocpipeApiFlowResolver(base_url=api.url),
        adapter_factory=factory,
        time_fn=lambda: clock["now"],
        refresh_interval_seconds=60.0,
    )
    assert built == ["model-a"]

    changed = json.loads(json.dumps(FLOW))
    changed["flow"][0]["config"]["provider_config"]["model_id"] = "model-b"
    _map(api, definition=changed)
    clock["now"] = 1000.0
    cache.embed(text="q")

    assert built == ["model-a", "model-b"]


def test_a_refresh_outage_keeps_the_cached_client_instead_of_failing_questions(api: _Api) -> None:
    _map(api)
    clock = {"now": 0.0}
    cache = EmbeddingClientCache(
        flow_resolver=DocpipeApiFlowResolver(base_url=api.url),
        adapter_factory=lambda provider, model_id, provider_config: lambda text: [1.0],
        time_fn=lambda: clock["now"],
        refresh_interval_seconds=60.0,
    )

    api.routes["/api/v1/event_mappings"] = (503, {})
    clock["now"] = 1000.0

    assert cache.embed(text="q") == [1.0]


def test_a_missing_mapping_fails_startup_naming_the_routing_key(api: _Api) -> None:
    with pytest.raises(FlowLookupError, match=r"slack\.ingest"):
        EmbeddingClientCache(flow_resolver=DocpipeApiFlowResolver(base_url=api.url))


def test_resolves_dotted_routing_key_against_real_docpipe_fastapi_app(tmp_path: Path) -> None:
    """Integration test against the real ``docpipe.api.main.app`` (which rejects dots in single-key path lookups)."""
    pytest.importorskip("docpipe.api.main")
    pytest.importorskip("uvicorn")
    from slack_e2e.docpipe_side import docpipe_api

    with docpipe_api(workdir=tmp_path, slack_base_url="http://127.0.0.1:9") as handle:
        resolver = DocpipeApiFlowResolver(base_url=handle.url, timeout=30.0)
        resolved = resolver("slack.ingest")

        assert resolved is not None
        assert resolved["flow_id"]
        assert any(node.get("type") == "embeddings" for node in resolved.get("flow", []))
        assert resolver("slack.delete") is not None
        assert resolver("slack.nonexistent") is None
