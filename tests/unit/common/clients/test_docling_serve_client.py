# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Unit tests for DoclingServeClient.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.constants.constants import DoclingClientConstants
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.docling.client import DoclingServeClient


class TestDoclingServeClient:
    """Test suite for DoclingServeClient."""

    def test_init_default_values(self):
        """Test client initialization with default values."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        assert client.base_url == "http://localhost:5001"
        assert client.api_key is None
        assert client.timeout == 300
        assert client.poll_interval == 2
        # max_retries is passed to RestClient but not stored as instance attribute

    def test_init_empty_base_url_validation(self):
        """Test client initialization validates empty base_url."""
        with pytest.raises(ValueError, match="base_url must not be empty"):
            DoclingServeClient(base_url="")

    def test_init_whitespace_base_url_validation(self):
        """Test client initialization validates whitespace-only base_url."""
        with pytest.raises(ValueError, match="base_url must not be empty"):
            DoclingServeClient(base_url="   ")

    def test_init_custom_values(self):
        """Test client initialization with custom values."""
        client = DoclingServeClient(
            base_url="http://localhost:8000",
            api_key="test-key",  # pragma: allowlist secret
            timeout=600,
            poll_interval=5,
            max_retries=5,
        )
        assert client.base_url == "http://localhost:8000"
        assert client.api_key == "test-key"  # pragma: allowlist secret
        assert client.timeout == 600
        assert client.poll_interval == 5
        # max_retries is passed to RestClient but not stored as instance attribute
        assert client.custom_headers["X-API-KEY"] == "test-key"

    def test_build_options_defaults(self):
        """Test default options building."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        options = client._build_options()

        assert options["do_ocr"] is True
        assert options["do_table_structure"] is True
        assert options["pdf_backend"] == "dlparse_v2"
        assert options["images_scale"] == 2.0

    def test_build_options_override(self):
        """Test options override."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        custom_options = {"do_ocr": False, "custom_param": "value"}
        options = client._build_options(custom_options)

        assert options["do_ocr"] is False
        assert options["custom_param"] == "value"
        assert options["do_table_structure"] is True  # Default preserved

    def test_submit_document_validation_error(self):
        """Test submit_document raises error when both params provided."""
        client = DoclingServeClient(base_url="http://localhost:5001")

        with pytest.raises(ValueError, match="Provide exactly one"):
            client.submit_document(file_path="test.pdf", binary_content=b"data")

    def test_submit_document_validation_error_neither(self):
        """Test submit_document raises error when neither param provided."""
        client = DoclingServeClient(base_url="http://localhost:5001")

        with pytest.raises(ValueError, match="Provide exactly one"):
            client.submit_document()

    @patch("docpipe.integrations.docling.client.Path")
    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_with_file_path(self, mock_rest_client_class, mock_path):
        """Test submit_document with file path."""
        # Setup mocks
        mock_path_instance = MagicMock()
        mock_path_instance.exists.return_value = True
        mock_path_instance.read_bytes.return_value = b"test content"
        mock_path_instance.name = "test.pdf"
        mock_path.return_value = mock_path_instance

        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task-123"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        # Execute
        client = DoclingServeClient(base_url="http://localhost:5001")
        task_id = client.submit_document(file_path="test.pdf")

        # Verify
        assert task_id == "test-task-123"
        mock_rest_client_instance.call_rest_multipart.assert_called_once()
        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        assert "files" in call_args.kwargs
        assert "form_data" in call_args.kwargs

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_with_binary_content(self, mock_rest_client_class):
        """Test submit_document with binary content."""
        # Setup mock
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task-456"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        # Execute
        client = DoclingServeClient(base_url="http://localhost:5001")
        binary_data = b"test binary content"
        task_id = client.submit_document(binary_content=binary_data)

        # Verify
        assert task_id == "test-task-456"
        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        assert "files" in call_args.kwargs
        files = call_args.kwargs["files"]
        # Verify the file content is passed correctly
        assert "files" in files
        _, content, _ = files["files"]
        assert content == binary_data

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_with_binary_content_and_filename(self, mock_rest_client_class):
        """Test submit_document with binary content and custom filename."""
        # Setup mock
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task-789"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        # Execute
        client = DoclingServeClient(base_url="http://localhost:5001")
        binary_data = b"test binary content"
        task_id = client.submit_document(binary_content=binary_data, filename="custom.docx")

        # Verify
        assert task_id == "test-task-789"
        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        filename, content, mime_type = files["files"]
        assert filename == "custom.docx"
        assert content == binary_data
        assert mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_pdf(self, mock_rest_client_class):
        """Test MIME type detection for PDF files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="document.pdf")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "application/pdf"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_docx(self, mock_rest_client_class):
        """Test MIME type detection for DOCX files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="document.docx")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_html(self, mock_rest_client_class):
        """Test MIME type detection for HTML files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="page.html")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "text/html"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_markdown(self, mock_rest_client_class):
        """Test MIME type detection for Markdown files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="readme.md")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "text/markdown"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_txt(self, mock_rest_client_class):
        """Test MIME type detection for TXT files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="notes.txt")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "text/plain"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_xlsx(self, mock_rest_client_class):
        """Test MIME type detection for XLSX files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="spreadsheet.xlsx")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_pptx(self, mock_rest_client_class):
        """Test MIME type detection for PPTX files."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="presentation.pptx")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "application/vnd.openxmlformats-officedocument.presentationml.presentation"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_mime_type_detection_unknown_extension(self, mock_rest_client_class):
        """Test MIME type detection defaults to octet-stream for unknown extensions."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="file.xyz")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        _, _, mime_type = files["files"]
        assert mime_type == "application/octet-stream"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_filename_preservation_in_binary_content(self, mock_rest_client_class):
        """Test that filename is preserved when using binary_content."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        client.submit_document(binary_content=b"data", filename="important_doc.pdf")

        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        filename, _, _ = files["files"]
        assert filename == "important_doc.pdf"

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_filename_optional_backward_compatibility(self, mock_rest_client_class):
        """Test that filename parameter is optional for backward compatibility."""
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "test-task"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        client = DoclingServeClient(base_url="http://localhost:5001")
        # Should not raise error when filename is not provided
        task_id = client.submit_document(binary_content=b"data")

        assert task_id == "test-task"
        call_args = mock_rest_client_instance.call_rest_multipart.call_args
        files = call_args.kwargs["files"]
        filename, _, _ = files["files"]
        # Should default to "document.pdf"
        assert filename == "document.pdf"

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_multipart")
    def test_submit_document_http_error(self, mock_call_rest_multipart):
        """Test submit_document handles HTTP errors."""
        mock_call_rest_multipart.side_effect = DocpipeException(
            message="Connection failed",
            status_code=503,
            error_code=ErrorCode.CONNECTION_ERROR,
        )

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException, match="Connection failed"):
            client.submit_document(binary_content=b"data")

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    @patch("docpipe.integrations.docling.client.time.sleep")
    def test_poll_status_success(self, mock_sleep, mock_call_rest_json):
        """Test poll_status with successful completion."""
        # Setup mock responses
        mock_call_rest_json.return_value = {"task_status": "SUCCESS", "progress": 100}

        # Execute
        client = DoclingServeClient(base_url="http://localhost:5001")
        status = client.poll_status(task_id="test-task-123")

        # Verify
        assert status["task_status"] == "SUCCESS"
        mock_call_rest_json.assert_called_once()

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    @patch("docpipe.integrations.docling.client.time.sleep")
    def test_poll_status_pending_then_success(self, mock_sleep, mock_call_rest_json):
        """Test poll_status with pending then success."""

        # Setup mock responses
        mock_call_rest_json.side_effect = [
            {"task_status": "PENDING"},
            {"task_status": "STARTED"},
            {"task_status": "SUCCESS"},
        ]

        # Execute
        client = DoclingServeClient(base_url="http://localhost:5001")
        status = client.poll_status(task_id="test-task-123")

        # Verify
        assert status["task_status"] == "SUCCESS"
        assert mock_call_rest_json.call_count == 3

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_poll_status_failure(self, mock_call_rest_json):
        """Test poll_status with task failure."""
        mock_call_rest_json.return_value = {
            "task_status": "FAILURE",
            "error": "Processing failed",
        }

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException, match="Task test-task-123 failed"):
            client.poll_status(task_id="test-task-123")

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_get_result_success(self, mock_call_rest_json):
        """Test get_result retrieves document data."""
        mock_call_rest_json.return_value = {"document": "data", "metadata": {}}

        client = DoclingServeClient(base_url="http://localhost:5001")
        result = client.get_result(task_id="test-task-123")

        assert "document" in result
        assert result["document"] == "data"

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_get_result_http_error(self, mock_call_rest_json):
        """Test get_result handles HTTP errors."""
        mock_call_rest_json.side_effect = DocpipeException(
            message="Network error",
            status_code=503,
            error_code=ErrorCode.CONNECTION_ERROR,
        )

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException, match="Network error"):
            client.get_result(task_id="test-task-123")

    @patch.object(DoclingServeClient, "submit_document")
    @patch.object(DoclingServeClient, "_poll_for_completion")
    @patch.object(DoclingServeClient, "get_result")
    def test_process_document_integration(self, mock_get_result, mock_poll_for_completion, mock_submit):
        """Test process_document integrates all steps."""
        # Setup mocks
        mock_submit.return_value = "test-task-123"
        # Mock _poll_for_completion to return a status dict with lowercase "success"
        mock_poll_for_completion.return_value = {
            "task_status": "success",
            "result": {"document": "processed"},
        }
        mock_get_result.return_value = {"document": "processed"}

        # Execute
        client = DoclingServeClient(base_url="http://localhost:5001")
        result = client.process_document(binary_content=b"data")

        # Verify all methods called
        mock_submit.assert_called_once()
        mock_poll_for_completion.assert_called_once_with(
            task_id="test-task-123", poll_interval=None, timeout=7200, filename=None
        )
        mock_get_result.assert_called_once_with(task_id="test-task-123")
        assert result["document"] == "processed"


class TestCheckStatusRetries:
    """Regression tests for #656: only a 404 status check is retried."""

    @patch("docpipe.integrations.base_llm_client.time.sleep")
    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_check_status_does_not_retry_non_404_error(self, mock_call_rest_json, mock_sleep):
        """A non-404 error is raised after a single request, without backoff."""
        error = DocpipeException(
            message="Internal server error",
            status_code=500,
            error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
        )
        mock_call_rest_json.side_effect = error

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException) as exc_info:
            client._check_status(endpoint="/v1/status/poll/task-1")

        assert exc_info.value is error
        assert mock_call_rest_json.call_count == 1
        mock_sleep.assert_not_called()

    @patch("docpipe.integrations.base_llm_client.time.sleep")
    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_poll_status_does_not_retry_non_404_error(self, mock_call_rest_json, mock_sleep):
        """poll_status surfaces a non-404 status error after one request."""
        mock_call_rest_json.side_effect = DocpipeException(
            message="Unauthorized",
            status_code=401,
            error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
        )

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException, match="Unauthorized"):
            client.poll_status(task_id="task-1")

        assert mock_call_rest_json.call_count == 1
        mock_sleep.assert_not_called()

    @patch("docpipe.integrations.docling.client.time.sleep")
    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_poll_status_connection_error_retried_only_by_poll_loop(self, mock_call_rest_json, mock_sleep):
        """A connection error is retried by the poll loop alone, with the poll interval."""
        mock_call_rest_json.side_effect = [
            DocpipeException(message="Connection refused", status_code=503, error_code=ErrorCode.CONNECTION_ERROR),
            {"task_status": "SUCCESS"},
        ]

        client = DoclingServeClient(base_url="http://localhost:5001", poll_interval=7)
        status = client.poll_status(task_id="task-1")

        assert status["task_status"] == "SUCCESS"
        assert mock_call_rest_json.call_count == 2
        # One sleep from the poll loop; the 404 backoff (1 s) must not run.
        assert [c.args for c in mock_sleep.call_args_list] == [(7,)]

    @patch("docpipe.integrations.base_llm_client.time.sleep")
    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_check_status_retries_404_then_succeeds(self, mock_call_rest_json, mock_sleep):
        """A 404 is retried with backoff and the later response is returned."""
        not_found = DocpipeException(message="Not found", status_code=404, error_code=ErrorCode.EXTERNAL_SERVICE_ERROR)
        mock_call_rest_json.side_effect = [not_found, not_found, {"task_status": "SUCCESS"}]

        client = DoclingServeClient(base_url="http://localhost:5001")
        result = client._check_status(endpoint="/v1/status/poll/task-1")

        assert result == {"task_status": "SUCCESS"}
        assert mock_call_rest_json.call_count == 3
        base = DoclingClientConstants.STATUS_404_BACKOFF_BASE
        assert [c.args for c in mock_sleep.call_args_list] == [(base,), (base * 2.0,)]

    @patch("docpipe.integrations.base_llm_client.time.sleep")
    @patch("docpipe.integrations.docling.client.RestClient.call_rest_json")
    def test_check_status_raises_original_404_after_retries(self, mock_call_rest_json, mock_sleep):
        """After the last 404 attempt the original exception is raised."""
        not_found = DocpipeException(message="Not found", status_code=404, error_code=ErrorCode.EXTERNAL_SERVICE_ERROR)
        mock_call_rest_json.side_effect = not_found

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException) as exc_info:
            client._check_status(endpoint="/v1/status/poll/task-1")

        assert exc_info.value is not_found
        assert mock_call_rest_json.call_count == 3


class TestFormatCompatibilityErrorDetection:
    """Regression tests for #656: only real format errors get the format hint."""

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_multipart")
    def test_unrelated_message_containing_format_is_not_enhanced(self, mock_call_rest_multipart):
        """A 400 whose message merely contains "format" (as in "information") is raised unchanged."""
        error = DocpipeException(
            message="Missing information in request",
            status_code=400,
            error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
        )
        mock_call_rest_multipart.side_effect = error

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException) as exc_info:
            client.submit_document(binary_content=b"data")

        assert exc_info.value is error
        assert "rejected the requested output formats" not in str(exc_info.value)

    @pytest.mark.parametrize(
        "message",
        [
            "Invalid format: doctagz",
            "Unknown format 'foo'",
            "to_formats: value is not a valid enumeration member",
            "Output type is not supported",
            "Unsupported output type",
        ],
    )
    @patch("docpipe.integrations.docling.client.RestClient.call_rest_multipart")
    def test_format_error_phrases_are_enhanced(self, mock_call_rest_multipart, message):
        """Messages with a format-error phrase still get the upgrade hint."""
        mock_call_rest_multipart.side_effect = DocpipeException(
            message=message, status_code=400, error_code=ErrorCode.EXTERNAL_SERVICE_ERROR
        )

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException, match="rejected the requested output formats") as exc_info:
            client.submit_document(binary_content=b"data", options={"additional_formats": ["doctags"]})

        assert exc_info.value.status_code == 400
        assert "['md', 'doctags']" in str(exc_info.value)

    @patch("docpipe.integrations.docling.client.RestClient.call_rest_multipart")
    def test_status_422_is_enhanced(self, mock_call_rest_multipart):
        """A 422 is treated as a format error regardless of its message."""
        mock_call_rest_multipart.side_effect = DocpipeException(
            message="Unprocessable entity", status_code=422, error_code=ErrorCode.EXTERNAL_SERVICE_ERROR
        )

        client = DoclingServeClient(base_url="http://localhost:5001")
        with pytest.raises(DocpipeException, match="rejected the requested output formats"):
            client.submit_document(binary_content=b"data")


class TestBuildOptionsFormats:
    """Regression tests for #656: to_formats and additional_formats are merged without mutation."""

    def test_additional_formats_kept_with_explicit_to_formats(self):
        """additional_formats are appended to an explicit to_formats list."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        options = client._build_options({"additional_formats": ["json"], "to_formats": ["doctags"]})

        assert options["to_formats"] == ["md", "doctags", "json"]

    @pytest.mark.parametrize(
        ("options", "expected"),
        [
            ({"additional_formats": "json"}, ["md", "json"]),
            ({"to_formats": "doctags"}, ["md", "doctags"]),
            ({"to_formats": ("md", "doctags"), "additional_formats": ("json",)}, ["md", "doctags", "json"]),
        ],
        ids=["additional-string", "to-formats-string", "tuples"],
    )
    def test_single_string_is_one_format(self, options, expected):
        """A single string is one format, not split into characters."""
        client = DoclingServeClient(base_url="http://localhost:5001")

        assert client._build_options(options)["to_formats"] == expected

    @pytest.mark.parametrize("key", ["to_formats", "additional_formats"])
    def test_non_list_format_option_is_rejected(self, key):
        """A format option that is not a string or a list raises a clear ValueError."""
        client = DoclingServeClient(base_url="http://localhost:5001")

        with pytest.raises(ValueError, match=f"'{key}' must be a string or a list of strings, got int"):
            client._build_options({key: 5})

    def test_additional_formats_appended_to_default(self):
        """Without to_formats, additional_formats are appended to the default md."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        options = client._build_options({"additional_formats": ["json", "doctags"]})

        assert options["to_formats"] == ["md", "json", "doctags"]
        assert "additional_formats" not in options

    def test_formats_deduplicated_in_order(self):
        """Duplicates and empty entries are dropped; first occurrence order is kept."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        options = client._build_options(
            {"to_formats": ["doctags", "md", "doctags"], "additional_formats": ["md", "", "json", "doctags"]}
        )

        assert options["to_formats"] == ["doctags", "md", "json"]

    def test_caller_options_not_mutated(self):
        """The caller's dict and lists are unchanged, so reusing them gives the same result."""
        client = DoclingServeClient(base_url="http://localhost:5001")
        to_formats = ["doctags"]
        additional_formats = ["json"]
        caller_options = {"to_formats": to_formats, "additional_formats": additional_formats, "do_ocr": False}

        first = client._build_options(caller_options)
        second = client._build_options(caller_options)

        assert to_formats == ["doctags"]
        assert additional_formats == ["json"]
        assert caller_options == {"to_formats": ["doctags"], "additional_formats": ["json"], "do_ocr": False}
        assert first == second
        assert first["to_formats"] is not to_formats


class TestBuildOptionsVlmAndMultipart:
    """Tests for VLM option handling and JSON serialization of nested dicts."""

    def test_vlm_pipeline_omits_default_do_ocr(self):
        client = DoclingServeClient(base_url="http://localhost:5001")
        options = client._build_options({"pipeline": "vlm", "vlm_pipeline_preset": "chandra_ocr2"})

        assert options["pipeline"] == "vlm"
        assert options["vlm_pipeline_preset"] == "chandra_ocr2"
        assert "do_ocr" not in options

    def test_vlm_pipeline_preserves_explicit_do_ocr(self):
        client = DoclingServeClient(base_url="http://localhost:5001")
        options = client._build_options({"pipeline": "vlm", "do_ocr": False})

        assert options["pipeline"] == "vlm"
        assert options["do_ocr"] is False

    def test_nested_dict_options_are_json_serialized(self):
        client = DoclingServeClient(base_url="http://localhost:5001")
        model_api = {
            "url": "http://chandra-vllm:8000/v1/chat/completions",
            "params": {"model": "datalab-to/chandra-ocr-2"},
            "headers": {"Authorization": "Bearer secret"},
            "timeout": 300,
        }
        options = client._build_options(
            {
                "pipeline": "vlm",
                "enable_remote_services": True,
                "vlm_pipeline_model_api": model_api,
            }
        )

        serialized = options["vlm_pipeline_model_api"]
        assert isinstance(serialized, str)
        assert json.loads(serialized) == model_api

    def test_only_json_form_fields_are_json_serialized(self):
        client = DoclingServeClient(base_url="http://localhost:5001")
        model_api = {"url": "http://vllm:8000/v1/chat/completions", "timeout": 90}
        arbitrary_dict = {"nested": "value"}

        options = client._build_options(
            {
                "vlm_pipeline_model_api": model_api,
                "custom_dict_option": arbitrary_dict,
            }
        )

        assert isinstance(options["vlm_pipeline_model_api"], str)
        assert json.loads(options["vlm_pipeline_model_api"]) == model_api
        assert options["custom_dict_option"] == arbitrary_dict
        assert isinstance(options["custom_dict_option"], dict)

    @patch("docpipe.integrations.docling.client.RestClient")
    def test_submit_document_sends_json_serialized_vlm_model_api(self, mock_rest_client_class):
        mock_rest_client_instance = MagicMock()
        mock_rest_client_instance.call_rest_multipart.return_value = {"task_id": "vlm-task-1"}
        mock_rest_client_class.return_value = mock_rest_client_instance

        model_api = {
            "url": "http://chandra-vllm:8000/v1/chat/completions",
            "params": {"model": "chandra"},
            "timeout": 90,
        }
        client = DoclingServeClient(base_url="http://localhost:5001")
        task_id = client.submit_document(
            binary_content=b"%PDF-1.4",
            filename="doc.pdf",
            options={
                "pipeline": "vlm",
                "vlm_pipeline_preset": "chandra_ocr2",
                "enable_remote_services": True,
                "vlm_pipeline_model_api": model_api,
            },
        )

        assert task_id == "vlm-task-1"
        form_data = mock_rest_client_instance.call_rest_multipart.call_args.kwargs["form_data"]
        assert "do_ocr" not in form_data
        assert form_data["pipeline"] == "vlm"
        assert form_data["enable_remote_services"] is True
        assert isinstance(form_data["vlm_pipeline_model_api"], str)
        assert json.loads(form_data["vlm_pipeline_model_api"]) == model_api
