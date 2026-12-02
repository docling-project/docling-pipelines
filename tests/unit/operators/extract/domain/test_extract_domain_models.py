# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the validation rules of the extract operator result models."""

import re

import pytest

from docpipe.core.operators.extract.domain.models import EntityExtractionResult, ExtractionResult


class TestExtractionResult:
    """Tests for ExtractionResult.__post_init__ validation."""

    def test_success_without_content_is_rejected(self) -> None:
        """A successful result must carry content."""
        with pytest.raises(ValueError, match=re.escape("Successful extraction must have content")):
            ExtractionResult(success=True)

    def test_failure_without_error_is_rejected(self) -> None:
        """A failed result must carry an error message."""
        with pytest.raises(ValueError, match=re.escape("Failed extraction must have an error message")):
            ExtractionResult(success=False)

    def test_success_with_empty_content_is_accepted(self) -> None:
        """Empty content is still content: only None is rejected."""
        result = ExtractionResult(success=True, content="")

        assert result.content == ""
        assert result.error is None

    def test_failure_with_error_is_accepted(self) -> None:
        """A failed result with an error message keeps the message and has no content."""
        result = ExtractionResult(success=False, error="docling-serve timed out")

        assert result.error == "docling-serve timed out"
        assert result.content is None


class TestEntityExtractionResult:
    """Tests for EntityExtractionResult.__post_init__ validation."""

    def test_success_without_entities_is_rejected(self) -> None:
        """A successful result must carry entities."""
        with pytest.raises(ValueError, match=re.escape("Successful entity extraction must have entities")):
            EntityExtractionResult(success=True)

    def test_failure_without_error_is_rejected(self) -> None:
        """A failed result must carry an error message."""
        with pytest.raises(ValueError, match=re.escape("Failed entity extraction must have an error message")):
            EntityExtractionResult(success=False)

    def test_success_with_empty_entities_is_accepted(self) -> None:
        """An empty entity dict is still entities: only None is rejected."""
        result = EntityExtractionResult(success=True, entities={}, doc_id="doc-1")

        assert result.entities == {}
        assert result.doc_id == "doc-1"

    def test_failure_with_error_is_accepted(self) -> None:
        """A failed result with an error message keeps the message and has no entities."""
        result = EntityExtractionResult(success=False, error="LLM returned no JSON")

        assert result.error == "LLM returned no JSON"
        assert result.entities is None
