# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Google Cloud Storage source adapter."""

from docpipe.core.operators.ingest.adapters.outbound.sources.gcs.adapter import GcsSourceAdapter
from docpipe.core.operators.ingest.adapters.outbound.sources.gcs.config import GcsSourceConfig

__all__ = ["GcsSourceAdapter", "GcsSourceConfig"]
