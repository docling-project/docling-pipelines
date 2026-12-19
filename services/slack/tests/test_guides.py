"""Task 7.3: the Slack guides link to files that exist, document commands that run, and stay out of the core guide."""

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from slack_common.settings import GROUP_ID_ANSWERER, GROUP_ID_REPLAY, GROUP_ID_ROUTER

SLACK_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SLACK_DIR.parents[1]
DOCS = SLACK_DIR / "docs"
GUIDE = DOCS / "SLACK_KAFKA_SERVICES_GUIDE.md"
SLACK_DOCS = (GUIDE, DOCS / "SLACK_OPERATIONS_RUNBOOK.md", DOCS / "SLACK_EVENT_CONTRACTS_GUIDE.md")
CORE_GUIDE = REPO_ROOT / "docs" / "guides" / "EVENT_STREAMING_GUIDE.md"
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")


def _github_anchor(heading: str) -> str:
    """Return the GitHub anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^a-z0-9 -]", "", heading.lower()).replace(" ", "-")


@pytest.mark.parametrize("doc", SLACK_DOCS, ids=lambda path: path.name)
def test_relative_links_resolve(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    anchors = {_github_anchor(line.lstrip("#").strip()) for line in text.splitlines() if line.startswith("#")}
    checked = 0
    for target in LINK.findall(text):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        path, _, anchor = target.partition("#")
        if path:
            assert (doc.parent / path).resolve().exists(), f"{doc.name}: {target}"
        else:
            assert anchor in anchors, f"{doc.name}: {target}"
        checked += 1
    assert checked, f"{doc.name} should link to something"


def test_guide_table_of_contents_matches_its_sections() -> None:
    lines = GUIDE.read_text(encoding="utf-8").splitlines()
    assert "## Table of Contents" in lines
    targets = set()
    for line in lines[lines.index("## Table of Contents") + 1 :]:
        if line.startswith("---"):
            break
        match = re.fullmatch(r"- \[(.+)\]\(#(.+)\)", line)
        if match:
            assert _github_anchor(match.group(1)) == match.group(2)
            targets.add(match.group(2))
    sections = {
        _github_anchor(line[3:]) for line in lines if line.startswith("## ") and "Table of Contents" not in line
    }
    assert targets == sections


def test_core_event_streaming_guide_does_not_link_to_the_slack_guides() -> None:
    text = CORE_GUIDE.read_text(encoding="utf-8")
    assert "SLACK_KAFKA_SERVICES_GUIDE" not in text
    assert "services/slack" not in text


def test_guide_layout_table_names_existing_paths() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    section = text.split("## 2. Project Layout", 1)[1].split("## 3.", 1)[0]
    paths = [row.split("`")[1] for row in section.splitlines() if row.startswith("| `")]
    assert len(paths) >= 8
    for path in paths:
        assert (SLACK_DIR / path).exists(), path


def test_guide_documents_every_environment_variable_family_the_services_read() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    for name in (
        "KAFKA_BOOTSTRAP_SERVERS",
        "SCHEMA_REGISTRY_URL",
        "SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO",
        "KAFKA_INPUT_TOPIC",
        "SLACK_APP_TOKEN",
        "SLACK_BOT_TOKEN",
        "SLACK_HEALTH_HOST",
        "SLACK_HEALTH_PORT",
        "SLACK_LAG_SAMPLE_SECONDS",
        "SLACK_ROUTER_INGEST_ONLY",
        "SLACK_COLLECTION_NAME",
        "MILVUS_URI",
        "DATABASE_URL",
    ):
        assert f"`{name}`" in text, name
    env_example = (SLACK_DIR / ".env.slack.example").read_text(encoding="utf-8")
    for name in ("SLACK_COLLECTION_NAME", "SLACK_ROUTER_INGEST_ONLY", "SLACK_LAG_SAMPLE_SECONDS"):
        assert name in env_example, name


def test_group_ids_match_the_acl_file() -> None:
    acls = yaml.safe_load((SLACK_DIR / "acl" / "kafka-acls.yaml").read_text(encoding="utf-8"))
    entries = acls["acls"] if isinstance(acls, dict) else acls
    groups = {entry["resource_name"] for entry in entries if entry["resource_type"] == "Group"}
    assert {GROUP_ID_ROUTER, GROUP_ID_ANSWERER, GROUP_ID_REPLAY} <= groups


def test_documented_migration_command_runs_and_asks_for_the_database() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "slack_answerer.migrate"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
        timeout=60,
    )
    assert result.returncode != 0
    assert "DATABASE_URL" in result.stderr + result.stdout


def test_documented_registration_script_prints_its_usage() -> None:
    script = SLACK_DIR / "scripts" / "register_mappings.py"
    assert "scripts/register_mappings.py" in GUIDE.read_text(encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(script), "--help"], capture_output=True, text=True, check=False, timeout=60
    )
    assert result.returncode == 0
    assert "--api-url" in result.stdout


def test_documented_end_to_end_command_selects_the_harness_cases() -> None:
    text = GUIDE.read_text(encoding="utf-8")
    assert "uv run pytest -m e2e --no-cov e2e/tests" in text
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-m", "e2e", "--no-cov", "--collect-only", "-q", "e2e/tests"],
        capture_output=True,
        text=True,
        check=False,
        cwd=SLACK_DIR,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout[-2000:]
    assert "test_e2e_single_message" in result.stdout
