# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared helpers for IngestSourceOperator unit tests."""


def process_one(operator, doc, idx, metadata):
    """Run one document through the runtime batch path and return its row, or None if not emitted."""
    doc_data: list = []
    operator._process_doc_batch(batch=[doc], total_fetched=idx + 1, metadata=metadata, doc_data=doc_data, max_limit=1)
    return doc_data[0] if doc_data else None
