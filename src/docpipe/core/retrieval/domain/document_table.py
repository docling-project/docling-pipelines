# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a query sees of the table that a flow wrote for a document set."""

from collections.abc import Sequence
from dataclasses import replace

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.retrieval.domain.models.sql import SqlColumn

_Columns = OperatorConstants.Columns

FIELD_PREFIX = "entity_"
_DOCUMENT_NAME = "document_name"

# They tell where a file came from and how a flow handled it, not what the document says.
_INTERNAL = {_Columns.PATH, _Columns.SOURCE_ID, _Columns.DOC_ID_HASH_DEFAULT, "metadata"}

_DESCRIPTIONS = {
    _Columns.ID: "Identifies the document. Not known to readers.",
    _Columns.NAME: "File name of the document. Not the number or name that its text gives.",
    "modified_time": "When the file was last changed. Not a date from the text.",
    "pages_processed": "Number of pages.",
}


def visible_columns(*, stored: Sequence[SqlColumn]) -> dict[str, SqlColumn]:
    """Map the name of each stored column that a query may read to the column it sees.

    ``name`` becomes ``document_name``, because models take it for the name of a person or a company.
    """
    names = {column.name.lower() for column in stored}
    hidden = set(_INTERNAL)
    if any(name.startswith(FIELD_PREFIX) for name in names):
        # The same values again, as one JSON text.
        hidden.add(OperatorConstants.Misc.ENTITIES)

    visible = {}
    for column in stored:
        key = column.name.lower()
        if key in hidden:
            continue
        shown = replace(column, description=_DESCRIPTIONS.get(key))
        if key == _Columns.NAME and _DOCUMENT_NAME not in names:
            shown = replace(shown, name=_DOCUMENT_NAME)
        visible[column.name] = shown
    return visible
