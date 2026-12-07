# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Wire format between the API process and an isolation worker: round trip and malformed headers."""

import json
import re
from collections.abc import Generator
from multiprocessing import Pipe
from multiprocessing.connection import Connection
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.orchestration.operator_loader.isolation.protocol import (
    MAX_ERROR_LENGTH,
    describe_exception,
    receive_message,
    send_message,
)


@pytest.fixture
def pipe() -> Generator[tuple[Connection, Connection], None, None]:
    """A connected pair of in-process pipe ends, closed after the test."""
    sender, receiver = Pipe()
    yield sender, receiver
    sender.close()
    receiver.close()


class TestRoundTrip:
    """A message sent with ``send_message`` is received unchanged."""

    def test_header_and_tables_arrive_in_order(self, *, pipe: tuple[Connection, Connection]) -> None:
        """The header comes back with its table count and both tables keep their rows and order."""
        sender, receiver = pipe
        first = pa.table({"text": ["a", "b"]})
        second = pa.table({"n": [1]})

        send_message(conn=sender, header={"type": "run", "config": {"k": "v"}}, tables=[first, second])
        header, tables = receive_message(conn=receiver)

        assert header == {"type": "run", "config": {"k": "v"}, "tables": 2}
        assert [table.to_pydict() for table in tables] == [{"text": ["a", "b"]}, {"n": [1]}]


class TestMalformedHeaders:
    """A header that does not follow the format is refused before any table is read."""

    @pytest.mark.parametrize("payload", [[1, 2], "text", 3, None])
    def test_header_that_is_not_a_json_object_is_refused(
        self, *, pipe: tuple[Connection, Connection], payload: Any
    ) -> None:
        """A JSON array, string, number or null as header raises ``ValueError`` naming the JSON-object rule."""
        sender, receiver = pipe
        sender.send_bytes(json.dumps(payload).encode("utf-8"))

        with pytest.raises(ValueError, match=re.escape("message header must be a JSON object")):
            receive_message(conn=receiver)

    @pytest.mark.parametrize("count", [-1, "2", 1.0, None])
    def test_table_count_that_is_not_a_non_negative_integer_is_refused(
        self, *, pipe: tuple[Connection, Connection], count: Any
    ) -> None:
        """A negative, string, float or null table count raises ``ValueError`` naming the count rule."""
        sender, receiver = pipe
        sender.send_bytes(json.dumps({"type": "ok", "tables": count}).encode("utf-8"))

        with pytest.raises(ValueError, match=re.escape("message table count must be a non-negative integer")):
            receive_message(conn=receiver)

    def test_missing_table_count_means_no_tables(self, *, pipe: tuple[Connection, Connection]) -> None:
        """A header without ``tables`` is accepted and yields no tables."""
        sender, receiver = pipe
        sender.send_bytes(json.dumps({"type": "ok"}).encode("utf-8"))

        assert receive_message(conn=receiver) == ({"type": "ok"}, [])


class TestDescribeException:
    """Error descriptions are one bounded line."""

    @pytest.mark.parametrize("extra", [0, 1])
    def test_description_is_cut_at_the_maximum_length(self, *, extra: int) -> None:
        """A description of exactly the limit is kept whole; one character more is cut to the limit."""
        prefix = "ValueError: "
        exc = ValueError("x" * (MAX_ERROR_LENGTH - len(prefix) + extra))

        description = describe_exception(exc=exc)

        assert len(description) == MAX_ERROR_LENGTH
        assert description == (prefix + "x" * (MAX_ERROR_LENGTH - len(prefix) + extra))[:MAX_ERROR_LENGTH]
