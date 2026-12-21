# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A local stand-in for the Slack Web API used by the end-to-end harness and the benchmark.

It serves the endpoints the services call (``auth.test``, ``users.list``, ``conversations.*``, ``chat.postMessage``,
``reactions.add``, ``files.info``) over plain HTTP on the loopback interface and keeps a call log, so a test can count
Slack calls per message. It accepts query strings, form bodies and JSON bodies, like the real API does. Every token is
accepted and never stored or logged.
"""

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

TEAM_ID = "T123"
BOT_USER_ID = "UBOT"
BOT_ID = "BBOT"
TEAM_URL = "https://acme.slack.com"


@dataclass(frozen=True)
class SlackCall:
    """One request the fake received: the API method name and its decoded parameters."""

    method: str
    params: dict[str, Any]


@dataclass
class FakeSlackState:
    """Everything the fake knows: conversations, users, stored messages and what the services posted."""

    channels: dict[str, dict[str, Any]] = field(default_factory=dict)
    users: dict[str, str] = field(default_factory=dict)
    messages: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    calls: list[SlackCall] = field(default_factory=list)
    posted: list[dict[str, Any]] = field(default_factory=list)
    reactions: list[dict[str, Any]] = field(default_factory=list)
    errors: dict[str, list[tuple[int, dict[str, str]]]] = field(default_factory=dict)


class FakeSlack:
    """An in-process HTTP server that behaves like the parts of Slack the pipeline reads and writes."""

    def __init__(self) -> None:
        self.state = FakeSlackState()
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._origin = ""
        self._file_text: dict[str, bytes] = {}
        self.add_channel(channel_id="C1", name="general")
        self.add_user(user_id="U1", name="Alice")
        self.add_user(user_id=BOT_USER_ID, name="docpipe")

    # --- lifecycle -------------------------------------------------------------------------------------------

    def start(self) -> str:
        """Start serving on a free loopback port and return the base URL (ending in ``/api``)."""
        fake = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake._serve(handler=self, body=b"")

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                fake._serve(handler=self, body=self.rfile.read(length) if length else b"")

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, name="fake-slack", daemon=True)
        self._thread.start()
        self._origin = f"http://127.0.0.1:{self._server.server_address[1]}"
        return f"{self._origin}/api"

    def stop(self) -> None:
        """Stop the server."""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    # --- seeding ---------------------------------------------------------------------------------------------

    def add_channel(self, *, channel_id: str, name: str, kind: str = "channel") -> None:
        """Register a conversation; ``kind`` is ``channel``, ``group``, ``im`` or ``mpim``."""
        self.state.channels[channel_id] = {
            "id": channel_id,
            "name": name,
            "is_channel": kind == "channel",
            "is_group": kind == "group",
            "is_im": kind == "im",
            "is_mpim": kind == "mpim",
            "is_member": True,
        }
        self.state.messages.setdefault(channel_id, {})

    def add_user(self, *, user_id: str, name: str) -> None:
        """Register a workspace member."""
        self.state.users[user_id] = name

    def put_message(
        self,
        *,
        channel_id: str,
        ts: str,
        text: str,
        user: str = "U1",
        thread_ts: str | None = None,
        files: list[tuple[str, str, str]] | None = None,
    ) -> dict[str, Any]:
        """Create or replace a stored message (an edit replaces the text and files of the same ``ts``).

        ``files`` holds ``(file_id, file_name, text)`` triples; each becomes a downloadable text file.
        """
        message: dict[str, Any] = {"type": "message", "user": user, "ts": ts, "text": text}
        if thread_ts is not None and thread_ts != ts:
            message["thread_ts"] = thread_ts
        if files:
            message["files"] = [self._file_record(file_id=i, name=n, text=t) for i, n, t in files]
            for stored in message["files"]:
                self.state.files[str(stored["id"])] = stored
        with self._lock:
            self.state.messages.setdefault(channel_id, {})[ts] = message
            if thread_ts is not None and thread_ts != ts:
                root = self.state.messages[channel_id].get(thread_ts)
                if root is not None:
                    root["reply_count"] = sum(
                        1 for item in self.state.messages[channel_id].values() if item.get("thread_ts") == thread_ts
                    )
        return message

    def _file_record(self, *, file_id: str, name: str, text: str) -> dict[str, Any]:
        data = text.encode("utf-8")
        self._file_text[file_id] = data
        return {
            "id": file_id,
            "name": name,
            "mimetype": "text/plain",
            "filetype": "text",
            "size": len(data),
            "created": 1700000000,
            "user": "U1",
            "permalink": f"{TEAM_URL}/files/{file_id}",
            "url_private_download": f"{self._origin}/files/{file_id}/{name}",
        }

    def delete_message(self, *, channel_id: str, ts: str) -> None:
        """Remove a stored message."""
        with self._lock:
            self.state.messages.get(channel_id, {}).pop(ts, None)

    def fail_next(self, *, method: str, status: int = 429, headers: dict[str, str] | None = None) -> None:
        """Make the next request to ``method`` answer ``status`` (429 carries ``Retry-After: 0`` by default)."""
        extra = headers if headers is not None else ({"Retry-After": "0"} if status == 429 else {})
        self.state.errors.setdefault(method, []).append((status, extra))

    # --- observation -----------------------------------------------------------------------------------------

    def calls_to(self, method: str) -> list[SlackCall]:
        """Return the logged calls to one API method."""
        with self._lock:
            return [call for call in self.state.calls if call.method == method]

    def call_counts(self) -> dict[str, int]:
        """Return how many times each API method was called."""
        with self._lock:
            counts: dict[str, int] = {}
            for call in self.state.calls:
                counts[call.method] = counts.get(call.method, 0) + 1
            return counts

    # --- request handling ------------------------------------------------------------------------------------

    def _serve(self, *, handler: BaseHTTPRequestHandler, body: bytes) -> None:
        parts = urlsplit(handler.path)
        if parts.path.startswith("/files/"):
            self._serve_file(handler=handler, path=parts.path)
            return
        method = parts.path.rsplit("/", 1)[-1]
        params = self._decode(query=parts.query, body=body, content_type=handler.headers.get("Content-Type") or "")
        with self._lock:
            self.state.calls.append(SlackCall(method=method, params=params))
            queued = self.state.errors.get(method)
            failure = queued.pop(0) if queued else None
        if failure is not None:
            status, headers = failure
            self._send(handler=handler, status=status, payload={"ok": False, "error": "ratelimited"}, headers=headers)
            return
        with self._lock:
            payload = self._dispatch(method=method, params=params)
        self._send(handler=handler, status=200, payload=payload, headers={})

    def _serve_file(self, *, handler: BaseHTTPRequestHandler, path: str) -> None:
        file_id = path.split("/")[2]
        with self._lock:
            self.state.calls.append(SlackCall(method="file_download", params={"file": file_id}))
            data = self._file_text.get(file_id)
        if data is None:
            handler.send_response(404)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        handler.send_response(200)
        handler.send_header("Content-Type", "text/plain")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)

    @staticmethod
    def _decode(*, query: str, body: bytes, content_type: str) -> dict[str, Any]:
        params: dict[str, Any] = {key: values[-1] for key, values in parse_qs(query).items()}
        if body:
            if "json" in content_type:
                decoded = json.loads(body)
                if isinstance(decoded, dict):
                    params.update(decoded)
            else:
                params.update({key: values[-1] for key, values in parse_qs(body.decode("utf-8")).items()})
        return params

    @staticmethod
    def _send(
        *, handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any], headers: dict[str, str]
    ) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(encoded)))
        for name, value in headers.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(encoded)

    def _dispatch(self, *, method: str, params: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "auth.test": self._auth_test,
            "users.list": self._users_list,
            "conversations.info": self._conversations_info,
            "conversations.list": self._conversations_list,
            "conversations.history": self._conversations_history,
            "conversations.replies": self._conversations_replies,
            "chat.postMessage": self._chat_post_message,
            "reactions.add": self._reactions_add,
            "files.info": self._files_info,
        }
        handler = handlers.get(method)
        if handler is None:
            return {"ok": False, "error": "unknown_method"}
        return handler(params)

    def _auth_test(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "team_id": TEAM_ID,
            "team": "Acme",
            "url": TEAM_URL + "/",
            "user_id": BOT_USER_ID,
            "bot_id": BOT_ID,
        }

    def _users_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        members = [
            {"id": user_id, "name": name.lower(), "profile": {"display_name": name}}
            for user_id, name in self.state.users.items()
        ]
        return {"ok": True, "members": members, "response_metadata": {"next_cursor": ""}}

    def _conversations_info(self, params: dict[str, Any]) -> dict[str, Any]:
        channel = self.state.channels.get(str(params.get("channel")))
        if channel is None:
            return {"ok": False, "error": "channel_not_found"}
        return {"ok": True, "channel": dict(channel)}

    def _conversations_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "channels": [dict(channel) for channel in self.state.channels.values()],
            "response_metadata": {"next_cursor": ""},
        }

    def _window(self, *, candidates: list[dict[str, Any]], params: dict[str, Any]) -> list[dict[str, Any]]:
        oldest = float(params.get("oldest") or 0)
        latest = float(params["latest"]) if params.get("latest") else float("inf")
        inclusive = str(params.get("inclusive", "false")).lower() == "true"
        return [
            message
            for message in candidates
            if (oldest <= float(message["ts"]) if inclusive else oldest < float(message["ts"]))
            and (float(message["ts"]) <= latest if inclusive else float(message["ts"]) < latest)
        ]

    def _conversations_history(self, params: dict[str, Any]) -> dict[str, Any]:
        channel = str(params.get("channel"))
        if channel not in self.state.channels:
            return {"ok": False, "error": "channel_not_found"}
        top_level = [message for message in self.state.messages[channel].values() if "thread_ts" not in message]
        chosen = sorted(self._window(candidates=top_level, params=params), key=lambda m: float(m["ts"]), reverse=True)
        limit = int(params.get("limit") or 100)
        return {
            "ok": True,
            "messages": [dict(message) for message in chosen[:limit]],
            "has_more": len(chosen) > limit,
            "response_metadata": {"next_cursor": ""},
        }

    def _conversations_replies(self, params: dict[str, Any]) -> dict[str, Any]:
        channel = str(params.get("channel"))
        if channel not in self.state.channels:
            return {"ok": False, "error": "channel_not_found"}
        thread_ts = str(params.get("ts"))
        stored = self.state.messages[channel]
        members = [
            message
            for message in stored.values()
            if message["ts"] == thread_ts or message.get("thread_ts") == thread_ts
        ]
        if not members:
            return {"ok": False, "error": "thread_not_found"}
        chosen = sorted(self._window(candidates=members, params=params), key=lambda m: float(m["ts"]))
        limit = int(params.get("limit") or 100)
        return {
            "ok": True,
            "messages": [dict(message) for message in chosen[:limit]],
            "has_more": len(chosen) > limit,
            "response_metadata": {"next_cursor": ""},
        }

    def _chat_post_message(self, params: dict[str, Any]) -> dict[str, Any]:
        channel = str(params.get("channel"))
        if channel not in self.state.channels:
            return {"ok": False, "error": "channel_not_found"}
        ts = f"{1_800_000_000 + len(self.state.posted)}.000000"
        record = {
            "channel": channel,
            "text": str(params.get("text", "")),
            "thread_ts": params.get("thread_ts"),
            "ts": ts,
        }
        self.state.posted.append(record)
        message = {"type": "message", "bot_id": BOT_ID, "user": BOT_USER_ID, "ts": ts, "text": record["text"]}
        if record["thread_ts"]:
            message["thread_ts"] = str(record["thread_ts"])
        self.state.messages[channel][ts] = message
        return {"ok": True, "channel": channel, "ts": ts, "message": message}

    def _reactions_add(self, params: dict[str, Any]) -> dict[str, Any]:
        self.state.reactions.append(
            {"channel": params.get("channel"), "timestamp": params.get("timestamp"), "name": params.get("name")}
        )
        return {"ok": True}

    def _files_info(self, params: dict[str, Any]) -> dict[str, Any]:
        stored = self.state.files.get(str(params.get("file")))
        if stored is None:
            return {"ok": False, "error": "file_not_found"}
        return {"ok": True, "file": dict(stored)}
