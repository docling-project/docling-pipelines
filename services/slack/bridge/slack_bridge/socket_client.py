# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The Socket Mode connection behind a small port, plus the adapter over ``slack_sdk``'s ``SocketModeClient``."""

import json
from collections.abc import Callable
from typing import Any, Protocol

from slack_sdk.errors import SlackClientError
from slack_sdk.socket_mode import SocketModeClient
from slack_sdk.socket_mode.response import SocketModeResponse

from slack_bridge.relay import AckError

MessageHandler = Callable[[str, dict[str, Any]], None]


class SocketConnectError(RuntimeError):
    """The Socket Mode connection could not be opened (the caller retries)."""


class SocketPort(Protocol):
    """What the bridge needs from a Socket Mode connection."""

    def add_handler(self, handler: MessageHandler) -> None:
        """Call ``handler(raw_text, parsed_message)`` for every received message."""
        ...

    def connect(self) -> None:
        """Open the connection; raises :class:`SocketConnectError` on failure."""
        ...

    def is_connected(self) -> bool:
        """Return whether the connection is currently usable."""
        ...

    def acknowledge(self, envelope_id: str) -> None:
        """Acknowledge one envelope; raises :class:`AckError` on failure."""
        ...

    def close(self) -> None:
        """Close the connection and stop reconnecting."""
        ...


class SlackSdkSocket:
    """Adapter over ``SocketModeClient``. It hands the handler the raw message text (never ``to_dict()``), so
    ``retry_attempt`` and ``retry_reason`` reach the record unchanged.
    """

    def __init__(self, *, client: SocketModeClient) -> None:
        self._client = client

    def add_handler(self, handler: MessageHandler) -> None:
        """Register ``handler`` as a raw message listener."""

        def _listener(client: Any, message: dict[str, Any], raw_message: str | None) -> None:
            del client
            raw_text = raw_message if raw_message is not None else json.dumps(message)
            handler(raw_text, message)

        self._client.message_listeners.append(_listener)

    def connect(self) -> None:
        """Open the WebSocket connection."""
        try:
            self._client.connect()
        except (SlackClientError, OSError) as error:
            msg = f"socket mode connect failed: {type(error).__name__}"
            raise SocketConnectError(msg) from error

    def is_connected(self) -> bool:
        """Return whether the WebSocket is open."""
        return bool(self._client.is_connected())

    def acknowledge(self, envelope_id: str) -> None:
        """Send the Socket Mode acknowledgement for ``envelope_id``."""
        try:
            self._client.send_socket_mode_response(SocketModeResponse(envelope_id=envelope_id))
        except (SlackClientError, OSError, RuntimeError) as error:
            msg = f"socket mode acknowledgement failed: {type(error).__name__}"
            raise AckError(msg) from error

    def close(self) -> None:
        """Close the client and its reconnect machinery."""
        self._client.close()
