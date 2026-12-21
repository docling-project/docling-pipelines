# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for /health endpoint liveness reporting and standalone worker lifecycle."""

from __future__ import annotations

import importlib
import logging
import os
import signal
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from docpipe.api.main import app
from docpipe.cli.ingest_worker import main as worker_main
from docpipe.core.bootstrap import resolve_log_level
from docpipe.integrations.secrets.secret_provider import (
    SecretProvider,
    clear_providers,
    register_provider,
    resolve_value,
)


class _FakeSecretProvider(SecretProvider):
    """In-memory SecretProvider for verifying worker secret-provider resolution."""

    def __init__(self, *, secrets: dict[tuple[str, str | None], str]) -> None:
        self._secrets = secrets

    def authenticate(self) -> None:
        return None

    def get_secret(self, *, path: str, key: str | None = None) -> str:
        return self._secrets[(path, key)]

    def is_available(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def _restore_signal_handlers() -> Iterator[None]:
    """Restore SIGTERM and SIGINT handlers after tests that invoke worker_main()."""
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    prev_sigint = signal.getsignal(signal.SIGINT)
    yield
    signal.signal(signal.SIGTERM, prev_sigterm)
    signal.signal(signal.SIGINT, prev_sigint)


def test_health_endpoint_healthy_when_streaming_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The /health endpoint returns 200 healthy when event streaming is not active."""
    client = TestClient(app)
    monkeypatch.setattr(app.state, "event_listener", None, raising=False)

    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_health_endpoint_healthy_when_listener_is_alive_and_not_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The /health endpoint returns 200 healthy when listener is running normally."""
    client = TestClient(app)
    mock_listener = MagicMock()
    mock_listener.is_healthy.return_value = True
    monkeypatch.setattr(app.state, "event_listener", mock_listener, raising=False)

    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_health_endpoint_503_when_listener_dies_or_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """The /health endpoint returns 503 service unavailable when listener is dead or failed."""
    client = TestClient(app)
    mock_listener = MagicMock()
    mock_listener.is_healthy.return_value = False
    monkeypatch.setattr(app.state, "event_listener", mock_listener, raising=False)

    response = client.get("/health")
    assert response.status_code == 503
    assert "unhealthy" in response.text


def test_standalone_worker_exits_1_when_streaming_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Standalone worker exits with status code 1 when event streaming is disabled."""
    monkeypatch.delenv("DOCPIPE_EVENT_STREAMING_ENABLED", raising=False)
    with patch("docpipe.cli.ingest_worker._initialize_worker_services"):
        exit_code = worker_main()
        assert exit_code == 1


def test_standalone_worker_graceful_shutdown_on_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Standalone worker drains event and exits 0 on SIGTERM / shutdown signal."""
    monkeypatch.setenv("DOCPIPE_EVENT_STREAMING_ENABLED", "true")

    mock_listener = MagicMock()
    mock_listener.is_alive.return_value = True
    mock_listener.is_failed.return_value = False

    def _trigger_signal(self: object, timeout: float | None = None) -> bool:
        handler = signal.getsignal(signal.SIGTERM)
        if callable(handler):
            handler(signal.SIGTERM, None)
        return True

    with (
        patch("docpipe.cli.ingest_worker._initialize_worker_services"),
        patch(
            "docpipe.core.event_streaming.factory.EventStreamingFactory.create_kafka_listener",
            return_value=mock_listener,
        ),
        patch("threading.Event.wait", _trigger_signal),
    ):
        exit_code = worker_main()
        assert exit_code == 0
        mock_listener.start.assert_called_once()
        mock_listener.stop_sync.assert_called_once_with()


def test_standalone_worker_exits_1_on_listener_death(monkeypatch: pytest.MonkeyPatch) -> None:
    """Standalone worker exits 1 when listener thread dies unexpectedly."""
    monkeypatch.setenv("DOCPIPE_EVENT_STREAMING_ENABLED", "true")

    mock_listener = MagicMock()
    mock_listener.is_alive.return_value = False
    mock_listener.is_failed.return_value = False

    with (
        patch("docpipe.cli.ingest_worker._initialize_worker_services"),
        patch(
            "docpipe.core.event_streaming.factory.EventStreamingFactory.create_kafka_listener",
            return_value=mock_listener,
        ),
    ):
        exit_code = worker_main()
        assert exit_code == 1
        mock_listener.stop_sync.assert_called_once_with()


def test_worker_service_initialization_failure() -> None:
    """Test worker exit code 1 when service initialization fails."""
    with patch(
        "docpipe.cli.ingest_worker._initialize_worker_services", side_effect=Exception("mock initialization error")
    ):
        exit_code = worker_main()
        assert exit_code == 1


def test_worker_exits_1_when_listener_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test worker exit code 1 when listener fails."""
    monkeypatch.setenv("DOCPIPE_EVENT_STREAMING_ENABLED", "true")

    mock_listener = MagicMock()
    mock_listener.is_alive.return_value = True
    mock_listener.is_failed.return_value = True

    with (
        patch("docpipe.cli.ingest_worker._initialize_worker_services"),
        patch(
            "docpipe.core.event_streaming.factory.EventStreamingFactory.create_kafka_listener",
            return_value=mock_listener,
        ),
    ):
        exit_code = worker_main()
        assert exit_code == 1
        mock_listener.stop_sync.assert_called_once_with()


def test_initialize_worker_services_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test successful initialization of worker services via shared bootstrap helpers."""
    monkeypatch.setenv("DOCPIPE_CUSTOM_OPERATORS", "")
    mock_factory = MagicMock()
    with (
        patch(
            "docpipe.core.bootstrap.get_default_factory",
            return_value=mock_factory,
        ),
        patch("docpipe.integrations.secrets.vault_initializer.initialize_secret_providers") as mock_secrets,
        patch("docpipe.utils.infrastructure.audit.initialize_audit_logger") as mock_audit,
        patch("docpipe.utils.infrastructure.filesystem.get_data_path", return_value="/tmp/custom_operators"),
    ):
        from docpipe.cli.ingest_worker import _initialize_worker_services

        _initialize_worker_services()
        mock_factory.initialize_storage.assert_called_once()
        mock_secrets.assert_called_once()
        mock_audit.assert_called_once()
        assert os.environ["DOCPIPE_CUSTOM_OPERATORS"] == "/tmp/custom_operators"


def test_initialize_worker_services_resolves_vault_secret_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """A flow configuration carrying a vault:// reference resolves after worker initialization."""
    monkeypatch.setenv("DOCPIPE_CUSTOM_OPERATORS", "")
    mock_factory = MagicMock()
    fake_provider = _FakeSecretProvider(secrets={("app/opensearch", "password"): "resolved-vault-pass"})

    def _register_fake_vault() -> None:
        register_provider(name="hashicorp", provider=fake_provider)

    try:
        clear_providers()
        with (
            patch("docpipe.core.bootstrap.get_default_factory", return_value=mock_factory),
            patch(
                "docpipe.integrations.secrets.vault_initializer.initialize_secret_providers",
                side_effect=_register_fake_vault,
            ),
            patch("docpipe.utils.infrastructure.audit.initialize_audit_logger"),
            patch("docpipe.utils.infrastructure.filesystem.get_data_path", return_value="/tmp/custom_operators"),
        ):
            from docpipe.cli.ingest_worker import _initialize_worker_services

            _initialize_worker_services()

            flow_node_config = {"password": "vault://hashicorp/app/opensearch#password"}  # pragma: allowlist secret
            resolved = resolve_value(flow_node_config)
            assert resolved == {"password": "resolved-vault-pass"}  # pragma: allowlist secret
    finally:
        clear_providers()


def test_initialize_worker_services_failure() -> None:
    """Test failure of worker services initialization."""
    mock_factory = MagicMock()
    mock_factory.initialize_storage.side_effect = Exception("storage error")
    with patch(
        "docpipe.core.bootstrap.get_default_factory",
        return_value=mock_factory,
    ):
        from docpipe.cli.ingest_worker import _initialize_worker_services

        with pytest.raises(Exception, match="storage error"):
            _initialize_worker_services()


def test_resolve_log_level_falls_back_to_info_on_invalid_value() -> None:
    """Unrecognized DS_LOG_LEVEL strings fall back to logging.INFO instead of returning a string."""
    assert resolve_log_level(raw_level="DEBUG") == logging.DEBUG
    assert resolve_log_level(raw_level="warning") == logging.WARNING
    assert resolve_log_level(raw_level="NOT_A_REAL_LEVEL") == logging.INFO


def test_event_streaming_module_entrypoint() -> None:
    """Importing docpipe.core.event_streaming.__main__ exposes ingest_worker.main."""
    entry_mod = importlib.import_module("docpipe.core.event_streaming.__main__")
    assert entry_mod.main is worker_main
