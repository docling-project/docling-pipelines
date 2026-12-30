# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for ChromaConfig, which must work without the Chroma client package."""

import subprocess
import sys
from typing import Any

import pytest
from pydantic import ValidationError

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors


def _config(**values: Any) -> ChromaConfig:
    return ChromaConfig.model_validate({"collection_name": "docs", **values})


def test_defaults() -> None:
    config = _config()
    assert (config.connection_type, config.host, config.port, config.secure) == ("server", "localhost", 8000, False)
    assert (config.distance_metric, config.batch_size, config.timeout) == ("cosine", 500, 60)


@pytest.mark.parametrize("name", ["ab", "my..docs", "10.0.0.1", "-docs", "docs-", "my docs", "a" * 513, "docs\n"])
def test_invalid_collection_name(name: str) -> None:
    with pytest.raises(ValidationError, match="3 to 512 characters"):
        _config(collection_name=name)


@pytest.mark.parametrize("name", ["abc", "my-docs_v1.2", "a" * 512])
def test_valid_collection_name(name: str) -> None:
    assert _config(collection_name=name).collection_name == name


@pytest.mark.parametrize(
    "host", ["https://x.example.com", "x.example.com/api", "x.example.com:8000", "u@x", "a b", "", "x\n"]
)
def test_host_must_be_bare(host: str) -> None:
    with pytest.raises(ValidationError, match="without a scheme, port or path"):
        _config(host=host)


@pytest.mark.parametrize("host", ["x.example.com", "10.0.0.1", "::1", "my_service", "http-proxy"])
def test_valid_host(host: str) -> None:
    assert _config(host=host).host == host


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"connection_type": "ephemeral"}, "'server'"),
        ({"connection_type": "cloud"}, "api_key is required"),
        ({"connection_type": "cloud", "api_key": "k", "collection_name": "a" * 129}, "at most 128"),
        ({"auth_type": "token"}, "api_key is required"),
        ({"auth_type": "token", "api_key": "k", "host": "x.example.com"}, "secure must be true"),
        ({"index_parameters": {"speed": 1}}, "speed"),
        ({"index_parameters": {"ef_search": 0}}, "must be positive"),
        ({"batch_size": 0}, "batch_size"),
        ({"batch_size": 1001}, "batch_size"),
        ({"timeout": 0}, "timeout"),
        ({"timeout": 301}, "timeout"),
        ({"connection_type": "persistent"}, "'server' or 'cloud'"),
        ({"tenant": "../other"}, "tenant must hold only"),
        ({"database": ".."}, "database must hold only"),
        ({"auth_type": "token", "api_key": "a\nb"}, "api_key must not"),  # pragma: allowlist secret
        ({"add_sparse_vector": True}, "dense vectors only"),
        ({"port": 70000}, "port"),
    ],
)
def test_invalid_settings(values: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _config(**values)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_token_over_http_is_allowed_on_loopback(host: str) -> None:
    assert _config(auth_type="token", api_key="k", host=host).auth_type == "token"


def test_unset_key_reference_names_the_field_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHROMA_TEST_KEY", raising=False)
    with pytest.raises(ValidationError) as error:
        _config(connection_type="cloud", api_key="${CHROMA_TEST_KEY}")
    message = error.value.errors()[0]["msg"]
    assert "api_key references an environment variable that is not set" in message
    assert "CHROMA_TEST_KEY" not in message


def test_host_reference_is_checked_after_it_is_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHROMA_TEST_HOST", "x.example.com")
    with pytest.raises(ValidationError, match="secure must be true"):
        _config(host="${CHROMA_TEST_HOST}", auth_type="token", api_key="k")


def test_messages_do_not_hold_the_value() -> None:
    with pytest.raises(ValidationError) as error:
        _config(host="https://private.example.com", api_key="s3 cret", tenant="a/b", port=0)  # pragma: allowlist secret
    messages = format_pydantic_errors(exc=error.value)
    assert [message.split(":")[0] for message in messages] == ["host", "port", "tenant", "api_key"]
    assert not any(value in str(messages) for value in ("private", "s3 cret", "a/b"))


def test_several_problems_are_reported_together() -> None:
    with pytest.raises(ValidationError) as error:
        _config(port=0, batch_size=1001, feature_mappings=[_map("name", "#x")])
    assert len(error.value.errors()) == 3


def test_blank_optional_values_are_unset() -> None:
    config = _config(tenant="", database="", api_key="", available_features=None, feature_mappings=None)
    assert (config.resolved("tenant"), config.resolved("database"), config.resolved("api_key")) == (None, None, None)


def test_key_is_not_in_the_representation() -> None:
    assert "s3cret" not in repr(_config(auth_type="token", api_key="s3cret"))  # pragma: allowlist secret


def test_unresolved_secret_references_do_not_hide_other_problems() -> None:
    sentinel = DocpipeConstants.VALIDATION_SECRET_SENTINEL
    assert _config(host=sentinel, auth_type="token", api_key=sentinel).host == sentinel
    with pytest.raises(ValidationError) as error:
        _config(host=sentinel, api_key=sentinel, port=0, feature_mappings=[_map("name", "$x")])
    assert [item["loc"][0] for item in error.value.errors()] == ["port", "feature_mappings"]


# --- What the operator adds ---


def _map(feature: str, column: str) -> dict[str, str]:
    return {"feature_name": feature, "mapped_column_name": column}


def _vector(kind: str = "vector") -> dict[str, Any]:
    return {"type": kind, "available_for_vector_db": True}


@pytest.mark.parametrize(
    ("features", "message"),
    [
        ({"packed": _vector("vector_binary")}, "binary vector features.*packed"),
        ({"first": _vector(), "second": _vector()}, "first, second"),
    ],
)
def test_unsupported_vectors(features: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _config(available_features=features)


@pytest.mark.parametrize(
    ("mappings", "message"),
    [
        ([_map("name", "#x")], "'#x' is reserved"),
        ([_map("name", "$x")], "'\\$x' is reserved"),
        ([_map("name", "chroma:document")], "'chroma:document' is reserved"),
        ([_map("name", "docpipe_file_key")], "'docpipe_file_key' is reserved"),
        ([_map("name", "x"), _map("id", "x")], "mapped to the column 'x'"),
        ([_map("name", "pk")], "not 'name'"),
        ([_map("id", "pk"), _map("name", "pk")], "several features are mapped to the column 'pk'"),
    ],
)
def test_invalid_mappings(mappings: list[dict[str, str]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _config(available_features={"name": {}, "id": {"is_primary": True}}, feature_mappings=mappings)


def test_pk_mapping_is_accepted_while_the_primary_feature_is_unknown() -> None:
    """Flow validation passes no features, so it cannot tell which one is primary."""
    config = _config(feature_mappings=[_map("doc_id_hash", "pk"), _map("name", "title")])
    assert config.metadata_columns == {"name": "title"}
    with pytest.raises(ValidationError, match="several features are mapped to the column 'pk'"):
        _config(feature_mappings=[_map("doc_id_hash", "pk"), _map("name", "pk")])


def test_metadata_columns() -> None:
    features = {
        "hash": {"tags": ["primary"]},
        "vec": _vector(),
        "sparse": {"type": "vector_sparse"},
        "content": {},
        "name": {},
    }
    mappings = [_map(name, column) for name, column in zip(features, ("pk", "v", "s", "text", "title"), strict=True)]
    config = _config(available_features=features, feature_mappings=[*mappings, _map("allowed_users", "acl")])
    assert config.metadata_columns == {"name": "title"}
    assert config.vector_feature == "vec"
    assert config.store_text is True
    assert config.notices() == ["Chroma does not enforce access control: the allowed_users mapping is ignored"]


def test_notices() -> None:
    assert _config(index_parameters={"ef_search": 1}, schema_template_path="x").notices() == [
        "schema_template_path is OpenSearch-specific and is ignored by Chroma"
    ]
    names = [f"column_{number}" for number in range(31)] + ["c" * 37]
    cloud = _config(
        connection_type="cloud",
        api_key="k",
        index_parameters={"ef_search": 1},
        feature_mappings=[_map(name, name) for name in names],
    )
    ignored, long_name, too_many = cloud.notices()
    assert "ignores index_parameters" in ignored
    assert "36 bytes" in long_name
    assert "c" * 37 in long_name
    assert "31 mapped" in too_many


def test_unused_credentials_are_noticed() -> None:
    assert _config(api_key="k", auth_header="x-chroma-token").notices() == [
        "api_key is ignored because auth_type is 'none'",
        "auth_header is ignored because auth_type is 'none'",
    ]
    assert _config(api_key="").notices() == []
    assert _config(auth_type="token", api_key="k", auth_header="x-chroma-token").notices() == []
    assert _config(connection_type="cloud", api_key="k").notices() == []


def test_operator_fields_are_not_published() -> None:
    published = ChromaConfig.model_json_schema()["properties"]
    assert not {"available_features", "feature_mappings", "add_sparse_vector", "schema_template_path"} & set(published)
    assert published["api_key"]["sensitive"] is True


def test_config_does_not_import_the_client() -> None:
    code = (
        "import sys; sys.modules['chromadb'] = None; "
        "import docpipe.core.operators.vectordb.adapters.outbound.chroma.config"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
