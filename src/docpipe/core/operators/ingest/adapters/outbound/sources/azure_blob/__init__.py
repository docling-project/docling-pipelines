# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Azure Blob Storage source adapter."""

from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.adapter import AzureBlobSourceAdapter
from docpipe.core.operators.ingest.adapters.outbound.sources.azure_blob.config import AzureBlobSourceConfig

__all__ = ["AzureBlobSourceAdapter", "AzureBlobSourceConfig"]
