# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Source adapters - Implementations for different document sources.

This module imports all source adapters to trigger their auto-registration
with the SourceAdapterFactory via the @register_source_adapter decorator.
"""

# Import adapters to trigger registration
from .azure_blob.adapter import AzureBlobSourceAdapter
from .box.adapter import BoxSourceAdapter
from .dropbox.adapter import DropboxSourceAdapter
from .filesystem.adapter import FilesystemSourceAdapter
from .gcs.adapter import GcsSourceAdapter
from .google_drive.adapter import GoogleDriveSourceAdapter
from .onedrive.adapter import OneDriveSourceAdapter
from .s3.adapter import S3SourceAdapter
from .sharepoint.adapter import SharePointSourceAdapter
from .slack.adapter import SlackSourceAdapter
from .web.adapter import WebPageSourceAdapter

__all__ = [
    "AzureBlobSourceAdapter",
    "BoxSourceAdapter",
    "DropboxSourceAdapter",
    "FilesystemSourceAdapter",
    "GcsSourceAdapter",
    "GoogleDriveSourceAdapter",
    "OneDriveSourceAdapter",
    "S3SourceAdapter",
    "SharePointSourceAdapter",
    "SlackSourceAdapter",
    "WebPageSourceAdapter",
]
