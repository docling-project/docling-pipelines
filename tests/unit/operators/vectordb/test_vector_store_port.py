# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the default hook implementations of VectorStorePort."""

from typing import Any

import pytest

from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort


def _stub(*args: Any, **kwargs: Any) -> None:
    """Stand-in for every abstract method, so only the port's own default hooks are exercised."""


@pytest.fixture
def adapter() -> VectorStorePort:
    """Minimal concrete port that implements only the abstract methods and inherits every default hook."""
    stub_adapter_cls = type(
        "StubVectorStore",
        (VectorStorePort,),
        dict.fromkeys(VectorStorePort.__abstractmethods__, _stub),
    )
    return stub_adapter_cls()


class TestDefaultHooks:
    """Adapters that do not override the optional hooks accept every configuration."""

    @pytest.mark.parametrize(
        "feature_types",
        [
            pytest.param({}, id="no-features"),
            pytest.param({"embeddings": "vector", "content": "string"}, id="dense"),
            pytest.param({"embeddings": "vector_binary"}, id="binary"),
            pytest.param({"embeddings": None}, id="untyped"),
        ],
    )
    def test_validate_vector_feature_types_accepts_any_feature_types(
        self, *, adapter: VectorStorePort, feature_types: dict[str, str | None]
    ) -> None:
        """The default validate_vector_feature_types does not raise for any feature types."""
        adapter.validate_vector_feature_types(feature_types=feature_types)

    def test_validate_configuration_reports_nothing(self, adapter: VectorStorePort) -> None:
        """The default validate_configuration leaves the error and warning lists untouched."""
        errors: list[str] = ["existing error"]
        warnings: list[str] = []

        adapter.validate_configuration(errors=errors, warnings=warnings)

        assert errors == ["existing error"]
        assert warnings == []

    def test_close_does_not_raise(self, adapter: VectorStorePort) -> None:
        """The default close does not raise, also when called twice."""
        adapter.close()
        adapter.close()
