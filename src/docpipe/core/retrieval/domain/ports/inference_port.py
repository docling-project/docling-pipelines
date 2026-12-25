# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for asking a language model."""

from abc import ABC, abstractmethod


class InferencePort(ABC):
    """Calls the model that writes answers."""

    @abstractmethod
    async def chat(self, *, messages: list[dict[str, str]]) -> str:
        """Return the model's reply, without blocking the event loop."""
