# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Resolve the flow mapped to a routing key through the docpipe REST API (event mappings, then flows)."""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from slack_answerer.domain.exceptions import FlowLookupError

logger = logging.getLogger(__name__)

_ALLOWED_SCHEMES = ("http", "https")
_API_PREFIX = "/api/v1"
_REQUEST_TIMEOUT_SECONDS = 15.0
_HTTP_OK = 200
_HTTP_NOT_FOUND = 404


class DocpipeApiFlowResolver:
    """Look up the saved flow behind a routing key with ``GET /event_mappings/{key}`` then ``GET /flows/{id}``.

    The call is the ``FlowResolver`` the embedding cache uses, so a changed mapping or a re-saved flow is picked up
    on the cache's next refresh. A missing mapping or flow gives ``None``; any other failure raises
    :class:`FlowLookupError` carrying only the status or the error class (never the token or the response body).
    """

    def __init__(self, *, base_url: str, token: str = "", timeout: float = _REQUEST_TIMEOUT_SECONDS) -> None:
        """Validate the API URL (http or https only) and remember the optional bearer token."""
        if urllib.parse.urlsplit(base_url).scheme not in _ALLOWED_SCHEMES:
            msg = "the docpipe API URL must start with http:// or https://"
            raise FlowLookupError(msg)
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def __call__(self, routing_key: str) -> dict[str, Any] | None:
        """Return the flow definition (with ``flow_id``) mapped to ``routing_key``, or None when unmapped."""
        quoted_key = urllib.parse.quote(routing_key, safe="")
        mapping = self._get_json(path=f"{_API_PREFIX}/event_mappings/{quoted_key}")
        if mapping is None:
            return None
        flow_id = str(mapping.get("flow_id", "")).strip()
        if not flow_id:
            msg = f"event mapping for {routing_key} has no flow_id"
            raise FlowLookupError(msg)

        flow = self._get_json(path=f"{_API_PREFIX}/flows/{urllib.parse.quote(flow_id, safe='')}")
        if flow is None:
            return None
        definition = flow.get("definition")
        if not isinstance(definition, dict):
            msg = f"flow {flow_id} has no definition"
            raise FlowLookupError(msg)
        return {**definition, "flow_id": flow_id}

    def _get_json(self, *, path: str) -> dict[str, Any] | None:
        """GET one JSON object; a 404 gives None and every other failure raises :class:`FlowLookupError`."""
        request = urllib.request.Request(self._base_url + path, method="GET")
        request.add_header("Accept", "application/json")
        if self._token:
            request.add_header("Authorization", "Bearer " + self._token)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # nosec B310
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as error:
            if error.code == _HTTP_NOT_FOUND:
                return None
            msg = f"GET {path} failed with HTTP {error.code}"
            raise FlowLookupError(msg) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            msg = f"GET {path} failed: {type(error).__name__}"
            raise FlowLookupError(msg) from error
        if status != _HTTP_OK:
            msg = f"GET {path} failed with HTTP {status}"
            raise FlowLookupError(msg)
        try:
            payload = json.loads(raw)
        except ValueError as error:
            msg = f"GET {path} returned a body that is not JSON"
            raise FlowLookupError(msg) from error
        if not isinstance(payload, dict):
            msg = f"GET {path} returned an unexpected JSON shape"
            raise FlowLookupError(msg)
        return payload
