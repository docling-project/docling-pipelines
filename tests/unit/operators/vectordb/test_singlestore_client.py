# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for SingleStoreClient with the driver mocked."""

import ssl
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import singlestoredb

from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import (
    SingleStoreClient,
    redact_secrets,
    to_docpipe_exception,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode

_CLIENT = "docpipe.core.operators.vectordb.adapters.outbound.singlestore.client"
_CONNECT = f"{_CLIENT}.singlestoredb.connect"


def _mock_connection(*, rows: list[tuple] | None = None, rowcount: int = 0) -> MagicMock:
    """Build a connection mock whose cursor is a context manager."""
    cursor = MagicMock()
    cursor.fetchall.return_value = rows or []
    cursor.rowcount = rowcount
    cursor.__enter__.return_value = cursor
    connection = MagicMock()
    connection.cursor.return_value = cursor
    connection.mock_cursor = cursor
    return connection


class TestRedaction:
    """Secret redaction helpers."""

    def test_redacts_each_secret(self) -> None:
        """Every non-empty secret is masked and empty secrets are ignored."""
        text = redact_secrets(text="bad pw hunter2 and tok-9", secrets=["hunter2", "", "tok-9"])
        assert text == "bad pw *** and ***"

    def test_masks_url_credentials(self) -> None:
        """Passwords in connection URLs are masked even when not a known secret."""
        text = redact_secrets(text="failed mysql://root:pa55@db:3306/x", secrets=[])
        assert "pa55" not in text
        assert "root" in text

    def test_empty_text_is_returned(self) -> None:
        """Empty input stays empty."""
        assert redact_secrets(text="", secrets=["x"]) == ""


class TestToDocpipeException:
    """Exception conversion and status mapping."""

    def test_docpipe_exception_is_unchanged(self) -> None:
        """An existing DocpipeException is returned as is."""
        original = DocpipeException(message="m", status_code=418, error_code=ErrorCode.OPERATOR_EXECUTION_FAILED)
        assert to_docpipe_exception(exc=original, operation="op", secrets=[]) is original

    def test_unreachable_server_maps_to_503(self) -> None:
        """Connection-level OS errors mean the server is unavailable."""
        result = to_docpipe_exception(exc=ConnectionRefusedError("refused"), operation="op", secrets=[])
        assert result.status_code == 503
        assert result.error_code == ErrorCode.OPERATOR_EXECUTION_FAILED

    def test_lost_connection_errno_maps_to_503(self) -> None:
        """Operational errors with a lost-connection errno are unavailable."""
        exc = singlestoredb.exceptions.OperationalError(2013, "Lost connection")
        assert to_docpipe_exception(exc=exc, operation="op", secrets=[]).status_code == 503

    @pytest.mark.parametrize(
        "exc",
        [ssl.SSLCertVerificationError("bad cert"), FileNotFoundError("no such ssl_ca"), PermissionError("denied")],
    )
    def test_local_tls_and_file_errors_map_to_500(self, exc: OSError) -> None:
        """A failed certificate check or an unreadable ssl_ca is not server unavailability."""
        assert to_docpipe_exception(exc=exc, operation="op", secrets=[]).status_code == 500

    def test_dropped_tls_connection_maps_to_503(self) -> None:
        """A TLS connection cut mid-query is unavailability, not a certificate problem."""
        exc = singlestoredb.exceptions.OperationalError(2013, "Lost connection")
        exc.__cause__ = ssl.SSLEOFError("EOF occurred in violation of protocol")
        assert to_docpipe_exception(exc=exc, operation="op", secrets=[]).status_code == 503

    def test_wrapped_tls_error_maps_to_500(self) -> None:
        """A driver error that wraps a certificate failure keeps the 500 mapping."""
        exc = singlestoredb.exceptions.OperationalError(2003, "Can't connect")
        exc.__cause__ = ssl.SSLCertVerificationError("bad cert")
        assert to_docpipe_exception(exc=exc, operation="op", secrets=[]).status_code == 500

    def test_other_errors_map_to_500_and_redact(self) -> None:
        """Other driver errors are 500 and the message carries no secret."""
        exc = singlestoredb.exceptions.ProgrammingError(1064, "syntax near hunter2")
        result = to_docpipe_exception(exc=exc, operation="SingleStore query failed", secrets=["hunter2"])
        assert result.status_code == 500
        assert "hunter2" not in str(result)
        assert "errno 1064" in str(result)


class TestBuildSslOptions:
    """TLS mode mapping to driver keyword arguments."""

    def test_disable(self) -> None:
        """disable turns TLS off."""
        assert SingleStoreClient.build_ssl_options(ssl_mode="disable", ssl_ca=None) == {"ssl_disabled": True}

    def test_require_forces_handshake_without_verification(self) -> None:
        """require encrypts without verifying the certificate."""
        options = SingleStoreClient.build_ssl_options(ssl_mode="require", ssl_ca=None)
        assert options == {"ssl_cipher": "DEFAULT"}

    def test_require_passes_ca(self) -> None:
        """A CA path is forwarded when given."""
        options = SingleStoreClient.build_ssl_options(ssl_mode="require", ssl_ca="/ca.pem")
        assert options["ssl_ca"] == "/ca.pem"

    def test_verify_ca(self) -> None:
        """verify_ca verifies the chain only."""
        options = SingleStoreClient.build_ssl_options(ssl_mode="verify_ca", ssl_ca="/ca.pem")
        assert options == {"ssl_verify_cert": True, "ssl_ca": "/ca.pem"}

    def test_verify_identity_uses_ca_and_checks_host(self) -> None:
        """verify_identity also checks the host name."""
        options = SingleStoreClient.build_ssl_options(ssl_mode="verify_identity", ssl_ca="/ca.pem")
        assert options == {"ssl_verify_cert": True, "ssl_verify_identity": True, "ssl_ca": "/ca.pem"}

    def test_verify_identity_falls_back_to_system_ca_file(self) -> None:
        """Without a CA path the system CA file is used so the host name is still checked."""
        paths = SimpleNamespace(cafile="/etc/ssl/cert.pem")
        with patch("ssl.get_default_verify_paths", return_value=paths):
            options = SingleStoreClient.build_ssl_options(ssl_mode="verify_identity", ssl_ca=None)
        assert options["ssl_ca"] == "/etc/ssl/cert.pem"

    def test_verify_identity_without_any_ca_file_is_a_configuration_error(self) -> None:
        """No ssl_ca and no system CA file cannot verify the host name."""
        paths = SimpleNamespace(cafile=None)
        with patch("ssl.get_default_verify_paths", return_value=paths):
            with pytest.raises(DocpipeException) as exc_info:
                SingleStoreClient.build_ssl_options(ssl_mode="verify_identity", ssl_ca=None)
        assert exc_info.value.status_code == 400

    def test_unsupported_mode(self) -> None:
        """An unknown mode is a configuration error."""
        with pytest.raises(DocpipeException) as exc_info:
            SingleStoreClient.build_ssl_options(ssl_mode="prefer", ssl_ca=None)
        assert exc_info.value.status_code == 400

    @pytest.mark.parametrize("mode", ["REQUIRE", " REQUIRE ", "Verify_CA", " VERIFY_IDENTITY "])
    def test_normalises_case_and_whitespace(self, mode: str) -> None:
        """Padded or upper-case ssl_mode strings are normalised."""
        options = SingleStoreClient.build_ssl_options(ssl_mode=mode, ssl_ca=None)
        assert isinstance(options, dict)


class TestConnect:
    """Connection lifecycle."""

    def test_connect_passes_parameters(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connection parameters, TLS options and the resolved password reach the driver."""
        monkeypatch.setenv("TEST_S2_PW", "env-secret")
        connection = _mock_connection()
        with patch(_CONNECT, return_value=connection) as connect:
            client = SingleStoreClient(
                host="db", port=3307, user="u", password="$TEST_S2_PW", database="docs", ssl_mode="verify_ca"
            )
            assert client.connect() is connection
        kwargs = connect.call_args.kwargs
        assert kwargs["host"] == "db"
        assert kwargs["port"] == 3307
        assert kwargs["user"] == "u"
        assert kwargs["password"] == "env-secret"  # pragma: allowlist secret
        assert kwargs["database"] == "docs"
        assert kwargs["connect_timeout"] == 10
        assert kwargs["autocommit"] is True
        assert kwargs["ssl_verify_cert"] is True
        assert client.resolved_secrets == ["env-secret"]

    def test_connect_bounds_socket_timeouts(self) -> None:
        """The driver does not forward read and write timeouts, so they are set on the open connection."""
        connection = _mock_connection()
        with patch(_CONNECT, return_value=connection):
            SingleStoreClient(database="docs", timeout_query=30).connect()
        assert connection._read_timeout == 40
        assert connection._write_timeout == 30

    def test_connect_gives_up_when_the_handshake_never_completes(self) -> None:
        """A server that accepts the TCP connection but never answers fails as unavailable instead of hanging."""
        release = threading.Event()
        connection = _mock_connection()

        def hang(**_: object) -> MagicMock:
            release.wait(timeout=5)
            return connection

        with patch(_CONNECT, side_effect=hang), patch(f"{_CLIENT}._READ_TIMEOUT_GRACE_SECONDS", 0):
            client = SingleStoreClient(database="docs", timeout_connect=0)
            with pytest.raises(DocpipeException) as exc_info:
                client.connect()
            release.set()
        assert exc_info.value.status_code == 503
        assert client._connection is None
        for _ in range(100):
            if connection.close.called:
                break
            time.sleep(0.02)
        connection.close.assert_called_once()

    def test_connect_is_cached(self) -> None:
        """A second connect reuses the open connection."""
        with patch(_CONNECT, return_value=_mock_connection()) as connect:
            client = SingleStoreClient(database="docs")
            client.connect()
            client.get_connection()
        assert connect.call_count == 1

    def test_password_with_ssl_disabled_is_rejected_before_connecting(self) -> None:
        """Credentials are never sent over an unencrypted connection."""
        with patch(_CONNECT) as connect:
            client = SingleStoreClient(database="docs", password="pw", ssl_mode="disable")
            with pytest.raises(DocpipeException) as exc_info:
                client.connect()
        assert exc_info.value.status_code == 400
        connect.assert_not_called()

    def test_unset_env_password_is_a_configuration_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An unset reference fails without naming the variable."""
        monkeypatch.delenv("TEST_S2_MISSING", raising=False)
        client = SingleStoreClient(database="docs", password="${TEST_S2_MISSING}")
        with pytest.raises(DocpipeException) as exc_info:
            client.connect()
        assert exc_info.value.status_code == 400
        assert "TEST_S2_MISSING" not in str(exc_info.value)

    def test_connection_failure_is_redacted_and_not_chained(self) -> None:
        """A driver error echoing the password is redacted and the original is not reachable."""
        error = singlestoredb.exceptions.OperationalError(2003, "cannot connect with hunter2")
        with patch(_CONNECT, side_effect=error):
            client = SingleStoreClient(database="docs", password="hunter2")
            with pytest.raises(DocpipeException) as exc_info:
                client.connect()
        assert exc_info.value.status_code == 503
        assert "hunter2" not in str(exc_info.value)
        assert exc_info.value.__cause__ is None

    def test_query_timeout_failure_does_not_break_connect(self) -> None:
        """Servers rejecting the timeout variable still connect."""
        connection = _mock_connection()
        connection.mock_cursor.execute.side_effect = RuntimeError("unknown variable")
        with patch(_CONNECT, return_value=connection):
            assert SingleStoreClient(database="docs").connect() is connection

    def test_close_is_idempotent(self) -> None:
        """Closing twice closes the connection once."""
        connection = _mock_connection()
        with patch(_CONNECT, return_value=connection):
            client = SingleStoreClient(database="docs")
            client.connect()
            client.close()
            client.close()
        connection.close.assert_called_once()

    def test_close_swallows_and_redacts_errors(self) -> None:
        """A failing close does not raise."""
        connection = _mock_connection()
        connection.close.side_effect = RuntimeError("boom")
        with patch(_CONNECT, return_value=connection):
            client = SingleStoreClient(database="docs")
            client.connect()
            client.close()
        assert client._connection is None


class TestExecution:
    """Parameterized execution."""

    def test_execute_passes_params_and_returns_rowcount(self) -> None:
        """Values travel as parameters, never inlined into the SQL."""
        connection = _mock_connection(rowcount=3)
        with patch(_CONNECT, return_value=connection):
            client = SingleStoreClient(database="docs")
            assert client.execute(sql="DELETE FROM t WHERE pk IN (%s,%s)", params=["a", "b"]) == 3
        connection.mock_cursor.execute.assert_any_call("DELETE FROM t WHERE pk IN (%s,%s)", ["a", "b"])

    def test_fetch_all_returns_tuples(self) -> None:
        """Rows are returned as tuples."""
        connection = _mock_connection(rows=[("a", 1), ("b", 2)])
        with patch(_CONNECT, return_value=connection):
            client = SingleStoreClient(database="docs")
            assert client.fetch_all(sql="SELECT pk, n FROM t") == [("a", 1), ("b", 2)]

    def test_execute_error_is_converted_and_redacted(self) -> None:
        """Statement errors become redacted DocpipeExceptions."""
        connection = _mock_connection()
        with patch(_CONNECT, return_value=connection):
            client = SingleStoreClient(database="docs", password="hunter2")
            client.connect()
            connection.mock_cursor.execute.side_effect = singlestoredb.exceptions.ProgrammingError(1064, "hunter2")
            with pytest.raises(DocpipeException) as exc_info:
                client.execute(sql="BAD")
        assert "hunter2" not in str(exc_info.value)
        assert exc_info.value.__cause__ is None

    def test_lost_connection_is_dropped_and_reestablished(self) -> None:
        """A lost-connection error discards the connection so the next statement reconnects."""
        first, second = _mock_connection(), _mock_connection(rowcount=1)
        with patch(_CONNECT, side_effect=[first, second]) as connect:
            client = SingleStoreClient(database="docs")
            client.connect()
            first.mock_cursor.execute.side_effect = singlestoredb.exceptions.OperationalError(2013, "Lost connection")
            with pytest.raises(DocpipeException) as exc_info:
                client.execute(sql="DELETE FROM t")
            assert exc_info.value.status_code == 503
            first.close.assert_called_once()
            assert client.execute(sql="DELETE FROM t") == 1
        assert connect.call_count == 2

    def test_ordinary_error_keeps_the_connection(self) -> None:
        """A syntax error does not discard a healthy connection."""
        connection = _mock_connection()
        with patch(_CONNECT, return_value=connection) as connect:
            client = SingleStoreClient(database="docs")
            client.connect()
            connection.mock_cursor.execute.side_effect = singlestoredb.exceptions.ProgrammingError(1064, "syntax")
            with pytest.raises(DocpipeException):
                client.fetch_all(sql="BAD")
            connection.close.assert_not_called()
        assert connect.call_count == 1
