# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Every similarity a flow can choose needs a shared name, or the data card records none."""

from typing import get_args

import pytest

from docpipe.core.operators.vectordb import VectorStoreFactory

_SHARED_NAMES = {"cosine", "inner_product", "l2", "manhattan", "hamming", "jaccard"}
# BM25 belongs to the keyword field, not to the vectors.
_NOT_FOR_VECTORS = {"BM25"}


@pytest.mark.parametrize("provider", ["milvus", "opensearch", "weaviate"])
def test_each_value_of_the_schema_has_a_shared_name(provider: str) -> None:
    adapter = VectorStoreFactory.get_adapter_class(provider)
    setting = adapter.SIMILARITY_SETTING
    assert setting is not None
    accepted = set(get_args(adapter.get_config_schema().model_fields[setting].annotation)) - _NOT_FOR_VECTORS

    names = {value: adapter.configured_similarity(settings={setting: value}) for value in accepted}

    assert set(names.values()) <= _SHARED_NAMES
