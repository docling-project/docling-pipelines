# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for URL credential redaction in records emitted by dependency loggers."""

import logging
import subprocess
import sys

import pytest

from docpipe.utils.infrastructure.logging import (
    URL_EMITTING_LOGGERS,
    UrlCredentialFilter,
    install_url_credential_filters,
)
from docpipe.utils.infrastructure.url_sanitizer import sanitize_urls_in_text

SECRET = "FAKE-TEMPAUTH-VALUE-0123456789"  # pragma: allowlist secret
SIGNED_URL = f"https://tenant-my.sharepoint.com/personal/u/download.aspx?UniqueId=1&tempauth={SECRET}&ApiVersion=2.0"
SIGNED_PATH = f"/personal/u/download.aspx?UniqueId=1&tempauth={SECRET}&ApiVersion=2.0"


class _Capture(logging.Handler):
    """Collect the final message and traceback text of every record that reaches it."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.output: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.output.append(logging.Formatter().format(record))


@pytest.fixture
def capture():
    """Attach a capturing handler to every dependency logger, and restore them afterwards."""
    install_url_credential_filters()
    handler = _Capture()
    saved = {}
    for name in URL_EMITTING_LOGGERS:
        dependency_logger = logging.getLogger(name)
        saved[name] = dependency_logger.level
        dependency_logger.setLevel(logging.DEBUG)
        dependency_logger.addHandler(handler)
    yield handler
    for name, level in saved.items():
        dependency_logger = logging.getLogger(name)
        dependency_logger.removeHandler(handler)
        dependency_logger.setLevel(level)


class TestSanitizeRequestTargets:
    """urllib3 DEBUG records carry the request target without a scheme or host."""

    @pytest.mark.parametrize(
        "text",
        [
            f'https://host:443 "GET {SIGNED_PATH} HTTP/1.1" 200 1234',
            f"Retry: {SIGNED_PATH}",
            f"Redirecting /start -> {SIGNED_PATH}",
            f"Incremented Retry for (url='{SIGNED_PATH}'): Retry(total=2, connect=None, read=None)",
            f"Retrying (Retry(total=2)) after connection broken by 'NewConnectionError(\"failed: x\")': {SIGNED_PATH}",
        ],
    )
    def test_request_target_is_redacted(self, text):
        """Request targets in urllib3 style records lose the credential and keep the rest."""
        result = sanitize_urls_in_text(text)

        assert SECRET not in result
        assert "tempauth=***REDACTED***&ApiVersion=2.0" in result

    def test_request_without_credentials_is_unchanged(self):
        """A request line with a harmless query string is returned unchanged."""
        text = 'https://host:443 "GET /a/b?page=2 HTTP/1.1" 200 10'

        assert sanitize_urls_in_text(text) == text


class TestUrlCredentialFilter:
    """Dependency loggers print URLs we do not control; the filter redacts them at the logger."""

    def test_urllib3_debug_request_record_is_redacted(self, capture):
        """The urllib3 DEBUG line for a successful request does not contain the credential."""
        logging.getLogger("urllib3.connectionpool").debug(
            '%s://%s:%s "%s %s %s" %s %s',
            "https",
            "tenant-my.sharepoint.com",
            443,
            "GET",
            SIGNED_PATH,
            "HTTP/1.1",
            200,
            "1234",
        )

        assert capture.output
        assert SECRET not in " ".join(capture.output)
        assert "tempauth=***REDACTED***" in " ".join(capture.output)

    def test_urllib3_retry_record_is_redacted(self, capture):
        """The urllib3 retry line is redacted."""
        logging.getLogger("urllib3.connectionpool").debug("Retry: %s", SIGNED_PATH)

        assert SECRET not in " ".join(capture.output)

    def test_poolmanager_redirect_record_is_redacted(self, capture):
        """urllib3.poolmanager logs "Redirecting <url> -> <url>" at INFO from its own logger."""
        logging.getLogger("urllib3.poolmanager").info("Redirecting %s -> %s", SIGNED_URL, "/other")

        assert SECRET not in " ".join(capture.output)

    def test_connection_header_parse_warning_is_redacted(self, capture):
        """urllib3.connection logs the full request URL when it fails to parse response headers."""
        logging.getLogger("urllib3.connection").warning("Failed to parse headers (url=%s): %s", SIGNED_URL, "bad")

        assert SECRET not in " ".join(capture.output)

    def test_recursive_url_loader_warning_is_redacted(self, capture):
        """The WARNING that RecursiveUrlLoader logs on a failed crawl does not contain the credential."""
        logging.getLogger("langchain_community.document_loaders.recursive_url_loader").warning(
            "Unable to load from %s. Received error 403 of type ValueError", SIGNED_URL
        )

        assert SECRET not in " ".join(capture.output)
        assert "Unable to load from https://tenant-my.sharepoint.com/personal/u/download.aspx" in capture.output[0]

    def test_traceback_text_is_redacted(self, capture):
        """A traceback attached to a dependency record is redacted as well."""
        try:
            raise ValueError(f"403 for url: {SIGNED_URL}")
        except ValueError:
            logging.getLogger("urllib3.connectionpool").warning("failed", exc_info=True)

        assert SECRET not in " ".join(capture.output)

    def test_record_without_urls_is_unchanged(self, capture):
        """Records that hold no URL pass through untouched."""
        logging.getLogger("urllib3.connectionpool").debug("Resetting dropped connection: %s", "host")

        assert set(capture.output) == {"Resetting dropped connection: host"}

    def test_install_is_idempotent(self):
        """Installing twice leaves a single filter on each logger."""
        install_url_credential_filters()
        install_url_credential_filters()

        for name in URL_EMITTING_LOGGERS:
            installed = [f for f in logging.getLogger(name).filters if isinstance(f, UrlCredentialFilter)]
            assert len(installed) == 1

    def test_filter_fails_closed(self, monkeypatch):
        """When redaction itself fails the record is emitted with a placeholder, never unredacted."""

        def explode(text, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr("docpipe.utils.infrastructure.url_sanitizer.sanitize_urls_in_text", explode)
        record = logging.LogRecord("urllib3", logging.DEBUG, __file__, 1, f"GET {SIGNED_URL}", None, None)

        assert UrlCredentialFilter().filter(record) is True
        assert SECRET not in record.getMessage()
        assert record.getMessage() == UrlCredentialFilter.FAILURE_PLACEHOLDER


class TestFilterInstallationScope:
    """The filters touch process-wide dependency loggers, so only an entry point that owns logging installs them."""

    _PROBE = (
        "import logging, sys\n"
        "from docpipe.utils.infrastructure import logging as ds_logging\n"
        "def installed():\n"
        "    return [n for n in ds_logging.URL_EMITTING_LOGGERS\n"
        "            if any(isinstance(f, ds_logging.UrlCredentialFilter) for f in logging.getLogger(n).filters)]\n"
        "print('after_import=' + ','.join(installed()))\n"
        "if sys.argv[1] == 'setup':\n"
        "    ds_logging.setup_logging()\n"
        "    print('after_setup=' + ','.join(installed()))\n"
    )

    @classmethod
    def _run_probe(cls, *, mode: str) -> dict[str, set[str]]:
        result = subprocess.run(
            [sys.executable, "-c", cls._PROBE, mode], capture_output=True, text=True, check=True, timeout=120
        )
        lines = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        return {key: {name for name in value.split(",") if name} for key, value in lines.items()}

    def test_importing_the_module_does_not_modify_dependency_loggers(self):
        """A host that embeds Docpipe with configure_logging=False keeps its dependency records untouched."""
        assert self._run_probe(mode="import")["after_import"] == set()

    def test_setup_logging_installs_the_filters(self):
        """The entry points that call setup_logging() still get URL redaction on every dependency logger."""
        assert self._run_probe(mode="setup")["after_setup"] == set(URL_EMITTING_LOGGERS)
