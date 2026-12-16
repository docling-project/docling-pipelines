# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""AssetNotFoundException builds its default message from the asset type as given (#868)."""

import pytest

from docpipe.exceptions.docpipe_exceptions import AssetNotFoundException


@pytest.mark.parametrize(
    ("asset_type", "expected"),
    [
        pytest.param("DocumentSet", "DocumentSet ds-1 not found", id="multi-word-type-kept"),
        pytest.param("DocumentLibrary", "DocumentLibrary ds-1 not found", id="another-multi-word-type"),
        pytest.param("Flow", "Flow ds-1 not found", id="single-word-type"),
        pytest.param("flow", "Flow ds-1 not found", id="first-letter-upper-cased"),
    ],
)
def test_default_message_keeps_the_asset_type_casing(asset_type: str, expected: str) -> None:
    assert str(AssetNotFoundException("", asset_id="ds-1", asset_type=asset_type)) == expected


def test_explicit_message_is_used_as_given() -> None:
    assert str(AssetNotFoundException("custom", asset_id="ds-1", asset_type="DocumentSet")) == "custom"
