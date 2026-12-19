"""Task 7.2: the demo bot script and docs point at the Kafka services and state that the collections are separate."""

import re
import subprocess
from pathlib import Path

import pytest

SLACK_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SLACK_DIR.parents[1]
SCRIPT = REPO_ROOT / "scripts" / "slack_bot.sh"
BOT = REPO_ROOT / "examples" / "slack_rag_bot.py"
DEMO_GUIDE = REPO_ROOT / "docs" / "guides" / "SLACK_RAG_DEMO.md"
NEW_GUIDE = "SLACK_KAFKA_SERVICES_GUIDE.md"


def test_new_guide_and_runbook_exist() -> None:
    assert (SLACK_DIR / "docs" / NEW_GUIDE).is_file()
    assert (SLACK_DIR / "docs" / "SLACK_OPERATIONS_RUNBOOK.md").is_file()


@pytest.mark.parametrize("path", [SCRIPT, BOT, DEMO_GUIDE], ids=lambda path: path.name)
def test_each_retired_path_names_the_new_guide_and_marks_socket_mode_deprecated(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert NEW_GUIDE in text
    assert re.search(r"deprecated", text, re.IGNORECASE)


def test_demo_guide_states_the_collections_are_separate_and_links_resolve() -> None:
    text = DEMO_GUIDE.read_text(encoding="utf-8")
    assert "separate collections" in text
    assert "`slack_history`" in text
    assert "`slack_messages`" in text
    for target in re.findall(r"\]\(([^)#\s]*" + NEW_GUIDE + r"|[^)#\s]*SLACK_OPERATIONS_RUNBOOK\.md)\)", text):
        assert (DEMO_GUIDE.parent / target).resolve().is_file(), target


def test_bot_docstring_no_longer_advertises_socket_mode_as_current() -> None:
    docstring = BOT.read_text(encoding="utf-8").split('"""', 2)[1]
    assert "Socket Mode (DEPRECATED" in docstring


def test_script_is_valid_bash_and_still_lists_its_commands() -> None:
    syntax = subprocess.run(["/bin/bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False, timeout=30)
    assert syntax.returncode == 0, syntax.stderr
    usage = subprocess.run(["/bin/bash", str(SCRIPT)], capture_output=True, text=True, check=False, timeout=30)
    assert usage.returncode == 2
    for command in ("start", "restart", "stop", "status", "logs", "flush"):
        assert command in usage.stdout
    assert "deprecated" in usage.stdout
