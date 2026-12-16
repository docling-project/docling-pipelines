# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared fixtures and path helpers for the Slack contract tests."""

import re
from pathlib import Path
from typing import Any

import pytest

SLACK_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = SLACK_DIR.parents[1]
CORE_COMPOSE = REPO_ROOT / "deployments" / "docker" / "event-streaming" / "docker-compose.yml"
CORE_ENV_EXAMPLE = REPO_ROOT / "deployments" / "docker" / "event-streaming" / ".env.example"
SLACK_COMPOSE = SLACK_DIR / "docker-compose.slack.yml"
SLACK_ENV_EXAMPLE = SLACK_DIR / ".env.slack.example"
ACL_FILE = SLACK_DIR / "acl" / "kafka-acls.yaml"
GUARD_SCRIPT = SLACK_DIR / "scripts" / "guard_no_xapp.py"
APPLY_ACLS_SCRIPT = SLACK_DIR / "scripts" / "apply_kafka_acls.py"
KAFKA_INIT_SCRIPT = SLACK_DIR / "scripts" / "kafka-init-slack.sh"

# Test-only token-shaped values. They are fake and built at runtime so the source never holds a literal token.
FAKE_APP_TOKEN = "xapp-" + "1-FAKE-0000000000-" + "f" * 16  # pragma: allowlist secret


def make_envelope(event: dict[str, Any] | None, *, team_id: str | None = "T1", **extra: Any) -> dict[str, Any]:
    """Build a Socket Mode ``events_api`` envelope around ``event``."""
    envelope: dict[str, Any] = {"envelope_id": "env-1", "type": "events_api", "payload": {"event": event}}
    if team_id is not None:
        envelope["team_id"] = team_id
    envelope.update(extra)
    return envelope


@pytest.fixture
def message_event() -> dict[str, Any]:
    """A plain channel message."""
    return {"type": "message", "channel": "C1", "ts": "1700000000.000100", "user": "U1", "text": "hello"}


def compose_env(*env_files: Path) -> dict[str, str]:
    """Parse ``KEY=VALUE`` env files in order (later files win), dropping inline comments like Compose does."""
    values: dict[str, str] = {}
    for env_file in env_files:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.split(" #", 1)[0].strip()
    return values


_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::([-?])([^${}]*))?\}")


def interpolate(text: str, env: dict[str, str]) -> str:
    """Resolve Compose ``${VAR}``, ``${VAR:-default}`` and ``${VAR:?message}`` references (nesting allowed)."""

    def replace(match: re.Match[str]) -> str:
        name, operator, argument = match.groups()
        value = env.get(name, "")
        if value:
            return value
        if operator == "-":
            return argument
        if operator == "?":
            msg = f"{name} is required: {argument}"
            raise KeyError(msg)
        return ""

    previous = None
    while previous != text:
        previous, text = text, _VARIABLE.sub(replace, text)
    return text


def merge_compose(base: Any, overlay: Any) -> Any:
    """Merge two Compose documents: mappings merge recursively, every other value (lists included) is replaced."""
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged = dict(base)
        for key, value in overlay.items():
            merged[key] = merge_compose(base[key], value) if key in base else value
        return merged
    return overlay
