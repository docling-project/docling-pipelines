# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for AzureBlobSourceConfig.

No Azure request is made: validation is pure.
"""

import json

import pytest
from pydantic import ValidationError

from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.config import AzureBlobSourceConfig
from docpipe.utils.infrastructure.exception_sanitizer import sanitize_exception

ACCOUNT_URL = "https://acme.blob.core.windows.net"
CONNECTION_STRING = "DefaultEndpointsProtocol=https;AccountName=acme;AccountKey=conn-secret-value;EndpointSuffix=core.windows.net"  # pragma: allowlist secret
ACCOUNT_KEY = "account-key-secret-value"  # pragma: allowlist secret
SAS_TOKEN = "sv=2024-01-01&sig=sas-secret-value"  # pragma: allowlist secret


def make_config(**overrides) -> AzureBlobSourceConfig:
    """Build a config with a connection string unless overridden."""
    params = {"container": "docs", "connection_string": CONNECTION_STRING}
    params.update(overrides)
    return AzureBlobSourceConfig(**params)


class TestCredentialModes:
    """Exactly one credential mode is accepted."""

    def test_connection_string_mode(self):
        config = make_config()
        assert config.connection_string == CONNECTION_STRING
        assert config.account_url is None

    def test_account_key_mode(self):
        config = make_config(connection_string=None, account_url=ACCOUNT_URL, account_key=ACCOUNT_KEY)
        assert config.account_key == ACCOUNT_KEY

    def test_sas_token_mode(self):
        config = make_config(connection_string=None, account_url=ACCOUNT_URL, sas_token=SAS_TOKEN)
        assert config.sas_token == SAS_TOKEN

    def test_missing_credentials_name_accepted_modes(self):
        with pytest.raises(ValidationError, match=r"connection_string.*account_key.*sas_token"):
            AzureBlobSourceConfig(container="docs")

    def test_account_url_without_key_or_sas_is_rejected(self):
        """No managed identity or default credential chain is attempted."""
        with pytest.raises(ValidationError, match="No Azure credentials configured"):
            AzureBlobSourceConfig(container="docs", account_url=ACCOUNT_URL)

    def test_connection_string_with_account_key_is_rejected(self):
        with pytest.raises(ValidationError, match="exactly one credential mode"):
            make_config(account_url=ACCOUNT_URL, account_key=ACCOUNT_KEY)

    def test_connection_string_with_account_url_is_rejected(self):
        with pytest.raises(ValidationError, match="exactly one credential mode"):
            make_config(account_url=ACCOUNT_URL)

    def test_account_key_with_sas_token_is_rejected(self):
        with pytest.raises(ValidationError, match="exactly one credential mode"):
            make_config(connection_string=None, account_url=ACCOUNT_URL, account_key=ACCOUNT_KEY, sas_token=SAS_TOKEN)

    @pytest.mark.parametrize("field", ["account_key", "sas_token"])
    def test_key_or_sas_requires_account_url(self, field):
        with pytest.raises(ValidationError, match="'account_url' is required"):
            make_config(connection_string=None, **{field: ACCOUNT_KEY})

    def test_blank_credentials_count_as_missing(self):
        with pytest.raises(ValidationError, match="No Azure credentials configured"):
            make_config(connection_string="   ")


class TestContainerAndUrl:
    """Container and account URL rules."""

    @pytest.mark.parametrize("container", ["", "   "])
    def test_blank_container_is_rejected(self, container):
        with pytest.raises(ValidationError, match="container cannot be empty"):
            make_config(container=container)

    def test_missing_container_is_rejected(self):
        with pytest.raises(ValidationError, match="container"):
            AzureBlobSourceConfig(connection_string=CONNECTION_STRING)

    @pytest.mark.parametrize("url", ["acme.blob.core.windows.net", "ftp://acme.blob.core.windows.net"])
    def test_account_url_must_be_http(self, url):
        with pytest.raises(ValidationError, match="http:// or https://"):
            make_config(connection_string=None, account_url=url, account_key=ACCOUNT_KEY)

    def test_account_url_trailing_slash_is_removed(self):
        config = make_config(connection_string=None, account_url=f"{ACCOUNT_URL}/", sas_token=SAS_TOKEN)
        assert config.account_url == ACCOUNT_URL

    @pytest.mark.parametrize(
        "url",
        [
            f"{ACCOUNT_URL}/?sv=2024-01-01&sig=leaked-sas-value",
            f"{ACCOUNT_URL}?sig=leaked-sas-value",
            f"{ACCOUNT_URL}/#fragment",
            "https://user:leaked-password@acme.blob.core.windows.net",  # pragma: allowlist secret
        ],
    )
    def test_account_url_with_query_or_userinfo_is_rejected_without_echo(self, url):
        with pytest.raises(ValidationError) as excinfo:
            make_config(connection_string=None, account_url=url, sas_token=SAS_TOKEN)
        rendered = sanitize_exception(exc=excinfo.value, config_key="provider_config")
        assert "query string" in rendered
        assert "leaked" not in rendered
        assert "sig=" not in rendered

    def test_raw_validation_error_hides_credentials(self):
        with pytest.raises(ValidationError) as url_exc:
            make_config(
                connection_string=None,
                account_url=f"{ACCOUNT_URL}/?sv=2024-01-01&sig=leaked-sas-value",
                sas_token=SAS_TOKEN,
            )
        raw_url_msg = str(url_exc.value)
        assert "leaked-sas-value" not in raw_url_msg
        assert "sig=" not in raw_url_msg

        with pytest.raises(ValidationError) as mixed_exc:
            make_config(connection_string=CONNECTION_STRING, account_url=ACCOUNT_URL, account_key=ACCOUNT_KEY)
        raw_mixed_msg = str(mixed_exc.value)
        assert "conn-secret-value" not in raw_mixed_msg
        assert "account-key-secret-value" not in raw_mixed_msg


class TestSecretHandling:
    """Credentials stay out of repr and the published schema."""

    def test_repr_contains_no_credential(self):
        config = make_config(connection_string=None, account_url=ACCOUNT_URL, sas_token=SAS_TOKEN)
        text = repr(config) + str(config)
        assert "sas-secret-value" not in text

    def test_repr_of_connection_string_and_key_modes(self):
        assert "conn-secret-value" not in repr(make_config())
        key_config = make_config(connection_string=None, account_url=ACCOUNT_URL, account_key=ACCOUNT_KEY)
        assert "account-key-secret-value" not in repr(key_config)

    def test_schema_marks_credentials_sensitive_and_has_no_secret_values(self):
        schema = AzureBlobSourceConfig.model_json_schema()
        for field in ("connection_string", "account_key", "sas_token"):
            assert schema["properties"][field]["sensitive"] is True
        assert "sensitive" not in schema["properties"]["account_url"]
        text = json.dumps(schema)
        for value in ("conn-secret-value", "account-key-secret-value", "sas-secret-value"):
            assert value not in text
        assert schema["example"]["sas_token"] == "<sas-token>"  # pragma: allowlist secret

    def test_secret_fields_declare_secret_capable_keys(self):
        assert set(AzureBlobSourceConfig.SECRET_FIELDS) == {
            "connection_string",
            "account_url",
            "account_key",
            "sas_token",
            "container",
        }
