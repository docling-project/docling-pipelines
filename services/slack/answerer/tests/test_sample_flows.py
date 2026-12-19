# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Verification tests for the Slack sample flows."""

import json
from pathlib import Path

from slack_kafka_contracts.constants import CANONICAL_BOT_REPLY_FOOTER

SAMPLE_FLOWS_DIR = Path(__file__).resolve().parents[4] / "sample_flows" / "use_cases"


def test_slack_rag_kafka_milvus_flow_structure_and_footer_exclusion() -> None:
    flow_path = SAMPLE_FLOWS_DIR / "slack_rag_kafka_milvus.json"
    assert flow_path.exists(), f"Sample flow file {flow_path} not found"

    content = json.loads(flow_path.read_text(encoding="utf-8"))
    assert content.get("flow_name") == "slack-rag-kafka-milvus"

    nodes = {node["name"]: node for node in content.get("flow", [])}
    assert "ingest_slack_message" in nodes
    assert "extract_content" in nodes
    assert "chunk_documents" in nodes
    assert "generate_embeddings" in nodes
    assert "store_in_milvus" in nodes

    # Verify canonical footer exclusion
    ingest_node = nodes["ingest_slack_message"]
    provider_config = ingest_node.get("config", {}).get("provider_config", {})
    exclude_patterns = provider_config.get("exclude_text_patterns", [])
    assert CANONICAL_BOT_REPLY_FOOTER in exclude_patterns

    # Verify Slack identity fields in vectordb mappings
    vectordb_node = nodes["store_in_milvus"]
    mappings = {
        m["feature_name"]: m["mapped_column_name"] for m in vectordb_node.get("config", {}).get("feature_mappings", [])
    }
    for identity_field in (
        "source_id",
        "message_ts",
        "thread_ts",
        "author_id",
        "permalink",
        "channel_id",
        "team_id",
    ):
        assert identity_field in mappings, f"Missing identity field mapping: {identity_field}"
        assert mappings[identity_field] == identity_field


def test_slack_delete_milvus_flow_targets_same_collection() -> None:
    rag_flow_path = SAMPLE_FLOWS_DIR / "slack_rag_kafka_milvus.json"
    del_flow_path = SAMPLE_FLOWS_DIR / "slack_delete_milvus.json"

    rag_flow = json.loads(rag_flow_path.read_text(encoding="utf-8"))
    del_flow = json.loads(del_flow_path.read_text(encoding="utf-8"))

    rag_vectordb = next(n for n in rag_flow["flow"] if n["type"] == "vectordb")
    del_vectordb = next(n for n in del_flow["flow"] if n["type"] == "vectordb")

    rag_collection = rag_vectordb["config"]["provider_config"]["collection_name"]
    del_collection = del_vectordb["config"]["provider_config"]["collection_name"]

    assert rag_collection == del_collection == "slack_messages"
    assert del_vectordb["config"].get("operation") == "delete"
    assert del_vectordb["config"].get("reference_scheme") == "slack"
