# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Entity extraction from documents of any length, in as many LLM calls as needed.

The extractor knows nothing about providers, prompts or document types. The caller supplies the
LLM call and the prompt builder, so it can be used without an ``ExtractOperator``.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

from docpipe.core.operators.extract.services.page_chunker import (
    PageChunk,
    build_markdown_chunks,
    default_estimate_tokens,
)
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.llm import parse_llm_json_response

logger = get_logger()

DEFAULT_MAX_INPUT_TOKENS: Final[int] = 4096
MIN_CONTENT_TOKENS: Final[int] = 256
TABLE_HEADER_MAX_CHARS: Final[int] = 600
RETRY_NOTE: Final[str] = (
    "\n\nAn earlier reply to this request was not the complete JSON object. Reply with that JSON object only. "
    "Include every requested field, and use null for a value that is not in the document."
)

_TABLE_SEPARATOR_CHARS: Final[frozenset[str]] = frozenset("|:- \t")


class LLMCall(Protocol):
    """Sends one prompt to a model and returns its reply."""

    def __call__(self, *, system_prompt: str, user_prompt: str) -> str:
        """Return the reply of the model."""
        ...


class PromptBuilder(Protocol):
    """Builds the prompts for a piece of document text."""

    def __call__(self, *, content: str, schema: dict[str, Any] | None) -> tuple[str, str]:
        """Return the system prompt and the user prompt."""
        ...


class EntityExtractionChunksError(Exception):
    """Raised when no part of a document could be processed."""


class _EmptyReplyError(ValueError):
    """Raised when the model replies with an empty object although fields were requested."""


@dataclass(slots=True)
class ExtractionOutcome:
    """Result of extracting entities from one document.

    Attributes:
        entities: Merged entities.
        llm_calls: Number of LLM calls made, including repeated ones.
        chunks: Number of parts that were processed.
        failed_chunks: Number of parts that gave no usable result.
    """

    entities: dict[str, Any] = field(default_factory=dict)
    llm_calls: int = 0
    chunks: int = 0
    failed_chunks: int = 0


class LayoutAwareEntityExtractor:
    """Extracts entities in one call when the document fits, and part by part when it does not."""

    def __init__(
        self,
        *,
        llm_call: LLMCall,
        build_prompt: PromptBuilder,
        max_input_tokens: int = DEFAULT_MAX_INPUT_TOKENS,
        max_content_tokens: int | None = None,
        parse_response: Callable[[str], Any] = parse_llm_json_response,
        estimate_tokens: Callable[[str], int] = default_estimate_tokens,
        is_fatal_error: Callable[[Exception], bool] | None = None,
    ) -> None:
        """Initialize the extractor.

        Args:
            llm_call: Sends a system and a user prompt to the model.
            build_prompt: Builds the prompts for a piece of text and a schema.
            max_input_tokens: Limit for the whole prompt of one call.
            max_content_tokens: Limit for the document text of one call. Replaces ``max_input_tokens`` when set.
            parse_response: Turns a reply into a dictionary. Raises when the reply is not valid.
            estimate_tokens: Token counting function.
            is_fatal_error: Tells whether an error of ``llm_call`` makes further calls pointless.
        """
        self._llm_call = llm_call
        self._build_prompt = build_prompt
        self._max_input_tokens = max_input_tokens
        self._max_content_tokens = max_content_tokens
        self._parse_response = parse_response
        self._estimate_tokens = estimate_tokens
        self._is_fatal_error = is_fatal_error

    def extract(
        self,
        *,
        content: str,
        schema: dict[str, Any] | None = None,
        template: dict[str, Any] | None = None,
        doc_id: str = "unknown",
    ) -> ExtractionOutcome:
        """Extract entities from a document.

        Args:
            content: Full document text.
            schema: Schema passed to the prompt builder.
            template: Expected shape of the result: null or a hint for a scalar, a dictionary for a nested
                object, a list for repeated items. Without it, all parts are always processed, and a
                reply can have any fields.
            doc_id: Name of the document in log messages.

        Returns:
            The merged entities with call statistics.

        Raises:
            EntityExtractionChunksError: If no part of a split document gave a usable reply.
            Exception: Any error of the LLM call, or two unusable replies, when the document fits one call.
                Also a fatal error of the LLM call.
        """
        overhead = self._prompt_overhead(schema=schema)
        budget = self._content_budget(overhead=overhead)
        if self._estimate_tokens(content) <= budget:
            return self._extract_single(content=content, schema=schema, template=template, doc_id=doc_id)

        overhead += self._estimate_tokens("x" * TABLE_HEADER_MAX_CHARS)
        chunks = build_markdown_chunks(
            content=content,
            budget_tokens=self._content_budget(overhead=overhead),
            estimate_tokens=self._estimate_tokens,
        )
        return self._extract_chunks(chunks=chunks, schema=schema, template=template, doc_id=doc_id)

    def _prompt_overhead(self, *, schema: dict[str, Any] | None) -> int:
        """Return the tokens of the prompt without document text. Zero when only the document text is limited."""
        if self._max_content_tokens is not None:
            return 0
        system_prompt, user_prompt = self._build_prompt(content="", schema=schema)
        return self._estimate_tokens(system_prompt) + self._estimate_tokens(user_prompt + RETRY_NOTE)

    def _content_budget(self, *, overhead: int) -> int:
        """Return how many tokens of document text fit one call."""
        if self._max_content_tokens is not None:
            return max(MIN_CONTENT_TOKENS, self._max_content_tokens - overhead)

        budget = self._max_input_tokens - overhead
        if budget < MIN_CONTENT_TOKENS:
            logger.warning(
                "The prompt and schema take about %d tokens, which leaves too little of max_input_tokens=%d. "
                "Using %d tokens of document text per call. Increase max_input_tokens.",
                overhead,
                self._max_input_tokens,
                MIN_CONTENT_TOKENS,
            )
            return MIN_CONTENT_TOKENS
        return budget

    def _extract_single(
        self, *, content: str, schema: dict[str, Any] | None, template: dict[str, Any] | None, doc_id: str
    ) -> ExtractionOutcome:
        """Extract from a document that fits one call. Two unusable replies are an error."""
        outcome = ExtractionOutcome(chunks=1)
        outcome.entities = self._ask(content=content, schema=schema, template=template, outcome=outcome, doc_id=doc_id)
        return outcome

    def _extract_chunks(
        self,
        *,
        chunks: list[PageChunk],
        schema: dict[str, Any] | None,
        template: dict[str, Any] | None,
        doc_id: str,
    ) -> ExtractionOutcome:
        """Extract part by part and merge the results.

        Data rows or text of the previous part are not repeated as context: models extract them again,
        even when told not to.
        """
        outcome = ExtractionOutcome()
        last_error = ""
        any_usable = False
        open_rows: list[str] = []

        for number, chunk in enumerate(chunks, start=1):
            header = _table_header(open_rows=open_rows, content=chunk.content)
            open_rows = _open_table_rows(text=chunk.content, earlier=open_rows)
            outcome.chunks += 1
            try:
                entities = self._ask(
                    content=header + chunk.content, schema=schema, template=template, outcome=outcome, doc_id=doc_id
                )
                merge_entities(target=outcome.entities, source=entities)
                any_usable = True
            except _EmptyReplyError as exc:
                # Models also answer {} for a part that holds none of the values. That is no loss.
                last_error = str(exc)
                logger.debug("Part %d of %d of document %s gave no values", number, len(chunks), doc_id)
            except Exception as exc:
                if self._is_fatal_error is not None and self._is_fatal_error(exc):
                    raise
                outcome.failed_chunks += 1
                last_error = str(exc)
                logger.warning(
                    "Entity extraction failed for part %d of %d of document %s: %s", number, len(chunks), doc_id, exc
                )

            if number < len(chunks) and is_complete(template=template, entities=outcome.entities):
                logger.debug("All fields are filled after part %d of %d", number, len(chunks))
                break

        if not any_usable:
            raise EntityExtractionChunksError(
                f"Entity extraction failed for all {len(chunks)} parts of the document. Last error: {last_error}"
            )
        return outcome

    def _ask(
        self,
        *,
        content: str,
        schema: dict[str, Any] | None,
        template: dict[str, Any] | None,
        outcome: ExtractionOutcome,
        doc_id: str,
    ) -> dict[str, Any]:
        """Return the entities in a piece of text. Ask once more when the reply is unusable.

        The unusable reply is not sent back. It can be as long as the document text, and would exceed
        the input limit.
        """
        system_prompt, user_prompt = self._build_prompt(content=content, schema=schema)
        outcome.llm_calls += 1
        reply = self._llm_call(system_prompt=system_prompt, user_prompt=user_prompt)
        try:
            return self._parse_object(reply=reply, template=template)
        except Exception as exc:
            logger.warning("Unusable reply of the model for document %s, asking once more: %s", doc_id, exc)

        outcome.llm_calls += 1
        reply = self._llm_call(system_prompt=system_prompt, user_prompt=user_prompt + RETRY_NOTE)
        return self._parse_object(reply=reply, template=template)

    def _parse_object(self, *, reply: str, template: dict[str, Any] | None) -> dict[str, Any]:
        """Parse a reply that must be an object with at least one of the requested fields.

        A field with a null value counts. A list with one object is accepted, because models return it
        at times. Without a template, any object is accepted.
        """
        entities = self._parse_response(reply)
        if isinstance(entities, list) and len(entities) == 1:
            entities = entities[0]
        if not isinstance(entities, dict):
            raise TypeError(f"expected a JSON object, got {type(entities).__name__}")
        if template and not entities:
            raise _EmptyReplyError("the JSON object is empty")
        if template and entities.keys().isdisjoint(template):
            raise ValueError("the JSON object holds none of the requested fields")
        return entities


def has_value(value: Any) -> bool:
    """Tell whether a value, or anything inside it, is not null and not blank."""
    if isinstance(value, dict):
        return any(has_value(item) for item in value.values())
    if isinstance(value, list):
        return any(has_value(item) for item in value)
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def merge_entities(*, target: dict[str, Any], source: dict[str, Any]) -> None:
    """Merge the entities of a later part into those of the earlier parts, in place.

    The first non-empty scalar wins, lists are concatenated and nested objects are merged field by
    field. A later true replaces a false, because false often only means that the part does not mention
    the topic. List items without any value are dropped, because a model often returns the empty row of
    the template for a part that has no rows.

    Args:
        target: Entities found so far. Modified in place.
        source: Entities of the next part. Not modified.
    """
    for key, value in source.items():
        current = target.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merge_entities(target=current, source=value)
        elif isinstance(current, list) and isinstance(value, list):
            current.extend(_copy_without_empty_rows(value))
        elif (
            key not in target
            or (has_value(value) and not has_value(current))
            or (_is_boolean(value, expected=True) and _is_boolean(current, expected=False))
        ):
            target[key] = _copy_without_empty_rows(value)


def is_complete(*, template: dict[str, Any] | None, entities: dict[str, Any]) -> bool:
    """Tell whether later parts of the document can add nothing.

    That is the case when the template has only scalar fields and all of them have a value. A list
    can always grow, and a later true replaces a false, so a result with either is never complete.

    Args:
        template: Expected shape of the result.
        entities: Entities found so far.
    """
    if not template or any(_has_list(value) for value in entities.values()):
        return False
    for key, expected in template.items():
        value = entities.get(key)
        if isinstance(expected, list):
            return False
        if isinstance(expected, dict) and expected:
            if not isinstance(value, dict) or not is_complete(template=expected, entities=value):
                return False
        elif not has_value(value) or _is_boolean(value, expected=False):
            return False
    return True


def _is_boolean(value: Any, *, expected: bool) -> bool:
    """Tell whether a value is the expected boolean, as a JSON boolean or as text."""
    if isinstance(value, str):
        return value.strip().lower() == str(expected).lower()
    return value is expected


def _copy_without_empty_rows(value: Any) -> Any:
    """Return a deep copy of a value in which no list has an item without any value."""
    if isinstance(value, dict):
        return {key: _copy_without_empty_rows(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_without_empty_rows(item) for item in value if has_value(item)]
    return value


def _has_list(value: Any) -> bool:
    """Tell whether a value is a list or an object that contains one."""
    if isinstance(value, dict):
        return any(_has_list(item) for item in value.values())
    return isinstance(value, list)


def _open_table_rows(*, text: str, earlier: list[str]) -> list[str]:
    """Return the first two rows of the table that is still open at the end of a text.

    Args:
        text: Text of one part.
        earlier: Result of this function for the part before it.
    """
    rows: list[str] = []
    for line in reversed(text.splitlines()):
        if not _is_table_row(line):
            break
        rows.append(line)
    else:
        rows.extend(reversed(earlier))  # The whole part is inside a table that began earlier.
    return rows[::-1][:2]


def _table_header(*, open_rows: list[str], content: str) -> str:
    """Return the header to repeat before a part that continues a table, or an empty string."""
    first_line = content.split("\n", 1)[0]
    if not open_rows or not _is_table_row(first_line):
        return ""
    second_row = [*open_rows, first_line][1].strip()
    if "-" not in second_row or not _TABLE_SEPARATOR_CHARS.issuperset(second_row):
        return ""  # Rows without a header, which is not a markdown table.
    # Tables are padded to the width of their longest cell. The padding has no meaning.
    header = "".join(f"{re.sub(r'-{3,}', '---', ' '.join(row.split()))}\n" for row in open_rows)
    return header if len(header) <= TABLE_HEADER_MAX_CHARS else ""


def _is_table_row(line: str) -> bool:
    """Tell whether a line is a row of a markdown table."""
    return line.lstrip().startswith("|")
