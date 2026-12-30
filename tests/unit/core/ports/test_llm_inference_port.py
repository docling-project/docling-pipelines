# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the default validation of the LLMInferencePort abstract interface."""

from typing import Any

from docpipe.core.constants.constants import LLMConstants
from docpipe.core.ports.llm_inference_port import LLMInferencePort


class _MinimalInferencePort(LLMInferencePort):
    """Concrete port that implements only the abstract methods and keeps the default validation."""

    def chat(self, *, messages: list[dict[str, str]], **kwargs: Any) -> str:
        """Return a fixed reply."""
        return "reply"

    def generate(self, *, prompt: str, **kwargs: Any) -> str:
        """Return a fixed completion."""
        return "completion"


def test_default_validation_reports_valid_inference_context():
    """Without an override, ``validate`` reports exactly a valid result in the inference context."""
    assert _MinimalInferencePort().validate() == {
        LLMConstants.ValidationKeys.VALID: True,
        LLMConstants.ValidationKeys.CONTEXT: LLMConstants.ValidationContexts.INFERENCE,
    }
