# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for IngestSourceOperator.get_metadata() provider schema structure."""

import pytest

from docpipe.core.operators.ingest.ingest_source import IngestSourceOperator

EXPECTED_PROVIDERS = {
    "filesystem",
    "s3",
    "ibm_cos",
    "google_drive",
    "onedrive",
    "sharepoint",
    "box_driver",
    "dropbox",
    "slack",
    "web",
}

EXPECTED_SENSITIVE_FIELDS: dict[str, set[str]] = {
    "s3": {"access_key", "secret_key"},
    "ibm_cos": {"access_key", "secret_key"},
    "onedrive": {"client_id", "client_secret", "tenant_id"},
    "sharepoint": {"client_id", "client_secret", "tenant_id"},
    "google_drive": {
        "credentials_path",
        "token_path",
        "service_account_json_path",
        "credentials_json",
        "service_account_json",
    },
    "box_driver": {"credentials_path", "credentials_json"},
    "dropbox": {"access_token", "refresh_token", "app_key", "app_secret"},
    "slack": {"api_token"},
    "filesystem": set(),
    "web": set(),
}


def test_get_metadata_has_provider_schemas() -> None:
    metadata = IngestSourceOperator.get_metadata()
    providers = metadata["attributes"]["provider_config"]["providers"]
    assert isinstance(providers, dict)
    assert EXPECTED_PROVIDERS == set(providers.keys())


def test_each_provider_has_properties() -> None:
    metadata = IngestSourceOperator.get_metadata()
    providers = metadata["attributes"]["provider_config"]["providers"]
    for name, schema in providers.items():
        assert "properties" in schema, f"Provider '{name}' is missing 'properties' key"
        assert len(schema["properties"]) > 0, f"Provider '{name}' has empty 'properties'"


def test_ibm_cos_reuses_s3_schema() -> None:
    metadata = IngestSourceOperator.get_metadata()
    providers = metadata["attributes"]["provider_config"]["providers"]
    assert providers["ibm_cos"] == providers["s3"]


def test_custom_has_no_providers() -> None:
    metadata = IngestSourceOperator.get_metadata()
    providers = metadata["attributes"]["provider_config"]["providers"]
    assert "custom" not in providers


@pytest.mark.parametrize("provider", sorted(EXPECTED_PROVIDERS))
def test_sensitive_fields_flagged(provider: str) -> None:
    metadata = IngestSourceOperator.get_metadata()
    providers = metadata["attributes"]["provider_config"]["providers"]
    actual = {k for k, v in providers[provider]["properties"].items() if v.get("sensitive") is True}
    assert actual == EXPECTED_SENSITIVE_FIELDS[provider], (
        f"Provider '{provider}': expected sensitive={EXPECTED_SENSITIVE_FIELDS[provider]}, got {actual}"
    )


NUMERIC_TYPES = {"int64", "double"}


@pytest.mark.parametrize("provider", sorted(EXPECTED_PROVIDERS))
def test_every_numeric_provider_field_exposes_a_minimum(provider: str) -> None:
    """Every numeric provider-config field must carry ``min_value`` in metadata (#136).

    The properties panel renders the valid range from ``min_value``/``max_value``.
    A numeric field whose Pydantic ``Field()`` declares no ``ge`` produces no
    ``minimum`` in the JSON Schema, ``model_schema_to_docpipe`` forwards no
    ``min_value``, and the panel shows no range even though the backend later
    rejects out-of-range values at flow validation.
    """
    providers = IngestSourceOperator.get_metadata()["attributes"]["provider_config"]["providers"]
    numeric = {
        name: info
        for name, info in providers[provider]["properties"].items()
        if isinstance(info, dict) and info.get("type") in NUMERIC_TYPES
    }
    assert numeric, f"Provider '{provider}' unexpectedly has no numeric fields"
    missing = sorted(name for name, info in numeric.items() if info.get("min_value") is None)
    assert not missing, f"Provider '{provider}': numeric fields without min_value: {missing}"


@pytest.mark.parametrize(
    ("provider", "field"),
    [
        ("s3", "max_files"),
        ("ibm_cos", "max_files"),
        ("google_drive", "max_files"),
        ("box_driver", "max_files"),
        ("dropbox", "max_files"),
        ("dropbox", "max_file_size_mb"),
    ],
)
def test_previously_unbounded_fields_now_declare_minimum_one(provider: str, field: str) -> None:
    """Fields fixed for #136 must expose min_value=1 (None still means no limit)."""
    providers = IngestSourceOperator.get_metadata()["attributes"]["provider_config"]["providers"]
    info = providers[provider]["properties"][field]
    assert info["type"] == "int64"
    assert info["min_value"] == 1
    assert info.get("default") is None


def test_provider_config_attribute_is_required() -> None:
    metadata = IngestSourceOperator.get_metadata()
    provider_config = metadata["attributes"]["provider_config"]
    assert provider_config.get("required") is True
