# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for GcsSourceConfig.

No Google request is made: validation is pure.
"""

import json

import pytest
from pydantic import ValidationError

from docpipe.core.operators.ingest.adapters.outbound.sources.gcs.config import GcsSourceConfig

PRIVATE_KEY = "private-key-secret-value"  # pragma: allowlist secret
SERVICE_ACCOUNT = {
    "type": "service_account",
    "project_id": "acme-project",
    "private_key": PRIVATE_KEY,
    "client_email": "reader@acme-project.iam.gserviceaccount.com",
}


def make_config(**overrides) -> GcsSourceConfig:
    """Build a config with an inline service account unless overridden."""
    params = {"bucket": "docs", "service_account_json": SERVICE_ACCOUNT}
    params.update(overrides)
    return GcsSourceConfig(**params)


class TestCredentialModes:
    """Exactly one credential mode is accepted."""

    def test_inline_object(self):
        assert make_config().service_account_json == SERVICE_ACCOUNT

    def test_inline_json_string_is_parsed_to_object(self):
        config = make_config(service_account_json=json.dumps(SERVICE_ACCOUNT))
        assert config.service_account_json == SERVICE_ACCOUNT

    def test_key_file_path(self):
        config = make_config(service_account_json=None, service_account_json_path="/secrets/key.json")
        assert config.service_account_json_path == "/secrets/key.json"
        assert config.service_account_json is None

    def test_path_expands_home_directory(self):
        config = make_config(service_account_json=None, service_account_json_path="~/key.json")
        assert not config.service_account_json_path.startswith("~")

    def test_project_id_is_optional(self):
        assert make_config().project_id is None
        assert make_config(project_id="other-project").project_id == "other-project"

    def test_missing_credentials_name_accepted_modes(self):
        """No Application Default Credentials are attempted."""
        with pytest.raises(ValidationError, match=r"No Google Cloud credentials.*service_account_json_path"):
            GcsSourceConfig(bucket="docs")

    def test_both_modes_are_rejected(self):
        with pytest.raises(ValidationError, match="exactly one"):
            make_config(service_account_json_path="/secrets/key.json")

    def test_blank_values_count_as_missing(self):
        with pytest.raises(ValidationError, match="No Google Cloud credentials"):
            GcsSourceConfig(bucket="docs", service_account_json="  ", service_account_json_path="  ")

    @pytest.mark.parametrize("value", ["not json", "[1, 2]", '"text"', "42", [], {}, 7])
    def test_service_account_must_be_a_json_object(self, value):
        with pytest.raises(ValidationError, match="JSON object"):
            make_config(service_account_json=value)


class TestBucket:
    @pytest.mark.parametrize("bucket", ["", "   "])
    def test_blank_bucket_is_rejected(self, bucket):
        with pytest.raises(ValidationError, match="bucket cannot be empty"):
            make_config(bucket=bucket)

    def test_missing_bucket_is_rejected(self):
        with pytest.raises(ValidationError, match="bucket"):
            GcsSourceConfig(service_account_json=SERVICE_ACCOUNT)


class TestSecretHandling:
    """Credentials stay out of repr and the published schema."""

    def test_repr_contains_no_credential(self):
        text = repr(make_config()) + str(make_config())
        assert PRIVATE_KEY not in text

    def test_repr_hides_key_file_path(self):
        config = make_config(service_account_json=None, service_account_json_path="/secrets/key-file.json")
        assert "key-file.json" not in repr(config)

    def test_schema_marks_credentials_sensitive_and_has_no_secret_values(self):
        schema = GcsSourceConfig.model_json_schema()
        for field in ("service_account_json", "service_account_json_path"):
            assert schema["properties"][field]["sensitive"] is True
        text = json.dumps(schema)
        assert PRIVATE_KEY not in text
        assert "private_key" not in json.dumps(schema["example"])

    def test_secret_fields_declare_secret_capable_keys(self):
        assert set(GcsSourceConfig.SECRET_FIELDS) == {"service_account_json", "service_account_json_path", "bucket"}

    def test_raw_validation_error_hides_credentials(self):
        with pytest.raises(ValidationError) as excinfo:
            make_config(service_account_json_path="/tmp/sa.json")
        raw_msg = str(excinfo.value)
        assert PRIVATE_KEY not in raw_msg
        assert "sa.json" not in raw_msg
