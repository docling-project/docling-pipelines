# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for how ``describe_operator_file`` reads allowlisted constants inside ``get_metadata()``.

The operator file is only parsed, never imported or executed.
"""

from pathlib import Path

from docpipe.core.custom_operators.validation import describe_operator_file

OPERATOR_SOURCE = """
import pyarrow as pa
from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.abstract_operator import AbstractOperator, OperatorCategory

class ConstantsOp(AbstractOperator):
    short_name = "constants_op"
    category = OperatorCategory.Quality
    owner = DocpipeConstants.OWNER_CUSTOM

    def transform(self, table: pa.Table):
        return [table], {}

    @staticmethod
    def get_metadata():
        return {
            "label": "Constants",
            "category": OperatorCategory.Quality,
            "missing": OperatorConstants.Misc.NO_SUCH_CONSTANT,
        }
"""


def test_enum_members_become_values_and_unknown_constants_are_dropped(*, tmp_path: Path) -> None:
    """An allowlisted enum member is read as its value; a constant that does not exist is left out."""
    path = tmp_path / "constants_op.py"
    path.write_text(OPERATOR_SOURCE, encoding="utf-8")

    described = describe_operator_file(operator_file_path=path)

    assert described["metadata"] == {"label": "Constants", "category": "Quality"}
