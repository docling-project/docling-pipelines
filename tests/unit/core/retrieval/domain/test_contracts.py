# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the retrieval errors and ports."""

import pytest

from docpipe.core.retrieval.domain.exceptions import (
    AgentDisabledException,
    QueueFullException,
    RetrievalDisabledException,
    RetrievalException,
)
from docpipe.core.retrieval.domain.ports.cache_port import RetrievalCachePort
from docpipe.core.retrieval.domain.ports.reranker_port import RerankerPort
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.exceptions.error_codes import ErrorCode


@pytest.mark.parametrize(
    ("error", "error_code"),
    [
        (RetrievalDisabledException(), ErrorCode.RETRIEVAL_DISABLED),
        (AgentDisabledException(), ErrorCode.RETRIEVAL_AGENT_DISABLED),
        (QueueFullException(), ErrorCode.RETRIEVAL_QUEUE_FULL),
    ],
)
def test_unavailable_retrieval_is_a_503(error: RetrievalException, error_code: ErrorCode) -> None:
    assert (error.status_code, error.error_code) == (503, error_code)


def test_a_new_provider_cannot_filter_by_user_until_it_says_so() -> None:
    assert VectorStoreQueryPort.supports_acl_filter is False


@pytest.mark.parametrize("port", [VectorStoreQueryPort, RerankerPort, RetrievalCachePort])
def test_an_adapter_without_the_port_methods_cannot_be_created(port: type) -> None:
    incomplete_adapter = type("IncompleteAdapter", (port,), {})

    with pytest.raises(TypeError, match="abstract"):
        incomplete_adapter()
