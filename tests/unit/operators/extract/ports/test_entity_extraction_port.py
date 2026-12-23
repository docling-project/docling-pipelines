# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the configuration validation in EntityExtractionPort."""

import re
from typing import Any

import pyarrow as pa
import pytest
from pydantic import BaseModel

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.extract.ports.outbound.entity_extraction import EntityExtractionPort


class _StubEntityAdapter(EntityExtractionPort):
    """Minimal concrete adapter that relies on the base class validate()."""

    ADAPTER_NAME = "stub"
    ADAPTER_DISPLAY_NAME = "Stub"

    def _init_adapter_config(self, *, config: dict[str, Any]) -> None:
        """Record that adapter-specific initialisation ran."""
        self.initialised = True

    @staticmethod
    def get_config_schema() -> type[BaseModel]:
        """Return a no-op config schema."""
        return BaseModel

    @classmethod
    def build_provider_config(cls, *, entity_extraction_config: dict[str, Any], doc_column: str) -> dict[str, Any]:
        """Return an empty provider config."""
        return {}

    def transform(self, *, table: pa.Table, metadata: dict[str, Any]) -> tuple[list[pa.Table], dict[str, Any]]:
        """Return the table unchanged."""
        return [table], metadata

    def extract_entities_single(
        self, *, doc_id: str, doc_name: str, content: str | bytes, schema: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Return no entities."""
        return {OperatorConstants.Extraction.SUCCESS: True, OperatorConstants.Misc.ENTITIES: {}}


class TestExpandExtractedDataValidation:
    """Tests for the expand_extracted_data check that runs before adapter initialisation."""

    @pytest.mark.parametrize("value", ["true", 1, 0], ids=["str", "int_one", "int_zero"])
    def test_non_boolean_value_is_rejected(self, value: object) -> None:
        """A non-boolean expand_extracted_data raises ValueError before the adapter-specific init runs."""
        with pytest.raises(ValueError, match=re.escape("Entity extraction 'expand_extracted_data' must be a boolean")):
            _StubEntityAdapter(config={OperatorConstants.Config.EXPAND_EXTRACTED_DATA: value})

    @pytest.mark.parametrize("value", [True, False])
    def test_boolean_value_is_accepted(self, value: bool) -> None:
        """A boolean expand_extracted_data is stored and the adapter-specific init runs."""
        adapter = _StubEntityAdapter(config={OperatorConstants.Config.EXPAND_EXTRACTED_DATA: value})

        assert adapter.expand_extracted_data is value
        assert adapter.initialised is True

    def test_missing_value_defaults_to_false(self) -> None:
        """Without expand_extracted_data the adapter is created and the flag defaults to False."""
        adapter = _StubEntityAdapter(config={})

        assert adapter.expand_extracted_data is False
        assert adapter.initialised is True
