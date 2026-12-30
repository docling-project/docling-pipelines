# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for resolver rules on stored values, unparseable destinations and provider selection.

Uses the recording fake provider and operator stand-ins of ``test_resolver``; no vault is contacted.
"""

from typing import Any

import pytest

from docpipe.integrations.secrets.resolver import SecretErrorCategory, SecretResolutionError, resolve_node_config
from docpipe.integrations.secrets.secret_provider import clear_providers, register_provider
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from tests.unit.integrations.secrets.test_resolver import FakeOperator, ProviderScopedOperator, RecordingProvider

PASSWORD_REFERENCE = "vault://hashicorp/app/credentials#password"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _isolate():
    """Start and end every test without registered providers or a loaded configuration."""
    clear_providers()
    DocpipeConfigLoader.reset()
    yield
    clear_providers()
    DocpipeConfigLoader.reset()


def _allow(*, destinations: list[str] | None = None) -> None:
    """Permit every hashicorp path and, optionally, the given destination host patterns."""
    vault: dict[str, Any] = {"allowed_paths": ["hashicorp:**"]}
    if destinations is not None:
        vault["allowed_destinations"] = destinations
    DocpipeConfigLoader._config = {"secrets": {"vault": vault}}


def _provider(stored: Any) -> RecordingProvider:
    """Register a fake provider whose only secret is ``app/credentials#password`` holding ``stored``."""
    fake = RecordingProvider(secrets={"app/credentials": {"password": stored}})
    register_provider(name="hashicorp", provider=fake)
    return fake


def _resolve_error(*, config: dict[str, Any], operator: Any = FakeOperator) -> SecretResolutionError:
    """Resolve ``config`` and return the SecretResolutionError it must raise."""
    with pytest.raises(SecretResolutionError) as info:
        resolve_node_config(node_name="node_a", operator_class=operator, config=config)
    return info.value


class TestStoredValueRules:
    """What the resolver accepts from a provider."""

    def test_value_that_only_looks_like_json_is_used_verbatim(self):
        """A stored password starting with "{" that is not valid JSON resolves to exactly that text."""
        _allow()
        _provider("{curly-start-password")  # pragma: allowlist secret

        operator: Any = FakeOperator
        resolved = resolve_node_config(
            node_name="node_a", operator_class=operator, config={"password": PASSWORD_REFERENCE}
        )

        assert resolved["password"].reveal() == "{curly-start-password"  # pragma: allowlist secret

    @pytest.mark.parametrize("stored", [1234, None, {"nested": "value"}], ids=["int", "none", "dict"])
    def test_non_string_value_is_rejected(self, stored):
        """A provider returning anything but a string fails with VALUE_MUST_BE_STRING for that field."""
        _allow()
        _provider(stored)

        error = _resolve_error(config={"password": PASSWORD_REFERENCE})

        assert error.category is SecretErrorCategory.VALUE_MUST_BE_STRING
        assert error.config_key == "password"


class TestUnparseableDestination:
    """Literal destinations whose host cannot be parsed."""

    @pytest.mark.parametrize(
        "endpoint",
        ["https://[::1", "https://store.example.internal]:443"],
        ids=["unclosed-bracket", "stray-bracket"],
    )
    def test_unparseable_destination_is_not_permitted(self, endpoint):
        """A destination URL that urlsplit rejects is treated as outside the policy; no secret is read."""
        _allow(destinations=["*"])
        fake = _provider("app-password")  # pragma: allowlist secret

        error = _resolve_error(config={"endpoint_url": endpoint, "password": PASSWORD_REFERENCE})

        assert error.category is SecretErrorCategory.NOT_PERMITTED
        assert error.config_key == "endpoint_url"
        assert fake.calls == []


class TestProviderSelection:
    """Provider-scoped declarations when the node does not select a provider by name."""

    @pytest.mark.parametrize(
        "selection",
        [{}, {"provider": ["s3"]}],
        ids=["no-provider", "non-string-provider"],
    )
    def test_reference_is_not_secret_capable_without_a_selected_provider(self, selection):
        """Without a string provider selector no provider-scoped field is secret-capable; no secret is read."""
        _allow()
        fake = _provider("app-password")  # pragma: allowlist secret
        config = {**selection, "provider_config": {"secret_key": PASSWORD_REFERENCE}}

        error = _resolve_error(config=config, operator=ProviderScopedOperator)

        assert error.category is SecretErrorCategory.NOT_PERMITTED
        assert error.config_key == "provider_config.secret_key"
        assert fake.calls == []
