# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""AssetNotFoundException: no default message without id and type, and the error code per asset type."""

import pytest

from docpipe.exceptions.docpipe_exceptions import AssetNotFoundException
from docpipe.exceptions.error_codes import ErrorCode


@pytest.mark.parametrize(
    ("message", "asset_id", "asset_type", "expected"),
    [
        pytest.param("", "flow-1", None, "", id="no-type-no-default"),
        pytest.param("", None, "Flow", "", id="no-id-no-default"),
    ],
)
def test_message(message: str, asset_id: str | None, asset_type: str | None, expected: str) -> None:
    """Without both an asset id and an asset type, an empty message stays empty; status and fields are kept."""
    exc = AssetNotFoundException(message, asset_id=asset_id, asset_type=asset_type)

    assert str(exc) == expected
    assert exc.status_code == 404
    assert exc.asset_id == asset_id
    assert exc.asset_type == asset_type


@pytest.mark.parametrize(
    ("asset_type", "error_code"),
    [
        pytest.param("Flow", ErrorCode.FLOW_NOT_FOUND, id="flow"),
        pytest.param("DocumentSet", ErrorCode.DOCUMENT_SET_NOT_FOUND, id="document-set"),
        pytest.param("DocumentLibrary", ErrorCode.FLOW_NOT_FOUND, id="unmapped-type-falls-back"),
        pytest.param(None, ErrorCode.FLOW_NOT_FOUND, id="no-type"),
    ],
)
def test_error_code_follows_asset_type(asset_type: str | None, error_code: ErrorCode) -> None:
    """Mapped asset types get their own not-found code; other or missing types use FLOW_NOT_FOUND."""
    assert AssetNotFoundException("missing", asset_id="a-1", asset_type=asset_type).error_code == error_code
