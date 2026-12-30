# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for SecretValue serialisation hooks and SecretRegistry handling of structured values.

Each registry test uses its own SecretRegistry instance, so the process-wide registry is untouched.
"""

import json
import re

import pytest

from docpipe.integrations.secrets.registry import MASK, SecretRegistry
from docpipe.integrations.secrets.secret_value import SecretValue

RUN = "run-structured"


class TestSecretValueSerialisationHooks:
    """Both pickling hooks refuse, whichever one a serialiser calls."""

    @pytest.mark.parametrize(
        "hook",
        [lambda secret: secret.__reduce__(), lambda secret: secret.__reduce_ex__(2)],
        ids=["reduce", "reduce_ex"],
    )
    def test_reduce_hooks_refuse(self, hook):
        """Calling ``__reduce__`` or ``__reduce_ex__`` raises TypeError instead of exposing the value."""
        secret = SecretValue(value="hook-secret-value")  # pragma: allowlist secret

        with pytest.raises(TypeError, match=re.escape("SecretValue cannot be pickled")):
            hook(secret)


class TestRegistryStructuredValues:
    """Registering parsed structured secrets (JSON objects and arrays)."""

    def test_list_items_and_the_list_itself_are_scrubbed(self):
        """Every string in a list, and the list's JSON form as a whole, is replaced by the mask."""
        registry = SecretRegistry()
        hosts = ["alpha-secret-host", "beta-secret-host"]
        registry.register(run_id=RUN, value={"hosts": hosts})

        assert registry.scrub_text(text="connect to beta-secret-host now") == f"connect to {MASK} now"
        assert registry.scrub_text(text=f"hosts={json.dumps(hosts)}") == f"hosts={MASK}"

    def test_tuple_items_are_scrubbed(self):
        """Strings held in a tuple are registered like list items."""
        registry = SecretRegistry()
        registry.register(run_id=RUN, value=("tuple-secret-item",))

        assert registry.scrub_text(text="value tuple-secret-item") == f"value {MASK}"

    def test_string_leaves_are_scrubbed_next_to_other_leaf_types(self):
        """String leaves are scrubbed in a structure that also holds numbers, null and an empty list."""
        registry = SecretRegistry()
        value = {"user": "svc-structured-user", "port": 5432, "proxy": None, "tags": []}

        assert registry.register(run_id=RUN, value=value) > 0
        assert registry.scrub_text(text="login svc-structured-user") == f"login {MASK}"
        assert registry.scrub_text(text=json.dumps(value)) == MASK
