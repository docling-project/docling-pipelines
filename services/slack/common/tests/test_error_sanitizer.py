# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The independent sanitizer: every rule of the 13-rule table, the invariants, and the fallback."""

import re

import pytest

from slack_common.error_sanitizer import MAX_MESSAGE_BYTES, ErrorSanitizer
from slack_common.testing import FAKE_APP_TOKEN, FAKE_BOT_TOKEN


def _clean(text: str) -> str:
    return ErrorSanitizer.sanitize_text(text=text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "connect to https://user:pw@host.example/db?x=1 failed",  # pragma: allowlist secret
            "connect to <uri> failed",
        ),  # rule 1
        ("login user:hunter2@db-host failed", "login <credential> failed"),  # rule 2  # pragma: allowlist secret
        ("Authorization: Basic abc123", "Authorization=<redacted>"),  # rule 3
        ("sent x-api-key=abcd1234", "sent x-api-key=<redacted>"),  # rule 3
        ("header bearer abcdefgh12345678 rejected", "header bearer <redacted> rejected"),  # rule 4
        (f"token {FAKE_APP_TOKEN} leaked", "token <token> leaked"),  # rule 5
        (f"bad {FAKE_BOT_TOKEN}", "bad <token>"),  # rule 5
        ("key sk-" + "a" * 20, "key <token>"),  # rule 5
        ("aws AKIA" + "A" * 16, "aws <token>"),  # rule 5
        ("jwt eyJhbGciOi.eyJzdWIiOiJ4.sig", "jwt <token>"),  # rule 5
        ("password=hunter2 given", "password=<redacted> given"),  # rule 6
        ("sasl.password: hunter2", "sasl.password=<redacted>"),  # rule 6
        ("blob " + "A1b2" * 10, "blob <opaque>"),  # rule 7
        ("peer 10.1.2.3:9092 down", "peer <host> down"),  # rule 8
        ("peer [::1]:9092 down", "peer <host> down"),  # rule 8
        ("broker kafka-1.internal:9092 down", "broker <host> down"),  # rule 9
        ("cannot open /var/lib/app/secret.db", "cannot open <path>"),  # rule 10
        (r"cannot open C:\Users\me\key.pem", "cannot open <path>"),  # rule 10
    ],
)
def test_each_rule_redacts(text: str, expected: str) -> None:
    assert _clean(text) == expected


def test_first_line_only_and_stack_frames_dropped() -> None:
    trace = 'Traceback (most recent call last):\n  File "/a/b.py", line 1\n    boom\nValueError: bad value'
    assert _clean(trace) == "boom"
    assert _clean("\n\nfirst line\nsecond line") == "first line"
    assert _clean("  at com.example.Thing\nreal message") == "real message"
    assert _clean("Traceback only") == ""


def test_control_and_non_ascii_characters_are_removed() -> None:
    assert _clean("caf\u00e9\x07 up\tok") == "caf upok"


def test_uuid_survives_opaque_rule() -> None:
    value = "event 6f1c2b7e-0a3d-4c1e-8f2a-9b7d5e3c1a42 failed"
    assert _clean(value) == value


def test_output_is_capped_on_a_byte_boundary_with_an_ellipsis() -> None:
    cleaned = _clean("word " * 400)
    assert len(cleaned.encode("utf-8")) <= MAX_MESSAGE_BYTES
    assert cleaned.endswith("...")


@pytest.mark.parametrize(
    "text",
    [
        "plain failure",
        "https://a.example/x and /var/lib/x/y and 10.0.0.1:80 and password=abc",
        "authorization: Bearer abcdefghijklmnop",
        "word " * 400,
        "token: " + FAKE_APP_TOKEN,
        "user:pw@host:5432 and kafka-1.internal:9092",
    ],
)
def test_sanitizing_is_idempotent(text: str) -> None:
    once = _clean(text)
    assert _clean(once) == once


def test_no_secret_survives() -> None:
    text = f"{FAKE_APP_TOKEN} {FAKE_BOT_TOKEN} https://u:p@h/x /etc/passwd 192.168.0.1 password=s3cr3t"
    cleaned = _clean(text)
    assert not re.search(r"xapp-|xox[abprse]-|https?://|/etc|192\.168|s3cr3t", cleaned)


def test_sanitize_message_uses_the_fallback_when_nothing_is_left() -> None:
    assert ErrorSanitizer.sanitize_message(RuntimeError("")) == "RuntimeError: error details withheld"
    assert ErrorSanitizer.sanitize_message(KeyError("a\nb")) == "'a\\nb'"
    assert ErrorSanitizer.sanitize_message(ValueError("failed at /opt/x/y")) == "failed at <path>"


def test_sanitize_class_is_only_the_type_name() -> None:
    assert ErrorSanitizer.sanitize_class(ValueError("secret=abc")) == "ValueError"


def test_redact_tokens_keeps_everything_else() -> None:
    text = f"line one {FAKE_APP_TOKEN}\nline two /keep/this/path"
    assert ErrorSanitizer.redact_tokens(text=text) == "line one <token>\nline two /keep/this/path"
