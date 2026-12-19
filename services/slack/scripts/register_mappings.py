#!/usr/bin/env python3
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Import the two Slack flows as saved flows and register the ``slack.ingest`` and ``slack.delete`` event mappings.

The ingest worker resolves a flow from the routing key of each event through the event-mapping API, so a fresh stack
needs both mappings before the router produces its first event. This one-shot is safe to run again: a flow that is
already saved (matched by its exact ``flow_name``) is reused, and a mapping that already points at the right flow is
left alone. It uses only the standard library and the existing REST API, so it runs in a bare ``python:3.12-slim``
container.

Examples::

    python scripts/register_mappings.py --api-url http://localhost:8080 --flows-dir sample_flows/use_cases
    DOCPIPE_API_TOKEN=... python scripts/register_mappings.py --api-url https://docpipe.example.com

Exit status: 0 on success, 1 when a request fails or a mapping points at a different flow, 2 on bad usage.
The API token (``DOCPIPE_API_TOKEN``) is never printed.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

FLOW_INGEST_FILE = "slack_rag_kafka_milvus.json"
FLOW_DELETE_FILE = "slack_delete_milvus.json"
ROUTING_KEY_INGEST = "slack.ingest"
ROUTING_KEY_DELETE = "slack.delete"
# routing key -> sample flow file; the order puts the ingest flow first.
MAPPINGS: tuple[tuple[str, str], ...] = (
    (ROUTING_KEY_INGEST, FLOW_INGEST_FILE),
    (ROUTING_KEY_DELETE, FLOW_DELETE_FILE),
)


def default_flows_dir(*, source: Path) -> Path:
    """Return the sample flows directory for the script at ``source``, or ``/app/flows`` at a container root.

    In the repository the script sits at ``services/slack/scripts``; Compose mounts it as ``/app/register_mappings.py``
    and sets ``SLACK_FLOWS_DIR``, so the repository-relative path must not be indexed unless it exists.
    """
    parents = source.resolve().parents
    if len(parents) > 3:
        return parents[3] / "sample_flows" / "use_cases"
    return Path("/app/flows")


DEFAULT_FLOWS_DIR = default_flows_dir(source=Path(__file__))
_FLOWS_PAGE_SIZE = 100
_REQUEST_TIMEOUT_SECONDS = 15.0
_ALLOWED_SCHEMES = ("http", "https")


class RegistrationError(RuntimeError):
    """Raised when a registration step fails; the message never contains the API token."""


class DocpipeApi:
    """A minimal JSON client for the flow and event-mapping endpoints of the docpipe REST API."""

    def __init__(self, *, base_url: str, token: str = "", timeout: float = _REQUEST_TIMEOUT_SECONDS) -> None:
        scheme = urllib.parse.urlsplit(base_url).scheme
        if scheme not in _ALLOWED_SCHEMES:
            msg = "the API URL must start with http:// or https://"
            raise RegistrationError(msg)
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def request(self, *, method: str, path: str, body: Mapping[str, Any] | None = None) -> tuple[int, Any]:
        """Send one request and return ``(status, parsed JSON or None)``; HTTP error statuses are returned."""
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self._base_url + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if self._token:
            request.add_header("Authorization", "Bearer " + self._token)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # nosec B310
                return response.status, _parse(response.read())
        except urllib.error.HTTPError as error:
            return error.code, _parse(error.read())
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            msg = f"{method} {path} failed: {type(error).__name__}"
            raise RegistrationError(msg) from error

    def wait_until_ready(self, *, timeout_seconds: float, interval_seconds: float = 2.0) -> None:
        """Poll ``/health`` until it answers 2xx or ``timeout_seconds`` pass."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                status, _ = self.request(method="GET", path="/health")
            except RegistrationError:
                status = 0
            if 200 <= status < 300:
                return
            if time.monotonic() >= deadline:
                msg = f"the API did not become healthy within {timeout_seconds:.0f} seconds"
                raise RegistrationError(msg)
            time.sleep(interval_seconds)


def _parse(raw: bytes) -> Any:
    """Parse a JSON response body; an empty or non-JSON body gives ``None``."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def load_flow(*, flows_dir: Path, file_name: str, milvus_uri: str = "") -> dict[str, Any]:
    """Load a sample flow; ``milvus_uri`` (when set) points every Milvus vectordb node at a networked Milvus."""
    flow: dict[str, Any] = json.loads((flows_dir / file_name).read_text(encoding="utf-8"))
    if milvus_uri:
        for node in flow.get("flow", []):
            if node.get("type") == "vectordb":
                provider_config = node.setdefault("config", {}).setdefault("provider_config", {})
                provider_config["auth_type"] = "uri"
                provider_config["uri"] = milvus_uri
    return flow


def find_flow_id(*, api: DocpipeApi, flow_name: str) -> str | None:
    """Return the id of the saved authoring flow named exactly ``flow_name``, or None."""
    offset = 0
    while True:
        query = urllib.parse.urlencode({"name": flow_name, "limit": _FLOWS_PAGE_SIZE, "offset": offset})
        status, payload = api.request(method="GET", path="/api/v1/flows?" + query)
        if status != 200 or not isinstance(payload, dict):
            msg = f"listing flows failed with HTTP {status}"
            raise RegistrationError(msg)
        flows = payload.get("flows", [])
        for flow in flows:
            if flow.get("flow_name") == flow_name:
                return str(flow["flow_id"])
        offset += len(flows)
        if not flows or offset >= int(payload.get("total_count", 0)):
            return None


def ensure_flow(*, api: DocpipeApi, definition: Mapping[str, Any]) -> tuple[str, bool]:
    """Return ``(flow_id, created)``; a saved flow with the same name is reused, never duplicated."""
    flow_name = str(definition["flow_name"])
    existing = find_flow_id(api=api, flow_name=flow_name)
    if existing is not None:
        return existing, False
    status, payload = api.request(method="POST", path="/api/v1/flows", body=definition)
    if status == 409:
        # Another run created it between the lookup and the create.
        existing = find_flow_id(api=api, flow_name=flow_name)
        if existing is not None:
            return existing, False
    if status != 201 or not isinstance(payload, dict):
        msg = f"creating flow {flow_name} failed with HTTP {status}"
        raise RegistrationError(msg)
    return str(payload["flow_id"]), True


def find_mapping_flow_id(*, api: DocpipeApi, key: str) -> str | None:
    """Return the flow id the routing ``key`` maps to, or None when the key has no mapping."""
    status, payload = api.request(method="GET", path="/api/v1/event_mappings")
    if status != 200 or not isinstance(payload, list):
        msg = f"listing event mappings failed with HTTP {status}"
        raise RegistrationError(msg)
    for mapping in payload:
        if str(mapping.get("key", "")).lower() == key.lower():
            return str(mapping["flow_id"])
    return None


def ensure_mapping(*, api: DocpipeApi, key: str, flow_id: str) -> bool:
    """Create the mapping ``key -> flow_id`` when absent and return True; return False when it already exists.

    The API addresses a mapping by key in the URL path, and the path pattern rejects the dot in ``slack.ingest`` and
    ``slack.delete``, so an existing mapping to a different flow cannot be changed here. It is reported as an error
    for the operator to resolve instead of being overwritten.
    """
    current = find_mapping_flow_id(api=api, key=key)
    if current is None:
        status, _ = api.request(method="POST", path="/api/v1/event_mappings", body={"key": key, "flow_id": flow_id})
        if status == 201:
            return True
        if status != 409:
            msg = f"creating event mapping {key} failed with HTTP {status}"
            raise RegistrationError(msg)
        current = find_mapping_flow_id(api=api, key=key)
    if current != flow_id:
        msg = (
            f"event mapping {key} already points at flow {current}, not the saved flow {flow_id}; "
            "remove or fix that mapping explicitly before registering again"
        )
        raise RegistrationError(msg)
    return False


def register(*, api: DocpipeApi, flows_dir: Path, milvus_uri: str = "") -> list[str]:
    """Save both flows and register both mappings; return one human-readable line per step."""
    lines: list[str] = []
    for key, file_name in MAPPINGS:
        definition = load_flow(flows_dir=flows_dir, file_name=file_name, milvus_uri=milvus_uri)
        flow_id, flow_created = ensure_flow(api=api, definition=definition)
        mapping_created = ensure_mapping(api=api, key=key, flow_id=flow_id)
        lines.append(
            f"flow {definition['flow_name']}: {'created' if flow_created else 'exists'} ({flow_id}); "
            f"mapping {key}: {'created' if mapping_created else 'exists'}"
        )
    return lines


def main(argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None) -> int:
    """Run the registration; see the module docstring."""
    env = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--api-url", default=env.get("DOCPIPE_API_URL", ""), help="docpipe API base URL")
    parser.add_argument("--flows-dir", type=Path, default=Path(env.get("SLACK_FLOWS_DIR", str(DEFAULT_FLOWS_DIR))))
    parser.add_argument(
        "--milvus-uri",
        default=env.get("SLACK_MILVUS_URI", ""),
        help="use this networked Milvus URI instead of the sample flows' Milvus Lite file (applied when a flow is created)",
    )
    parser.add_argument("--wait-seconds", type=float, default=float(env.get("SLACK_REGISTER_WAIT_SECONDS", "120")))
    args = parser.parse_args(argv)
    if not args.api_url:
        parser.error("--api-url (or DOCPIPE_API_URL) is required")
    try:
        api = DocpipeApi(base_url=args.api_url, token=env.get("DOCPIPE_API_TOKEN", ""))
        api.wait_until_ready(timeout_seconds=args.wait_seconds)
        for line in register(api=api, flows_dir=args.flows_dir, milvus_uri=args.milvus_uri):
            print(line)
    except (RegistrationError, OSError, ValueError) as error:
        print(f"register_mappings failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
