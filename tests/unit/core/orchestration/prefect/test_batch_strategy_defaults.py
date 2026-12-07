# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Batch execution defaults: the default strategy and the inline parameter size limit from the environment."""

from unittest.mock import create_autospec, patch

import pytest

from docpipe.core.constants import EnvironmentVariables
from docpipe.core.orchestration.batch_manager import BatchManager
from docpipe.core.orchestration.prefect.adapters.factories.batch_execution_factory import BatchExecutionFactory
from docpipe.core.orchestration.prefect.adapters.thread_pool_adapter import ThreadPoolAdapter
from docpipe.core.orchestration.prefect.domain.models import BatchStrategyConstants, ExecutionStrategyType
from docpipe.core.orchestration.prefect.prefect_engine import PrefectEngine


class TestDefaultStrategy:
    """``BatchExecutionFactory.get_default_strategy``."""

    def test_default_strategy_is_a_thread_pool_bound_to_the_engine_and_batch_manager(self) -> None:
        """The default is a ``ThreadPoolAdapter`` named ``thread-pool`` holding the given engine and batch manager."""
        engine = create_autospec(PrefectEngine, instance=True)
        batch_manager = create_autospec(BatchManager, instance=True)

        strategy = BatchExecutionFactory.get_default_strategy(prefect_engine=engine, batch_manager=batch_manager)

        assert isinstance(strategy, ThreadPoolAdapter)
        assert strategy.get_strategy_name() == ExecutionStrategyType.THREAD_POOL
        assert (strategy.prefect_engine, strategy.batch_manager) == (engine, batch_manager)


class TestInlineSizeLimitFromEnvironment:
    """The environment fallback of ``BatchStrategyConstants.get_inline_size_limit``."""

    @pytest.mark.parametrize(
        ("env_value", "expected"),
        [
            ("-1", BatchStrategyConstants.DEFAULT_INLINE_SIZE_LIMIT_BYTES),
            ("0", BatchStrategyConstants.DEFAULT_INLINE_SIZE_LIMIT_BYTES),
            ("1", 1),
        ],
    )
    def test_only_a_positive_environment_value_overrides_the_default(
        self, *, monkeypatch: pytest.MonkeyPatch, env_value: str, expected: int
    ) -> None:
        """With no usable Prefect setting, ``1`` is taken as the limit while ``0`` and ``-1`` fall back to 512 KB."""
        monkeypatch.setenv(EnvironmentVariables.PREFECT_SERVER_API_MAX_PARAMETER_SIZE, env_value)

        with patch("prefect.settings.get_current_settings", side_effect=RuntimeError("no settings")):
            assert BatchStrategyConstants.get_inline_size_limit() == expected
