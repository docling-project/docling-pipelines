# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""DataCardMapper - conversion from the data card domain model to its response DTO."""

from collections.abc import Mapping

from docpipe.api.dto.data_card_dto import DataCardResponse
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard


class DataCardMapper:
    """Static mapper from a ``DataCard`` to ``DataCardResponse``."""

    @staticmethod
    def to_response(*, card: DataCard, flow_names: Mapping[str, str]) -> DataCardResponse:
        """Convert a card to its response.

        Args:
            card: The stored card. It is not modified.
            flow_names: Current flow names by flow ID. A flow that is not listed keeps the name recorded at run time.

        Returns:
            The response, with refreshed flow names.
        """
        data = card.to_dict()
        for flow in data["flows"]:
            details = flow["details"]
            current_name = flow_names.get(details["id"]) if details.get("id") else None
            if current_name:
                details["name"] = current_name
        return DataCardResponse.from_card_dict(data=data)
