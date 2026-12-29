# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PineconeConfig validation, secret fields, and lazy import isolation."""

import sys

import pytest
from pydantic import ValidationError

from docpipe.core.operators.vectordb.adapters.outbound.pinecone.config import PineconeConfig


class TestPineconeConfig:
    """Tests for PineconeConfig validation rules."""

    def test_valid_serverless_config_defaults(self) -> None:
        cfg = PineconeConfig(index_name="my-index-1", api_key="pcsk_test_key")  # pragma: allowlist secret
        assert cfg.index_name == "my-index-1"
        assert cfg.spec_type == "serverless"
        assert cfg.cloud == "aws"
        assert cfg.region == "us-east-1"
        assert cfg.metric == "cosine"
        assert cfg.namespace == ""
        assert cfg.batch_size == 100
        assert cfg.timeout == 30
        assert cfg.index_ready_timeout == 60

    def test_valid_pod_config(self) -> None:
        cfg = PineconeConfig(
            index_name="pod-index",
            api_key="pcsk_test_key",  # pragma: allowlist secret
            spec_type="pod",
            environment="us-east1-gcp",
            pod_type="p1.x1",
            replicas=2,
            pods=2,
        )
        assert cfg.spec_type == "pod"
        assert cfg.environment == "us-east1-gcp"
        assert cfg.pod_type == "p1.x1"
        assert cfg.replicas == 2
        assert cfg.pods == 2

    @pytest.mark.parametrize(
        "bad_name",
        [
            "",
            "MyIndex",
            "index_with_underscore",
            "index with space",
            "index.dot",
            "a" * 46,
        ],
    )
    def test_invalid_index_name_rejected(self, bad_name: str) -> None:
        with pytest.raises(ValidationError, match="index_name"):
            PineconeConfig(index_name=bad_name, api_key="pcsk_test_key")  # pragma: allowlist secret

    def test_index_name_max_length_45_accepted(self) -> None:
        cfg = PineconeConfig(index_name="a" * 45, api_key="pcsk_test_key")  # pragma: allowlist secret
        assert len(cfg.index_name) == 45

    def test_pod_requires_environment_and_pod_type_without_host(self) -> None:
        with pytest.raises(ValidationError, match="environment"):
            PineconeConfig(
                index_name="pod-index",
                api_key="pcsk_test_key",  # pragma: allowlist secret
                spec_type="pod",
                pod_type="p1.x1",
            )
        with pytest.raises(ValidationError, match="pod_type"):
            PineconeConfig(
                index_name="pod-index",
                api_key="pcsk_test_key",  # pragma: allowlist secret
                spec_type="pod",
                environment="us-east1-gcp",
            )

    def test_pod_with_direct_host_does_not_require_environment_or_pod_type(self) -> None:
        cfg = PineconeConfig(
            index_name="pod-index",
            api_key="pcsk_test_key",  # pragma: allowlist secret
            spec_type="pod",
            host="https://pod-index-123.svc.pinecone.io",
        )
        assert cfg.host == "https://pod-index-123.svc.pinecone.io"

    def test_non_applicable_fields_ignored_across_spec_types(self) -> None:
        # Serverless ignores pod-only fields
        serverless_cfg = PineconeConfig(
            index_name="s-idx",
            api_key="pcsk_test_key",  # pragma: allowlist secret
            spec_type="serverless",
            environment="us-east1-gcp",
            pod_type="p1.x1",
            replicas=3,
            pods=2,
        )
        assert serverless_cfg.spec_type == "serverless"

        # Pod ignores serverless-only fields
        pod_cfg = PineconeConfig(
            index_name="p-idx",
            api_key="pcsk_test_key",  # pragma: allowlist secret
            spec_type="pod",
            environment="us-east1-gcp",
            pod_type="s1.x1",
            cloud="gcp",
            region="us-central1",
        )
        assert pod_cfg.spec_type == "pod"

    @pytest.mark.parametrize("bad_host", ["http://my-host.pinecone.io", "HTTP://my-host.pinecone.io"])
    def test_http_host_rejected(self, bad_host: str) -> None:
        with pytest.raises(ValidationError, match="host"):
            PineconeConfig(index_name="my-idx", api_key="pcsk_test_key", host=bad_host)  # pragma: allowlist secret

    def test_https_and_bare_host_accepted(self) -> None:
        cfg1 = PineconeConfig(
            index_name="my-idx",
            api_key="pcsk_test_key",  # pragma: allowlist secret
            host="https://my-idx.svc.pinecone.io",
        )
        assert cfg1.host == "https://my-idx.svc.pinecone.io"
        cfg2 = PineconeConfig(
            index_name="my-idx",
            api_key="pcsk_test_key",  # pragma: allowlist secret
            host="my-idx.svc.pinecone.io",
        )
        assert cfg2.host == "my-idx.svc.pinecone.io"

    def test_env_reference_unset_raises_naming_field_not_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("MISSING_PINECONE_SECRET", raising=False)
        with pytest.raises(ValidationError, match="api_key") as exc_info:
            PineconeConfig(index_name="my-idx", api_key="$MISSING_PINECONE_SECRET")
        assert "MISSING_PINECONE_SECRET" not in str(exc_info.value)

    def test_secret_fields_and_json_schema_sensitive(self) -> None:
        assert PineconeConfig.SECRET_FIELDS == ("api_key",)
        schema = PineconeConfig.model_json_schema()
        assert schema["properties"]["api_key"].get("sensitive") is True

    def test_no_pinecone_import_at_config_module_load(self) -> None:
        assert "pinecone" not in sys.modules
