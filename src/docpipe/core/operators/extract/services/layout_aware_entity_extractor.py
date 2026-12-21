# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Entity extraction from documents of any length, in as many LLM calls as needed.

The extractor knows nothing about providers, prompts or document types. The caller supplies the
LLM call and the prompt builder, so it can be used without an ``ExtractOperator``.
"""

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
TAIL_LINES: Final[int] = 4
TAIL_MAX_CHARS: Final[int] = 600

_CONTEXT_TEMPLATE: Final[str] = (
    "[CONTEXT: end of the previous part. It was already processed. Use it only to understand "
    "the text that follows, and do not extract values from it.]\n"
    "{tail}\n"
    "[END OF CONTEXT]\n\n"
)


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


@dataclass(slots=True)
class ExtractionOutcome:
    """Result of extracting entities from one document.

    Attributes:
        entities: Merged entities.
        llm_calls: Number of LLM calls made.
        failed_chunks: Number of parts that gave no usable result.
    """

    entities: dict[str, Any] = field(default_factory=dict)
    llm_calls: int = 0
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
        self, *, content: str, schema: dict[str, Any] | None = None, template: dict[str, Any] | None = None
    ) -> ExtractionOutcome:
        """Extract entities from a document.

        Args:
            content: Full document text.
            schema: Schema passed to the prompt builder.
            template: Expected shape of the result: null or a hint for a scalar, a dictionary for a nested
                object, a list for repeated items. Without it, all parts are always processed.

        Returns:
            The merged entities with call statistics.

        Raises:
            EntityExtractionChunksError: If every part of a split document failed.
            Exception: Any error of the LLM call when the document fits one call, or a fatal one.
        """
        overhead = self._prompt_overhead(schema=schema)
        budget = self._content_budget(overhead=overhead)
        if self._estimate_tokens(content) <= budget:
            return self._extract_single(content=content, schema=schema)

        overhead += self._estimate_tokens(_CONTEXT_TEMPLATE.format(tail="x" * TAIL_MAX_CHARS))
        chunks = build_markdown_chunks(
            content=content,
            budget_tokens=self._content_budget(overhead=overhead),
            estimate_tokens=self._estimate_tokens,
        )
        return self._extract_chunks(chunks=chunks, schema=schema, template=template)

    def _prompt_overhead(self, *, schema: dict[str, Any] | None) -> int:
        """Return the tokens of the prompt without document text. Zero when only the document text is limited."""
        if self._max_content_tokens is not None:
            return 0
        system_prompt, user_prompt = self._build_prompt(content="", schema=schema)
        return self._estimate_tokens(system_prompt) + self._estimate_tokens(user_prompt)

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

    def _extract_single(self, *, content: str, schema: dict[str, Any] | None) -> ExtractionOutcome:
        """Extract from a document that fits one call. An invalid reply gives no entities."""
        reply = self._call(content=content, schema=schema)
        try:
            entities = self._parse_object(reply)
        except Exception as exc:
            logger.warning("The reply of the model is not a JSON object; no entities extracted: %s", type(exc).__name__)
            entities = {}
        return ExtractionOutcome(entities=entities, llm_calls=1)

    def _extract_chunks(
        self, *, chunks: list[PageChunk], schema: dict[str, Any] | None, template: dict[str, Any] | None
    ) -> ExtractionOutcome:
        """Extract part by part and merge the results."""
        outcome = ExtractionOutcome()
        last_error = ""
        tail = ""

        for number, chunk in enumerate(chunks, start=1):
            context = _CONTEXT_TEMPLATE.format(tail=tail) if tail else ""
            tail = _tail_of(chunk.content)
            outcome.llm_calls += 1
            try:
                entities = self._parse_object(self._call(content=context + chunk.content, schema=schema))
                merge_entities(target=outcome.entities, source=entities)
            except Exception as exc:
                if self._is_fatal_error is not None and self._is_fatal_error(exc):
                    raise
                outcome.failed_chunks += 1
                tail = ""  # The next prompt must not say that this part was processed.
                last_error = str(exc)
                logger.warning("Entity extraction failed for part %d of %d: %s", number, len(chunks), exc)

            if number < len(chunks) and is_complete(template=template, entities=outcome.entities):
                logger.debug("All fields are filled after part %d of %d", number, len(chunks))
                break

        if outcome.failed_chunks == outcome.llm_calls:
            raise EntityExtractionChunksError(
                f"Entity extraction failed for all {len(chunks)} parts of the document. Last error: {last_error}"
            )
        return outcome

    def _parse_object(self, reply: str) -> dict[str, Any]:
        """Parse a reply that must be an object. Accepts a list with one object, which models return at times."""
        entities = self._parse_response(reply)
        if isinstance(entities, list) and len(entities) == 1:
            entities = entities[0]
        if not isinstance(entities, dict):
            raise TypeError(f"expected a JSON object, got {type(entities).__name__}")
        return entities

    def _call(self, *, content: str, schema: dict[str, Any] | None) -> str:
        """Build the prompts for a piece of text and call the model."""
        system_prompt, user_prompt = self._build_prompt(content=content, schema=schema)
        return self._llm_call(system_prompt=system_prompt, user_prompt=user_prompt)


def has_value(value: Any) -> bool:
    """Tell whether a value, or anything inside it, is not null and not empty."""
    if isinstance(value, dict):
        return any(has_value(item) for item in value.values())
    if isinstance(value, list):
        return any(has_value(item) for item in value)
    return value is not None and value != ""


def merge_entities(*, target: dict[str, Any], source: dict[str, Any]) -> None:
    """Merge the entities of a later part into those of the earlier parts, in place.

    The first non-empty scalar wins, lists are concatenated and nested objects are merged field by
    field. List items without any value are dropped, because a model often returns the empty row of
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
        elif key not in target or (has_value(value) and not has_value(current)):
            target[key] = _copy_without_empty_rows(value)


def is_complete(*, template: dict[str, Any] | None, entities: dict[str, Any]) -> bool:
    """Tell whether later parts of the document can add nothing.

    That is the case when the template has only scalar fields and all of them have a value. A list
    can always grow, so a template or a result with a list is never complete.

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
        elif not has_value(value):
            return False
    return True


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


def _tail_of(text: str) -> str:
    """Return the last non-empty lines of a text, limited in length."""
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-TAIL_LINES:])[-TAIL_MAX_CHARS:]
