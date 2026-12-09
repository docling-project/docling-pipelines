# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the name validation of the DocumentLibraryPatch request DTO.

Covers:
- an omitted name stays None (partial update)
- a name matching the pattern is accepted
- a name with disallowed characters is rejected with the user-facing message
"""

import re

import pytest
from pydantic import ValidationError

from docpipe.api.dto.document_library_dto import DocumentLibraryPatch


class TestDocumentLibraryPatchName:
    """Tests for DocumentLibraryPatch.validate_name_pattern()."""

    def test_omitted_name_stays_none(self):
        """A patch without a name keeps name as None so the name is left unchanged."""
        patch = DocumentLibraryPatch(description="Only the description changes")

        assert patch.name is None

    def test_valid_name_is_accepted(self):
        """A name of letters, digits, spaces and underscores starting with a letter is kept as given."""
        patch = DocumentLibraryPatch(name="Test_Library 123")

        assert patch.name == "Test_Library 123"

    @pytest.mark.parametrize("name", ["Bad-Name", "1Library"], ids=["hyphen", "leading-digit"])
    def test_invalid_name_is_rejected(self, name):
        """A name outside the allowed pattern raises a ValidationError with the pattern explanation."""
        with pytest.raises(
            ValidationError,
            match=re.escape(
                "Name must start with a letter and can only contain letters, digits, spaces, and underscores."
            ),
        ):
            DocumentLibraryPatch(name=name)
