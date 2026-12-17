# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for password-protected document handling in the extract operator.

Covers the ``document_passwords`` configuration, encryption detection and in-memory
decryption, and how both extraction paths report documents that cannot be decrypted.
Encrypted fixtures are generated at test time so no secrets are checked in.
"""

import io
import logging
import sys
from typing import Any
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest
from pydantic import BaseModel

from docpipe.core.constants.constants import DocpipeConstants, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract import encrypted_documents
from docpipe.core.operators.extract.encrypted_documents import (
    DocumentDecryptor,
    DocumentPasswordsConfig,
    DocumentPasswordsConfigError,
)
from docpipe.core.operators.extract.ports.outbound.text_extraction import TextExtractionPort
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException

PASSWORD = "s3cret-Passw0rd"  # pragma: allowlist secret
WRONG_PASSWORD = "not-the-password"  # pragma: allowlist secret
ALL_PASSWORDS = (PASSWORD, WRONG_PASSWORD)


# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def _pdf(*, user_password: str | None = None, owner_password: str | None = None) -> bytes:
    """Build a one-page PDF, optionally encrypted with AES-256."""
    import pypdf

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if user_password is not None or owner_password is not None:
        writer.encrypt(user_password=user_password or "", owner_password=owner_password, algorithm="AES-256")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _encrypt_ooxml(*, data: bytes, password: str) -> bytes:
    from msoffcrypto.format.ooxml import OOXMLFile

    output = io.BytesIO()
    OOXMLFile(io.BytesIO(data)).encrypt(password, output)
    return output.getvalue()


def _docx(*, text: str = "quarterly figures", password: str | None = None) -> bytes:
    """Build a .docx with one paragraph, optionally encrypted."""
    import docx

    document = docx.Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    data = buffer.getvalue()
    return _encrypt_ooxml(data=data, password=password) if password else data


def _xlsx(*, password: str | None = None) -> bytes:
    """Build a .xlsx with one cell, optionally encrypted."""
    import openpyxl

    workbook = openpyxl.Workbook()
    workbook.active["A1"] = "budget"
    buffer = io.BytesIO()
    workbook.save(buffer)
    data = buffer.getvalue()
    return _encrypt_ooxml(data=data, password=password) if password else data


def _is_encrypted_pdf(data: bytes) -> bool:
    import pypdf

    return pypdf.PdfReader(io.BytesIO(data)).is_encrypted


def _decryptor(config: dict[str, Any] | None) -> DocumentDecryptor:
    return DocumentDecryptor(passwords_config=DocumentPasswordsConfig.from_config(config))


def _run_decrypt(*, decryptor: DocumentDecryptor, docs: list[tuple[str, str | None, bytes]]) -> list[dict[str, Any]]:
    """Run decrypt_content over (name, path, bytes) documents and return the tasks."""
    tasks = []
    for i, (name, path, data) in enumerate(docs):
        task: dict[str, Any] = {"idx": i, "doc_id": f"doc_{i}", "doc_name": name}
        task[OperatorConstants.Columns.BINARY_CONTENT] = data
        if path is not None:
            task[OperatorConstants.Columns.PATH] = path
        tasks.append(task)
    decryptor.decrypt_content(tasks=tasks)
    return tasks


def _failure_reason(task: dict[str, Any]) -> str | None:
    failed = task.get(DocumentDecryptor.FAILED_RESULT_KEY)
    return failed[OperatorConstants.Extraction.FAILURE_REASON] if failed else None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_config_none_means_no_passwords() -> None:
    config = DocumentPasswordsConfig.from_config(None)
    assert config.rules == []
    assert config.default == []


@pytest.mark.unit
def test_config_valid_input_parses_and_hides_values() -> None:
    config = DocumentPasswordsConfig.from_config(
        {"rules": [{"match": "*.pdf", "passwords": [PASSWORD]}], "default": ["vault://org/shared-key"]}
    )
    assert config.rules[0].passwords[0].get_secret_value() == PASSWORD
    assert PASSWORD not in repr(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("value", "expected_location"),
    [
        ({"unknown": [PASSWORD]}, "document_passwords.unknown"),
        ({"rules": [{"passwords": [PASSWORD]}]}, "document_passwords.rules[0].match"),
        ({"rules": [{"match": "", "passwords": [PASSWORD]}]}, "document_passwords.rules[0].match"),
        ({"rules": [{"match": "*.pdf", "passwords": []}]}, "document_passwords.rules[0].passwords"),
        ({"rules": [{"match": "*.pdf", "passwords": [PASSWORD, ""]}]}, "document_passwords.rules[0].passwords[1]"),
        (
            {"rules": [{"match": "*.pdf", "passwords": [PASSWORD], "note": PASSWORD}]},
            "document_passwords.rules[0].note",
        ),
        ({"default": [PASSWORD, 42]}, "document_passwords.default[1]"),
        ({"default": PASSWORD}, "document_passwords.default"),
        (PASSWORD, "document_passwords"),
    ],
)
def test_config_malformed_input_names_location_without_echoing_passwords(value: Any, expected_location: str) -> None:
    with pytest.raises(DocumentPasswordsConfigError) as exc_info:
        DocumentPasswordsConfig.from_config(value)

    assert any(message.startswith(f"{expected_location}:") for message in exc_info.value.messages)
    assert PASSWORD not in str(exc_info.value)
    assert exc_info.value.__cause__ is None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("value", "expected_location"),
    [
        ({"rules": [{"match": "*", "passwords": ["p"] * 11}]}, "document_passwords.rules[0].passwords"),
        ({"default": ["p"] * 11}, "document_passwords.default"),
    ],
)
def test_config_rejects_more_than_ten_candidates(value: Any, expected_location: str) -> None:
    with pytest.raises(DocumentPasswordsConfigError) as exc_info:
        DocumentPasswordsConfig.from_config(value)
    assert any(message.startswith(f"{expected_location}:") for message in exc_info.value.messages)


@pytest.mark.unit
def test_config_accepts_exactly_ten_candidates() -> None:
    config = DocumentPasswordsConfig.from_config({"default": ["p"] * 10})
    assert len(config.default) == 10


@pytest.mark.unit
def test_plain_text_password_locations_ignores_vault_references_and_placeholder() -> None:
    config = DocumentPasswordsConfig.from_config(
        {
            "rules": [
                {"match": "a*", "passwords": ["vault://org/a", PASSWORD]},
                {"match": "b*", "passwords": [DocpipeConstants.VALIDATION_SECRET_SENTINEL]},
            ],
            "default": [WRONG_PASSWORD],
        }
    )
    assert config.plain_text_password_locations() == [
        "document_passwords.rules[0].passwords[1]",
        "document_passwords.default[0]",
    ]


@pytest.mark.unit
def test_candidates_first_matching_rule_wins() -> None:
    config = DocumentPasswordsConfig.from_config(
        {"rules": [{"match": "*.pdf", "passwords": ["a"]}, {"match": "report*", "passwords": ["b"]}]}
    )
    candidates = config.candidates_for(name="report.pdf", path=None)
    assert [c.get_secret_value() for c in candidates] == ["a"]


@pytest.mark.unit
def test_candidates_match_on_path() -> None:
    config = DocumentPasswordsConfig.from_config({"rules": [{"match": "*/finance/*", "passwords": ["a"]}]})
    candidates = config.candidates_for(name="report.pdf", path="s3://finance/q1/report.pdf")
    assert [c.get_secret_value() for c in candidates] == ["a"]


@pytest.mark.unit
@pytest.mark.parametrize("path", ["C:\\data\\finance\\report.pdf", "C:/data/finance/report.pdf"])
def test_candidates_match_windows_style_path_with_posix_pattern(path: str) -> None:
    config = DocumentPasswordsConfig.from_config({"rules": [{"match": "*/finance/*", "passwords": ["a"]}]})
    candidates = config.candidates_for(name="report.pdf", path=path)
    assert [c.get_secret_value() for c in candidates] == ["a"]


@pytest.mark.unit
def test_candidates_pattern_is_not_rewritten_and_name_is_matched_as_is() -> None:
    config = DocumentPasswordsConfig.from_config({"rules": [{"match": "*\\finance\\*", "passwords": ["a"]}]})
    assert config.candidates_for(name="report.pdf", path="C:\\data\\finance\\report.pdf") == []


@pytest.mark.unit
def test_candidates_match_on_name_regardless_of_path() -> None:
    config = DocumentPasswordsConfig.from_config({"rules": [{"match": "budget_*.xlsx", "passwords": ["a"]}]})
    candidates = config.candidates_for(name="budget_2024.xlsx", path="/data/elsewhere/budget_2024.xlsx")
    assert [c.get_secret_value() for c in candidates] == ["a"]


@pytest.mark.unit
def test_candidates_same_name_in_different_folders() -> None:
    config = DocumentPasswordsConfig.from_config(
        {"rules": [{"match": "*/hr/*", "passwords": ["hr"]}, {"match": "*/finance/*", "passwords": ["fin"]}]}
    )
    hr = config.candidates_for(name="report.pdf", path="/data/hr/report.pdf")
    finance = config.candidates_for(name="report.pdf", path="/data/finance/report.pdf")
    assert [c.get_secret_value() for c in hr] == ["hr"]
    assert [c.get_secret_value() for c in finance] == ["fin"]


@pytest.mark.unit
def test_candidates_match_is_case_sensitive_whole_string() -> None:
    config = DocumentPasswordsConfig.from_config({"rules": [{"match": "*.PDF", "passwords": ["a"]}]})
    assert config.candidates_for(name="report.pdf", path=None) == []
    config = DocumentPasswordsConfig.from_config({"rules": [{"match": "finance/*", "passwords": ["a"]}]})
    assert config.candidates_for(name="x.pdf", path="/data/finance/x.pdf") == []


@pytest.mark.unit
def test_candidates_fall_back_to_default() -> None:
    config = DocumentPasswordsConfig.from_config(
        {"rules": [{"match": "*.docx", "passwords": ["a"]}], "default": ["shared"]}
    )
    candidates = config.candidates_for(name="report.pdf", path=None)
    assert [c.get_secret_value() for c in candidates] == ["shared"]


# ---------------------------------------------------------------------------
# PDF detection and decryption
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_pdf_decrypted_with_first_working_candidate() -> None:
    decryptor = _decryptor({"default": [WRONG_PASSWORD, PASSWORD]})
    original = _pdf(user_password=PASSWORD)
    tasks = _run_decrypt(decryptor=decryptor, docs=[("a.pdf", None, original)])

    decrypted = tasks[0][OperatorConstants.Columns.BINARY_CONTENT]
    assert _failure_reason(tasks[0]) is None
    assert decrypted != original
    assert not _is_encrypted_pdf(decrypted)


@pytest.mark.unit
def test_pdf_without_candidates_fails_with_password_required() -> None:
    tasks = _run_decrypt(decryptor=_decryptor(None), docs=[("a.pdf", None, _pdf(user_password=PASSWORD))])

    failed = tasks[0][DocumentDecryptor.FAILED_RESULT_KEY]
    assert failed[OperatorConstants.Extraction.SUCCESS] is False
    assert failed[OperatorConstants.Extraction.FAILURE_REASON] == OperatorConstants.Extraction.PASSWORD_REQUIRED
    assert failed[OperatorConstants.Extraction.ERROR].startswith(OperatorConstants.Extraction.PASSWORD_REQUIRED)


@pytest.mark.unit
def test_pdf_with_only_wrong_candidates_fails_with_password_incorrect() -> None:
    decryptor = _decryptor({"default": [WRONG_PASSWORD]})
    tasks = _run_decrypt(decryptor=decryptor, docs=[("a.pdf", None, _pdf(user_password=PASSWORD))])

    failed = tasks[0][DocumentDecryptor.FAILED_RESULT_KEY]
    assert failed[OperatorConstants.Extraction.FAILURE_REASON] == OperatorConstants.Extraction.PASSWORD_INCORRECT
    assert failed[OperatorConstants.Extraction.ERROR].startswith(OperatorConstants.Extraction.PASSWORD_INCORRECT)
    assert all(password not in failed[OperatorConstants.Extraction.ERROR] for password in ALL_PASSWORDS)


@pytest.mark.unit
def test_pdf_rule_matched_on_path_is_used() -> None:
    decryptor = _decryptor({"rules": [{"match": "*/finance/*", "passwords": [PASSWORD]}], "default": [WRONG_PASSWORD]})
    tasks = _run_decrypt(
        decryptor=decryptor,
        docs=[
            ("report.pdf", "/data/finance/report.pdf", _pdf(user_password=PASSWORD)),
            ("report.pdf", "/data/hr/report.pdf", _pdf(user_password=PASSWORD)),
        ],
    )
    assert _failure_reason(tasks[0]) is None
    assert _failure_reason(tasks[1]) == OperatorConstants.Extraction.PASSWORD_INCORRECT


@pytest.mark.unit
def test_owner_password_only_pdf_passes_through_unchanged() -> None:
    original = _pdf(owner_password=PASSWORD)
    tasks = _run_decrypt(decryptor=_decryptor(None), docs=[("a.pdf", None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_owner_password_pdf_with_extraction_denied_still_extracts_text() -> None:
    """PDFium and Docling do not enforce permission flags, so no special handling is needed.

    If an upgrade starts honouring them, this fails and the design (Decision 4) must be revisited.
    """
    import pypdf
    from pypdf.constants import UserAccessPermissions

    original = _pdf()
    writer = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(original)))
    writer.encrypt(
        user_password="", owner_password=PASSWORD, permissions_flag=UserAccessPermissions(0), algorithm="AES-256"
    )
    buffer = io.BytesIO()
    writer.write(buffer)
    restricted = buffer.getvalue()

    tasks = _run_decrypt(decryptor=_decryptor(None), docs=[("a.pdf", None, restricted)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is restricted
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(restricted)
    try:
        assert len(document) == 1
    finally:
        document.close()


@pytest.mark.unit
def test_unencrypted_pdf_matched_by_rule_passes_through_unchanged() -> None:
    original = _pdf()
    tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("a.pdf", None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_encrypted_pdf_detected_by_header_without_pdf_extension() -> None:
    tasks = _run_decrypt(decryptor=_decryptor(None), docs=[("scan", None, _pdf(user_password=PASSWORD))])
    assert _failure_reason(tasks[0]) == OperatorConstants.Extraction.PASSWORD_REQUIRED


@pytest.mark.unit
def test_unreadable_pdf_passes_through_for_extraction_to_report() -> None:
    original = b"%PDF-1.7 /Encrypt this is not a real pdf"
    tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("a.pdf", None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_pdf_check_uses_docling_pdfium_lock() -> None:
    from docling.utils.locks import pypdfium2_lock

    assert DocumentDecryptor._pdfium_lock() is pypdfium2_lock


# ---------------------------------------------------------------------------
# OOXML detection and decryption
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_docx_decrypted_with_configured_password() -> None:
    import docx

    decryptor = _decryptor({"rules": [{"match": "*.docx", "passwords": [WRONG_PASSWORD, PASSWORD]}]})
    tasks = _run_decrypt(decryptor=decryptor, docs=[("w.docx", None, _docx(password=PASSWORD))])

    assert _failure_reason(tasks[0]) is None
    decrypted = tasks[0][OperatorConstants.Columns.BINARY_CONTENT]
    assert docx.Document(io.BytesIO(decrypted)).paragraphs[0].text == "quarterly figures"


@pytest.mark.unit
def test_xlsx_decrypted_with_configured_password() -> None:
    import openpyxl

    tasks = _run_decrypt(
        decryptor=_decryptor({"default": [PASSWORD]}), docs=[("b.xlsx", None, _xlsx(password=PASSWORD))]
    )

    assert _failure_reason(tasks[0]) is None
    decrypted = tasks[0][OperatorConstants.Columns.BINARY_CONTENT]
    assert openpyxl.load_workbook(io.BytesIO(decrypted)).active["A1"].value == "budget"


@pytest.mark.unit
def test_docx_without_candidates_fails_with_password_required() -> None:
    tasks = _run_decrypt(decryptor=_decryptor(None), docs=[("w.docx", None, _docx(password=PASSWORD))])
    assert _failure_reason(tasks[0]) == OperatorConstants.Extraction.PASSWORD_REQUIRED


@pytest.mark.unit
def test_docx_with_wrong_candidates_fails_with_password_incorrect() -> None:
    decryptor = _decryptor({"default": [WRONG_PASSWORD]})
    tasks = _run_decrypt(decryptor=decryptor, docs=[("w.docx", None, _docx(password=PASSWORD))])
    assert _failure_reason(tasks[0]) == OperatorConstants.Extraction.PASSWORD_INCORRECT


@pytest.mark.unit
def test_unencrypted_docx_passes_through_unchanged() -> None:
    original = _docx()
    tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("w.docx", None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_encrypted_docx_without_library_fails_with_decryption_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _docx(password=PASSWORD)
    monkeypatch.setitem(sys.modules, "msoffcrypto", None)
    monkeypatch.setitem(sys.modules, "msoffcrypto.exceptions", None)

    tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("w.docx", None, data)])

    failed = tasks[0][DocumentDecryptor.FAILED_RESULT_KEY]
    assert failed[OperatorConstants.Extraction.FAILURE_REASON] == OperatorConstants.Extraction.DECRYPTION_UNAVAILABLE
    assert "docling-pipelines-slim[extract]" in failed[OperatorConstants.Extraction.ERROR]


@pytest.mark.unit
def test_ole_file_without_encrypted_package_passes_through_without_library(monkeypatch: pytest.MonkeyPatch) -> None:
    original = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512
    monkeypatch.setitem(sys.modules, "msoffcrypto", None)
    monkeypatch.setitem(sys.modules, "msoffcrypto.exceptions", None)

    tasks = _run_decrypt(decryptor=_decryptor(None), docs=[("legacy.docx", None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_unsupported_office_encryption_scheme_fails_with_decryption_unavailable() -> None:
    import msoffcrypto
    from msoffcrypto.exceptions import DecryptionError

    data = _docx(password=PASSWORD)
    with patch.object(msoffcrypto, "OfficeFile", side_effect=DecryptionError("Unsupported EncryptionInfo version")):
        tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("w.docx", None, data)])

    assert _failure_reason(tasks[0]) == OperatorConstants.Extraction.DECRYPTION_UNAVAILABLE


@pytest.mark.unit
@pytest.mark.parametrize("name", ["image.png", "notes.html", "audio.mp3", "data.csv"])
def test_unsupported_formats_pass_through_unchanged(name: str) -> None:
    original = b"/Encrypt \xd0\xcf\x11\xe0 not a pdf"
    tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[(name, None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_tasks_with_fetch_errors_are_left_alone() -> None:
    task = {"idx": 0, "doc_id": "doc_0", "doc_name": "a.pdf", "error": "fetch failed"}
    _decryptor(None).decrypt_content(tasks=[task])
    assert task == {"idx": 0, "doc_id": "doc_0", "doc_name": "a.pdf", "error": "fetch failed"}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("truncated.pdf", b"%PDF-1.7\n/Encrypt 5 0 R\n1 0 obj\n<<"),
        ("garbage.pdf", b"%PDF-1.7 /Encrypt " + bytes(range(256))),
        ("truncated.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 40),
        ("garbage.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(range(256)) * 4),
    ],
)
def test_malformed_documents_pass_through_without_failing_the_batch(name: str, data: bytes) -> None:
    """A corrupt document must not abort decryption for the rest of the batch."""
    good = _pdf(user_password=PASSWORD)
    tasks = _run_decrypt(
        decryptor=_decryptor({"default": [PASSWORD]}),
        docs=[(name, None, data), ("good.pdf", None, good)],
    )

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] == data
    assert not _is_encrypted_pdf(tasks[1][OperatorConstants.Columns.BINARY_CONTENT])


@pytest.mark.unit
@pytest.mark.parametrize("error", [ValueError("boom"), TypeError("boom"), OSError("boom"), RuntimeError("boom")])
def test_unexpected_decryption_errors_pass_the_document_through(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Any exception outside the expected types degrades to pass-through, never a batch failure."""
    original = _pdf(user_password=PASSWORD)

    def _raise(*args: Any, **kwargs: Any) -> bytes:
        raise error

    monkeypatch.setattr(DocumentDecryptor, "_decrypt_pdf", _raise)
    tasks = _run_decrypt(
        decryptor=_decryptor({"default": [PASSWORD]}),
        docs=[("a.pdf", None, original), ("b.pdf", None, original)],
    )

    assert [_failure_reason(task) for task in tasks] == [None, None]
    assert all(task[OperatorConstants.Columns.BINARY_CONTENT] is original for task in tasks)


@pytest.mark.unit
def test_unexpected_decryption_error_log_omits_message_and_traceback(caplog: pytest.LogCaptureFixture) -> None:
    def _raise(*args: Any, **kwargs: Any) -> bytes:
        raise ValueError(f"detail with {PASSWORD}")

    with patch.object(DocumentDecryptor, "_decrypt_pdf", _raise), caplog.at_level(logging.DEBUG):
        _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("a.pdf", None, b"%PDF-")])

    assert "ValueError" in caplog.text
    assert PASSWORD not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.unit
def test_success_log_does_not_reveal_which_candidate_matched() -> None:
    decryptor = _decryptor({"default": [WRONG_PASSWORD, "another-wrong", PASSWORD]})  # pragma: allowlist secret
    records: list[logging.LogRecord] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Collect(level=logging.DEBUG)
    encrypted_documents.logger.addHandler(handler)
    try:
        _run_decrypt(
            decryptor=decryptor,
            docs=[("a.pdf", None, _pdf(user_password=PASSWORD)), ("w.docx", None, _docx(password=PASSWORD))],
        )
    finally:
        encrypted_documents.logger.removeHandler(handler)

    messages = [record.getMessage() for record in records if "Decrypted" in record.getMessage()]
    assert len(messages) == 2
    assert all("candidate" not in message for message in messages)


@pytest.mark.unit
def test_remembered_winner_is_tried_first_for_later_documents_of_the_rule() -> None:
    candidates = [f"wrong-{i}" for i in range(4)] + [PASSWORD]  # pragma: allowlist secret
    decryptor = _decryptor({"rules": [{"match": "*.pdf", "passwords": candidates}]})
    attempts: list[str] = []
    import pypdfium2 as pdfium

    real_open = pdfium.PdfDocument

    def _recording_open(data: Any, password: str | None = None, **kwargs: Any) -> Any:
        if password is not None:
            attempts.append(password)
        return real_open(data, password=password, **kwargs)

    with patch.object(pdfium, "PdfDocument", side_effect=_recording_open):
        _run_decrypt(decryptor=decryptor, docs=[("a.pdf", None, _pdf(user_password=PASSWORD))])
        first_run = list(attempts)
        attempts.clear()
        _run_decrypt(decryptor=decryptor, docs=[("b.pdf", None, _pdf(user_password=PASSWORD))])

    assert first_run == candidates
    assert attempts == [PASSWORD]


@pytest.mark.unit
def test_remembered_winner_falls_through_when_it_stops_working() -> None:
    decryptor = _decryptor({"default": [WRONG_PASSWORD, PASSWORD]})
    _run_decrypt(decryptor=decryptor, docs=[("a.pdf", None, _pdf(user_password=PASSWORD))])
    other = "another-pass"  # pragma: allowlist secret
    tasks = _run_decrypt(decryptor=decryptor, docs=[("b.pdf", None, _pdf(user_password=other))])
    assert _failure_reason(tasks[0]) == OperatorConstants.Extraction.PASSWORD_INCORRECT

    tasks = _run_decrypt(decryptor=decryptor, docs=[("c.pdf", None, _pdf(user_password=WRONG_PASSWORD))])
    assert _failure_reason(tasks[0]) is None


@pytest.mark.unit
def test_remembered_winners_are_kept_per_rule() -> None:
    decryptor = _decryptor(
        {
            "rules": [
                {"match": "*/hr/*", "passwords": [WRONG_PASSWORD, PASSWORD]},
                {"match": "*/finance/*", "passwords": [PASSWORD, WRONG_PASSWORD]},
            ]
        }
    )
    _run_decrypt(decryptor=decryptor, docs=[("a.pdf", "/data/hr/a.pdf", _pdf(user_password=PASSWORD))])

    assert decryptor._winners == {0: 1}
    _run_decrypt(decryptor=decryptor, docs=[("b.pdf", "/data/finance/b.pdf", _pdf(user_password=WRONG_PASSWORD))])
    assert decryptor._winners == {0: 1, 1: 1}


@pytest.mark.unit
def test_zip_based_office_file_exits_at_the_signature_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unencrypted OOXML is a zip, so the OLE signature check ends it before any OOXML handling runs."""
    original = _docx()
    assert not original.startswith(encrypted_documents._OLE_SIGNATURE)

    def _must_not_run(*args: Any, **kwargs: Any) -> bytes:
        raise AssertionError("OOXML handling (including the EncryptedPackage scan) must not run for zip files")

    monkeypatch.setattr(DocumentDecryptor, "_decrypt_ooxml", _must_not_run)

    tasks = _run_decrypt(decryptor=_decryptor({"default": [PASSWORD]}), docs=[("w.docx", None, original)])

    assert _failure_reason(tasks[0]) is None
    assert tasks[0][OperatorConstants.Columns.BINARY_CONTENT] is original


@pytest.mark.unit
def test_get_future_for_decryption_failure_only_for_failed_tasks() -> None:
    assert DocumentDecryptor.get_future_for_decryption_failure(task={"idx": 0}) is None

    failed = {OperatorConstants.Extraction.SUCCESS: False}
    future = DocumentDecryptor.get_future_for_decryption_failure(task={DocumentDecryptor.FAILED_RESULT_KEY: failed})
    assert future is not None
    assert future.done()
    assert future.result() is failed


@pytest.mark.unit
def test_decryption_never_logs_passwords(caplog: pytest.LogCaptureFixture) -> None:
    decryptor = _decryptor({"rules": [{"match": "*", "passwords": [WRONG_PASSWORD, PASSWORD]}]})
    handler_records: list[logging.LogRecord] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            handler_records.append(record)

    handler = _Collect(level=logging.DEBUG)
    encrypted_documents.logger.addHandler(handler)
    try:
        _run_decrypt(
            decryptor=decryptor,
            docs=[
                ("a.pdf", None, _pdf(user_password=PASSWORD)),
                ("b.pdf", None, _pdf(user_password="other")),  # pragma: allowlist secret
                ("w.docx", None, _docx(password=PASSWORD)),
            ],
        )
    finally:
        encrypted_documents.logger.removeHandler(handler)

    assert handler_records
    logged = " ".join(record.getMessage() for record in handler_records)
    assert all(password not in logged for password in ALL_PASSWORDS)


# ---------------------------------------------------------------------------
# Sequential path: TextExtractionPort
# ---------------------------------------------------------------------------


class _RecordingAdapter(TextExtractionPort):
    """Text extraction adapter that records the bytes it receives."""

    ADAPTER_NAME = "recording"
    ADAPTER_DISPLAY_NAME = "Recording Adapter"

    def __init__(self, *, config: dict[str, Any]) -> None:
        super().__init__(config=config)
        self.received: dict[str, bytes] = {}

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        return BaseModel

    def extract_single_document(self, *, file_path: str, binary_content: bytes, **kwargs: Any) -> dict[str, Any]:
        self.received[file_path] = binary_content
        return {
            OperatorConstants.Extraction.SUCCESS: True,
            OperatorConstants.Columns.DOC_COLUMN_DEFAULT: f"text of {file_path}",
            OperatorConstants.Metadata.METADATA: {"page_count": 1},
        }


def _mixed_table() -> pa.Table:
    """One unencrypted PDF, one encrypted PDF with a configured password, one without."""
    return pa.table(
        {
            "id": ["plain", "known", "unknown"],
            "name": ["plain.pdf", "known.pdf", "unknown.pdf"],
            "path": ["/data/plain.pdf", "/data/finance/known.pdf", "/data/hr/unknown.pdf"],
            "binary_content": [_pdf(), _pdf(user_password=PASSWORD), _pdf(user_password=PASSWORD)],
        }
    )


_FINANCE_ONLY = {"rules": [{"match": "*/finance/*", "passwords": [WRONG_PASSWORD, PASSWORD]}]}


@pytest.mark.unit
def test_port_mixed_batch_decrypts_and_reports_recoverable_failure() -> None:
    adapter = _RecordingAdapter(config={"doc_column": "content", "max_workers": 2})
    adapter.document_decryptor = _decryptor(_FINANCE_ONLY)
    table = _mixed_table()
    original_bytes = table.column("binary_content").to_pylist()
    metadata = {
        Metrics.External.PROCESSED_DOCS: 0,
        Metrics.External.FAILED_DOCS: [],
        Metrics.External.FAILED_DOCS_COUNT: 0,
    }

    result_tables, result_meta = adapter.transform(table=table, metadata=metadata)

    output = result_tables[0]
    assert output.num_rows == 2
    assert sorted(output.column("name").to_pylist()) == ["known.pdf", "plain.pdf"]
    assert result_meta[Metrics.External.PROCESSED_DOCS] == 2
    assert result_meta[Metrics.External.FAILED_DOCS_COUNT] == 1
    failed = result_meta[Metrics.External.FAILED_DOCS][0]
    assert failed["name"] == "unknown.pdf"
    assert failed["reason"].startswith(OperatorConstants.Extraction.PASSWORD_REQUIRED)
    assert "future flow executions" not in failed["reason"]
    assert Metrics.Internal.NON_RECOVERABLE_DOCS_TABLE not in result_meta

    # The adapter got plain bytes for the decrypted document and never saw the failed one
    assert not _is_encrypted_pdf(adapter.received["known.pdf"])
    assert adapter.received["plain.pdf"] == original_bytes[0]
    assert "unknown.pdf" not in adapter.received

    # The input table is untouched and nothing secret reaches the outputs
    assert table.column("binary_content").to_pylist() == original_bytes
    rendered = repr(result_meta) + repr(output.to_pylist())
    assert all(password not in rendered for password in ALL_PASSWORDS)


@pytest.mark.unit
def test_port_without_decryptor_passes_bytes_through() -> None:
    adapter = _RecordingAdapter(config={"doc_column": "content", "max_workers": 1})
    encrypted = _pdf(user_password=PASSWORD)
    table = pa.table({"id": ["a"], "name": ["a.pdf"], "binary_content": [encrypted]})
    metadata = {
        Metrics.External.PROCESSED_DOCS: 0,
        Metrics.External.FAILED_DOCS: [],
        Metrics.External.FAILED_DOCS_COUNT: 0,
    }

    adapter.transform(table=table, metadata=metadata)

    assert adapter.received["a.pdf"] == encrypted


# ---------------------------------------------------------------------------
# ExtractOperator: configuration, validation, metadata and streaming path
# ---------------------------------------------------------------------------


def _operator_config(**extra: Any) -> dict[str, Any]:
    return {"text_extraction": {"provider": "docling_library"}, **extra}


@pytest.mark.unit
def test_operator_warns_when_passwords_configured_and_storage_is_persistent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A one-time WARNING is emitted at init when passwords are set and storage is not in-memory."""
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    config = _operator_config(
        document_passwords={"default": [PASSWORD]},
        data_storage_type="local",
    )
    with caplog.at_level(logging.WARNING):
        ExtractOperator(config=config)

    assert any(
        "document_passwords" in r.message and "without re-encryption" in r.message
        for r in caplog.records
        if r.levelno == logging.WARNING
    )
    assert PASSWORD not in caplog.text


@pytest.mark.unit
def test_operator_no_warning_when_storage_is_in_memory(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No persistent-storage warning when intermediate storage is in-memory."""
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    config = _operator_config(
        document_passwords={"default": [PASSWORD]},
        data_storage_type="memory",
    )
    with caplog.at_level(logging.WARNING):
        ExtractOperator(config=config)

    assert not any(
        "document_passwords" in r.message and "without re-encryption" in r.message
        for r in caplog.records
        if r.levelno == logging.WARNING
    )


@pytest.mark.unit
def test_operator_attaches_decryptor_to_text_adapter() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    operator = ExtractOperator(config=_operator_config(document_passwords={"default": [PASSWORD]}))

    assert operator.text_adapter.document_decryptor is operator.document_decryptor
    assert operator.document_passwords_config.default[0].get_secret_value() == PASSWORD


@pytest.mark.unit
def test_operator_detects_encryption_without_configuration() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    operator = ExtractOperator(config=_operator_config())

    assert operator.text_adapter.document_decryptor is operator.document_decryptor
    assert operator.document_passwords_config.rules == []


@pytest.mark.unit
def test_operator_rejects_malformed_passwords_without_echoing_them() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    with pytest.raises(FlowExecutionFailedException) as exc_info:
        ExtractOperator(config=_operator_config(document_passwords={"rules": [{"passwords": [PASSWORD]}]}))

    assert "document_passwords.rules[0].match" in str(exc_info.value)
    assert PASSWORD not in str(exc_info.value)


@pytest.mark.unit
def test_operator_stores_parse_errors_during_validation_and_validate_reports_them() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    operator = ExtractOperator(
        config=_operator_config(
            document_passwords={"rules": [{"passwords": [PASSWORD]}]}, **{DocpipeConstants.VALIDATING_FLOW: True}
        )
    )
    errors: list[Any] = []
    operator.validate(errors, [], ["content"])

    assert any(str(e).startswith("document_passwords.rules[0].match:") for e in errors)
    assert PASSWORD not in str(errors)


@pytest.mark.unit
def test_flow_validator_reports_malformed_passwords_as_field_level_error() -> None:
    """FlowValidator builds the operator before validate(); malformed config must not become a generic alert."""
    from docpipe.core.orchestration.flow_validator import FlowValidator, ValidateStepResults
    from docpipe.core.orchestration.orchestrator_factory import OrchestratorFactory

    validator = FlowValidator(orchestrator=OrchestratorFactory.create_orchestrator(orchestrator_name="python"))
    results = ValidateStepResults(available_features={}, errors=[], warnings=[])
    op_def = {
        "id": "extract-1",
        "name": "extract_documents",
        "operator": "extract_operator",
        "config": {
            "text_extraction": {"provider": "docling_library"},
            "document_passwords": {"rules": [{"passwords": ["vault://org/key", PASSWORD]}]},
        },
        "input_edges": [],
        "output_edges": [],
    }

    validator._validate_node(
        op_def=op_def, prev_result=None, global_config={}, validate_results=results, session_info=None
    )

    rendered = " ".join(str(e) for e in results.errors)
    assert "document_passwords.rules[0].match" in rendered
    assert "OPERATOR_VALIDATION_FAILED" not in rendered
    assert PASSWORD not in rendered


@pytest.mark.unit
def test_flow_validator_fails_a_flow_with_a_plain_text_password() -> None:
    """A plain-text password is a validation error, so the flow is invalid; a vault reference alone is not."""
    from docpipe.core.orchestration.flow_validator import FlowValidator, ValidateStepResults
    from docpipe.core.orchestration.orchestrator_factory import OrchestratorFactory

    validator = FlowValidator(orchestrator=OrchestratorFactory.create_orchestrator(orchestrator_name="python"))

    def validate(passwords: list[str]) -> ValidateStepResults:
        results = ValidateStepResults(available_features={}, errors=[], warnings=[])
        op_def = {
            "id": "extract-1",
            "name": "extract_documents",
            "operator": "extract_operator",
            "config": {
                "text_extraction": {"provider": "docling_library"},
                "document_passwords": {"rules": [{"match": "*.pdf", "passwords": passwords}]},
            },
            "input_edges": [],
            "output_edges": [],
        }
        validator._validate_node(
            op_def=op_def, prev_result=None, global_config={}, validate_results=results, session_info=None
        )
        return results

    rejected = validate(["vault://org/key", PASSWORD])
    rendered = " ".join(str(e) for e in rejected.errors)
    assert "document_passwords.rules[0].passwords[1]" in rendered
    assert "plain-text password" in rendered
    assert PASSWORD not in rendered + " ".join(str(w) for w in rejected.warnings)

    accepted = validate(["vault://org/key"])
    assert not any("plain-text password" in str(e) for e in accepted.errors)


@pytest.mark.unit
def test_operator_validate_rejects_plain_text_passwords() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    operator = ExtractOperator(
        config=_operator_config(
            document_passwords={
                "rules": [{"match": "*.pdf", "passwords": [DocpipeConstants.VALIDATION_SECRET_SENTINEL]}],
                "default": [PASSWORD],
            }
        )
    )
    errors: list[Any] = []
    warnings: list[Any] = []
    operator.validate(errors, warnings, ["content"])

    password_errors = [e for e in errors if "plain-text password" in str(e)]
    assert len(password_errors) == 1
    assert "document_passwords.default[0]" in str(password_errors[0])
    assert "vault://" in str(password_errors[0])
    assert PASSWORD not in str(errors) + str(warnings)
    assert not any("plain-text password" in str(w) for w in warnings)


@pytest.mark.unit
def test_operator_validate_accepts_vault_references() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    # FlowValidator replaces every vault:// reference with the sentinel before the operator is built,
    # and construction resolves any reference that is left, so validate() only ever sees the sentinel.
    operator = ExtractOperator(
        config={
            **_operator_config(document_passwords={"default": [DocpipeConstants.VALIDATION_SECRET_SENTINEL]}),
            DocpipeConstants.VALIDATING_FLOW: True,
        },
    )
    errors: list[Any] = []
    warnings: list[Any] = []
    operator.validate(errors, warnings, ["content"])

    assert not any("plain-text password" in str(m) for m in [*errors, *warnings])


@pytest.mark.unit
def test_operator_declares_password_paths_secret_capable() -> None:
    """The secret resolver only accepts vault:// references in declared fields."""
    from docpipe.core.operators.extract.extract_operator import ExtractOperator
    from docpipe.core.operators.secret_fields import effective_secret_fields, is_covered

    fields = effective_secret_fields(metadata=ExtractOperator.get_metadata())

    assert is_covered(path="document_passwords.rules.0.passwords.0", fields=fields)
    assert is_covered(path="document_passwords.rules.3.passwords.9", fields=fields)
    assert is_covered(path="document_passwords.default.0", fields=fields)


@pytest.mark.unit
def test_resolved_secret_values_are_accepted_as_passwords() -> None:
    """The resolver hands over opaque SecretValue objects in place of vault:// references."""
    from docpipe.integrations.secrets.secret_value import SecretValue

    config = DocumentPasswordsConfig.from_config(
        {
            "rules": [{"match": "*.pdf", "passwords": [SecretValue(value="resolved-1"), PASSWORD]}],
            "default": [SecretValue(value="resolved-2")],
        }
    )

    assert [p.get_secret_value() for p in config.rules[0].passwords] == ["resolved-1", PASSWORD]
    assert [p.get_secret_value() for p in config.default] == ["resolved-2"]
    assert "resolved-1" not in repr(config)


@pytest.mark.unit
def test_operator_accepts_resolved_secret_value_passwords() -> None:
    """ExtractOperator works when document_passwords contains resolved SecretValue objects.

    ``prepare_operator_config`` replaces ``vault://`` references with ``SecretValue`` objects
    before the operator constructor runs. ``DocumentPasswordsConfig.from_config`` calls
    ``reveal_value`` before passing the dict to Pydantic, so ``SecretValue`` items are
    unwrapped correctly and no ``ValidationError`` is raised.
    """
    from docpipe.core.operators.extract.extract_operator import ExtractOperator
    from docpipe.integrations.secrets.secret_value import SecretValue

    config = _operator_config(
        document_passwords={
            "rules": [{"match": "*.pdf", "passwords": [SecretValue(value="vault-secret")]}],
            "default": [SecretValue(value="vault-default")],
        }
    )
    operator = ExtractOperator(config=config)

    assert operator.document_passwords_config.rules[0].passwords[0].get_secret_value() == "vault-secret"
    assert operator.document_passwords_config.default[0].get_secret_value() == "vault-default"
    # The raw secret does not appear anywhere in the operator's repr or the config model repr.
    assert "vault-secret" not in repr(operator.document_passwords_config)
    assert "vault-default" not in repr(operator.document_passwords_config)


@pytest.mark.unit
def test_flow_validator_placeholder_matches_shared_constant() -> None:
    from docpipe.core.orchestration.flow_validator import FlowValidator

    sanitized = FlowValidator._sanitize_vault_refs_for_validation({"default": ["vault://org/key"]})
    assert sanitized == {"default": [DocpipeConstants.VALIDATION_SECRET_SENTINEL]}


@pytest.mark.unit
def test_operator_metadata_marks_document_passwords_sensitive() -> None:
    from docpipe.core.operators.extract.extract_operator import ExtractOperator

    attributes = ExtractOperator.get_metadata()[OperatorConstants.Config.ATTRIBUTES]
    attribute = attributes[OperatorConstants.Config.DOCUMENT_PASSWORDS]

    assert attribute[OperatorConstants.Config.REQUIRED] is False
    assert attribute[OperatorConstants.Config.SENSITIVE] is True


def _streaming_operator(*, document_passwords: dict[str, Any] | None) -> Any:
    """ExtractOperator with a mocked LiteLLM entity adapter that reads document bytes."""
    from docpipe.core.operators.extract.extract_operator import ExtractOperator
    from docpipe.integrations.litellm.client import LiteLLMLLMClient

    config = _operator_config(
        entity_extraction={
            "provider": "litellm",
            "provider_config": {
                "model_id": "openai/llama3.2",
                "api_base": "http://localhost:11434/v1",
                "api_key": "test",  # pragma: allowlist secret
            },
            "custom_schema": {"title": "string"},
        },
        max_workers=2,
    )
    if document_passwords is not None:
        config[OperatorConstants.Config.DOCUMENT_PASSWORDS] = document_passwords
    with patch.object(LiteLLMLLMClient, "__init__", return_value=None):
        operator = ExtractOperator(config=config)

    received: dict[str, bytes] = {}

    def _extract(*, file_path: str, binary_content: bytes, **kwargs: Any) -> dict[str, Any]:
        received[file_path] = binary_content
        return {"success": True, "content": f"text of {file_path}", "metadata": {"page_count": 1}}

    operator.text_adapter.extract_single_document = MagicMock(side_effect=_extract)
    operator.entity_adapter.requires_binary_content = True
    operator.entity_adapter.supported_extensions = frozenset({".pdf"})
    operator.entity_adapter.extract_entities_single = MagicMock(
        return_value={"success": True, "entities": {"title": "t"}, "error": None}
    )
    return operator, received


@pytest.mark.unit
def test_streaming_path_decrypts_for_text_and_binary_entity_adapters() -> None:
    operator, received = _streaming_operator(document_passwords=_FINANCE_ONLY)
    table = _mixed_table()
    metadata = operator.create_base_metadata(total_docs_count=table.num_rows)

    result_tables, result_meta = operator._run_streaming_pipeline(table=table, metadata=metadata)

    assert result_tables[0].num_rows == 2
    assert result_meta[Metrics.External.PROCESSED_DOCS] == 2
    assert result_meta[Metrics.External.FAILED_DOCS_COUNT] == 1
    failed = result_meta[Metrics.External.FAILED_DOCS][0]
    assert failed["name"] == "unknown.pdf"
    assert failed["reason"].startswith(OperatorConstants.Extraction.PASSWORD_REQUIRED)
    assert Metrics.Internal.NON_RECOVERABLE_DOCS_TABLE not in result_meta

    assert not _is_encrypted_pdf(received["known.pdf"])
    assert "unknown.pdf" not in received
    entity_bytes = {
        call.kwargs["doc_name"]: call.kwargs["content"]
        for call in operator.entity_adapter.extract_entities_single.call_args_list
    }
    assert entity_bytes["known.pdf"] == received["known.pdf"]

    rendered = repr(result_meta) + repr(result_tables[0].to_pylist())
    assert all(password not in rendered for password in ALL_PASSWORDS)


@pytest.mark.unit
def test_streaming_path_reports_password_incorrect_as_recoverable() -> None:
    operator, _ = _streaming_operator(document_passwords={"default": [WRONG_PASSWORD]})
    table = pa.table(
        {
            "id": ["plain", "locked"],
            "name": ["plain.pdf", "locked.pdf"],
            "path": ["/data/plain.pdf", "/data/locked.pdf"],
            "binary_content": [_pdf(), _pdf(user_password=PASSWORD)],
        }
    )
    metadata = operator.create_base_metadata(total_docs_count=table.num_rows)

    _, result_meta = operator._run_streaming_pipeline(table=table, metadata=metadata)

    failed = result_meta[Metrics.External.FAILED_DOCS][0]
    assert failed["reason"].startswith(OperatorConstants.Extraction.PASSWORD_INCORRECT)
    assert "future flow executions" not in failed["reason"]
    assert Metrics.Internal.NON_RECOVERABLE_DOCS_TABLE not in result_meta
