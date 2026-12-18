# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Test fixtures and setup for event streaming unit tests."""

from collections.abc import Generator

import pytest

from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@pytest.fixture(autouse=True)
def reset_config_loader() -> Generator[None, None, None]:
    """Reset DocpipeConfigLoader singleton before and after each test."""
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()
