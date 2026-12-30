# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""ACLOperator credential checks for providers other than SharePoint.

SharePoint names its required credential keys; any other provider has none, so the operator
only requires that some credentials are configured. The adapter factory is patched with a fake
adapter that records the ACLRequests it receives.
"""

import json
import re
from typing import Any
from unittest.mock import patch

import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.acl.acl_operator import ACLOperator
from docpipe.core.operators.acl.domain.models import ACLRequest, ACLResponse
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException

_FACTORY = "docpipe.core.operators.acl.acl_operator.ACLAdapterFactory.create_adapter"
_PROVIDER = "box"


class RecordingAdapter:
    """Grants one user per request and records the requests it receives."""

    def __init__(self) -> None:
        self.requests: list[ACLRequest] = []

    async def extract_acls_batch(self, *, requests: list[ACLRequest]) -> list[ACLResponse]:
        """Record ``requests`` and return a successful response for each."""
        self.requests = requests
        return [
            ACLResponse(resource_id=r.resource_id, resource_path=r.resource_path, allowed_users={"user@example.com"})
            for r in requests
        ]


def _table() -> pa.Table:
    """One document whose ingest metadata names a provider other than SharePoint."""
    return pa.table(
        {
            "id": ["doc-1"],
            "path": ["/docs/doc-1.pdf"],
            "source_id": ["box-file-1"],
            DocpipeConstants.METADATA: [json.dumps({"provider": _PROVIDER})],
        }
    )


def test_any_configured_credentials_are_resolved_and_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no required keys, the configured credentials are expanded and passed to the adapter and requests."""
    monkeypatch.setenv("ACL_TEST_BOX_TOKEN", "resolved-token")
    operator = ACLOperator({"credentials": {"developer_token": "${ACL_TEST_BOX_TOKEN}"}, "fail_on_error": True})
    adapter = RecordingAdapter()

    with patch(_FACTORY, return_value=adapter) as create_adapter:
        tables, _ = operator.transform(_table())

    assert create_adapter.call_args.kwargs["provider"] == _PROVIDER
    assert create_adapter.call_args.kwargs["credentials"] == {"developer_token": "resolved-token"}
    assert [request.credentials for request in adapter.requests] == [{"developer_token": "resolved-token"}]
    assert tables[0].column(OperatorConstants.ACL.ALLOWED_USERS_COLUMN).to_pylist() == [["user@example.com"]]


@pytest.mark.parametrize(
    "credentials",
    [pytest.param(None, id="absent"), pytest.param({}, id="empty"), pytest.param("not-a-dict", id="not-a-dict")],
)
def test_credentials_are_still_required(credentials: Any) -> None:
    """Without usable credentials the run fails naming the provider, before any adapter is created."""
    config: dict[str, Any] = {"fail_on_error": True}
    if credentials is not None:
        config["credentials"] = credentials
    expected = f"missing required key(s) for provider '{_PROVIDER}': credentials."

    with (
        patch(_FACTORY) as create_adapter,
        pytest.raises(FlowExecutionFailedException, match=re.escape(expected)),
    ):
        ACLOperator(config).transform(_table())

    create_adapter.assert_not_called()
