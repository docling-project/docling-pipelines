# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the object store config base and listing filter shared by the Azure Blob and GCS providers."""

import pytest

from docpipe.core.operators.ingest.adapters.outbound.sources.object_store_common import (
    ObjectStoreFilter,
    ObjectStoreSourceConfig,
)


def make_config(**overrides) -> ObjectStoreSourceConfig:
    """Build a base config with optional overrides."""
    return ObjectStoreSourceConfig(**overrides)


class TestObjectStoreSourceConfig:
    """Normalization and defaults of the shared config."""

    def test_defaults(self):
        config = make_config()
        assert config.prefix == ""
        assert config.recursive is True
        assert config.file_extensions == []
        assert config.exclude_patterns == []
        assert config.max_file_size_mb is None
        assert config.skip_hidden_files is True
        assert config.skip_empty_files is True
        assert config.max_files is None

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(["pdf"], [".pdf"]), ([".PDF", "Docx"], [".pdf", ".docx"]), ([], [])],
    )
    def test_extensions_are_normalized(self, raw, expected):
        assert make_config(file_extensions=raw).file_extensions == expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("", ""), ("/docs/", "docs/"), ("//docs/a", "docs/a"), ("docs/", "docs/")],
    )
    def test_prefix_is_normalized(self, raw, expected):
        assert make_config(prefix=raw).prefix == expected

    def test_max_file_size_bytes(self):
        assert make_config().get_max_file_size_bytes() is None
        assert make_config(max_file_size_mb=2).get_max_file_size_bytes() == 2 * 1024 * 1024

    def test_max_file_size_must_be_positive(self):
        with pytest.raises(ValueError):
            make_config(max_file_size_mb=0)


class TestObjectStoreFilter:
    """Skip rules, matching the S3 provider."""

    @pytest.mark.parametrize(
        ("name", "size", "overrides", "skipped"),
        [
            ("docs/a.pdf", 10, {}, False),
            ("docs/", 0, {"skip_empty_files": False}, True),  # folder marker
            ("docs/sub/", 10, {}, True),
            ("docs/empty.pdf", 0, {}, True),
            ("docs/empty.pdf", 0, {"skip_empty_files": False}, False),
            ("docs/unknown.pdf", None, {}, True),
            ("docs/big.pdf", 5 * 1024 * 1024, {"max_file_size_mb": 1}, True),
            ("docs/small.pdf", 1024, {"max_file_size_mb": 1}, False),
            (".hidden/a.pdf", 10, {}, True),
            ("docs/.a.pdf", 10, {}, True),
            (".hidden/a.pdf", 10, {"skip_hidden_files": False}, False),
            ("docs/a.csv", 10, {"file_extensions": [".pdf"]}, True),
            ("docs/A.PDF", 10, {"file_extensions": [".pdf"]}, False),
            ("docs/noext", 10, {"file_extensions": [".pdf"]}, True),
            ("docs/x.tmp", 10, {"exclude_patterns": ["*.tmp"]}, True),
            ("archive/y.pdf", 10, {"exclude_patterns": ["archive/*"]}, True),
            ("docs/y.pdf", 10, {"exclude_patterns": ["archive/*", "*.tmp"]}, False),
        ],
    )
    def test_should_skip(self, name, size, overrides, skipped):
        config = make_config(**overrides)
        assert ObjectStoreFilter.should_skip(name=name, size=size, config=config) is skipped
