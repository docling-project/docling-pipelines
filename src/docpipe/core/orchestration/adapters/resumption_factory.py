# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Factory wiring the resumption service to its storages and repositories."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Any, ClassVar

from docpipe.core.constants.constants import DocpipeConfigKeys, DocpipeConstants
from docpipe.core.data_access.data_access_utils import DataAccessConstants
from docpipe.core.orchestration.application.services.resumption_service import ResumptionService
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from docpipe.utils.infrastructure.filesystem import get_data_path
from docpipe.utils.infrastructure.logging import get_logger

if TYPE_CHECKING:
    from docpipe.storage.interfaces.key_value_storage_port import KeyValueStoragePort
    from docpipe.storage.interfaces.table_storage_port import TableStoragePort

logger = get_logger(__name__)


def is_resumption_enabled(*, config: dict[str, Any]) -> bool:
    """Resumption is opt-in and reads the intermediate node output, so it is inactive unless enabled or in memory."""
    if not config.get(DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION, False):
        return False
    storage_type = config.get(DocpipeConstants.DATA_STORAGE_TYPE, "")
    return bool(storage_type) and storage_type != DataAccessConstants.MEMORY


def _node_folder(*, node_name: str, output_index: int, batch_num: int | None) -> str:
    """Return the folder of a node output below the intermediate output folder.

    Sanitized and laid out the same way ``DataAccessUtils.add_node_name_to_output_folder`` does when saving:
    ``<node name>_<output index>`` and, for micro-batched runs, ``/<batch_num>``.
    """
    folder = re.sub(r"\W+", "_", f"{node_name}_{output_index}")
    return folder if batch_num is None else f"{folder}/{int(batch_num)}"


class ResumptionFactory:
    """Factory for creating resumption record and table repositories.

    Maintains registries of KeyValueStoragePort and TableStoragePort classes for resumption.
    Repositories self-register using ``@register_resumption_record_repository`` and
    ``@register_resumption_table_repository`` decorators on storage classes.
    """

    _record_repositories: ClassVar[dict[str, type[KeyValueStoragePort]]] = {}
    _table_repositories: ClassVar[dict[str, type[TableStoragePort]]] = {}

    @classmethod
    def clear_registry(cls) -> None:
        """Clear all registered repositories. Intended for test teardown only."""
        cls._record_repositories.clear()
        cls._table_repositories.clear()

    @classmethod
    def register_resumption_record_repository(cls, store_class: type[KeyValueStoragePort]) -> type[KeyValueStoragePort]:
        """Register a key-value storage class as a resumption record repository.

        Args:
            store_class: Must define a ``STORE_BACKEND`` or ``STORAGE_BACKEND`` class attribute.

        Returns:
            The store class unchanged (supports decorator chaining).

        Raises:
            TypeError: If the backend attribute is missing.
        """
        repository_type = getattr(store_class, "STORE_BACKEND", None) or getattr(store_class, "STORAGE_BACKEND", None)
        if not repository_type:
            raise TypeError(
                f"Record repository class {store_class.__name__} must define STORE_BACKEND or STORAGE_BACKEND"
            )

        if repository_type in cls._record_repositories:
            logger.warning(
                "Resumption record repository backend '%s' is already registered. Overwriting.", repository_type
            )

        cls._record_repositories[repository_type] = store_class
        logger.debug("Registered resumption record repository: %s", repository_type)
        return store_class

    @classmethod
    def register_resumption_table_repository(cls, store_class: type[TableStoragePort]) -> type[TableStoragePort]:
        """Register a table storage class as a resumption table repository.

        Args:
            store_class: Must define a ``STORE_BACKEND`` or ``STORAGE_BACKEND`` class attribute.

        Returns:
            The store class unchanged (supports decorator chaining).

        Raises:
            TypeError: If the backend attribute is missing.
        """
        repository_type = getattr(store_class, "STORE_BACKEND", None) or getattr(store_class, "STORAGE_BACKEND", None)
        if not repository_type:
            raise TypeError(
                f"Table repository class {store_class.__name__} must define STORE_BACKEND or STORAGE_BACKEND"
            )

        if repository_type in cls._table_repositories:
            logger.warning(
                "Resumption table repository backend '%s' is already registered. Overwriting.", repository_type
            )

        cls._table_repositories[repository_type] = store_class
        logger.debug("Registered resumption table repository: %s", repository_type)
        return store_class

    @classmethod
    def _ensure_registered(cls) -> None:
        """Ensure built-in storage classes are imported and registered."""
        if not cls._record_repositories or not cls._table_repositories:
            # Lazy import to avoid circular dependencies during module loading
            from docpipe.storage.file_system.key_value_file_system_storage import (  # noqa: F401
                KeyValueFileSystemStorage,
            )
            from docpipe.storage.file_system.table_file_system_storage import (  # noqa: F401
                TableFileSystemStorage,
            )

    @classmethod
    def list_record_repositories(cls) -> list[str]:
        """Return all registered record repository backend names."""
        cls._ensure_registered()
        return list(cls._record_repositories.keys())

    @classmethod
    def list_table_repositories(cls) -> list[str]:
        """Return all registered table repository backend names."""
        cls._ensure_registered()
        return list(cls._table_repositories.keys())

    @classmethod
    def create_record_repository(
        cls,
        *,
        repository_type: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> KeyValueStoragePort:
        """Create a record repository instance based on configuration.

        If repository_type or config is not provided, reads from docling-pipelines-config.yaml.
        """
        cls._ensure_registered()
        if repository_type is None or config is None:
            resumption_cfg = DocpipeConfigLoader.get(key=DocpipeConfigKeys.RESUMPTION, default={}) or {}
            rec_cfg = resumption_cfg.get(DocpipeConfigKeys.RECORD_REPOSITORY, {}) or {}
            if repository_type is None:
                repository_type = rec_cfg.get(DocpipeConfigKeys.TYPE, "filesystem")
            if config is None:
                config = rec_cfg.get(DocpipeConfigKeys.CONFIG, {}) or {}

        if repository_type not in cls._record_repositories:
            available = ", ".join(cls._record_repositories.keys()) or "none"
            raise DocpipeException(
                f"Unknown resumption record repository type: '{repository_type}'. Available: {available}"
            )

        store_class = cls._record_repositories[repository_type]
        base_dir = (
            get_data_path()
            if os.getenv(DocpipeConstants.DOCPIPE_DATA_PATH)
            else (config.get(DocpipeConfigKeys.BASE_DIR) or get_data_path())
        )
        return store_class(base_dir=base_dir)

    @classmethod
    def create_table_repository(
        cls,
        *,
        repository_type: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> TableStoragePort:
        """Create a table repository instance based on configuration.

        If repository_type or config is not provided, reads from docling-pipelines-config.yaml.
        """
        cls._ensure_registered()
        if repository_type is None or config is None:
            resumption_cfg = DocpipeConfigLoader.get(key=DocpipeConfigKeys.RESUMPTION, default={}) or {}
            tbl_cfg = resumption_cfg.get(DocpipeConfigKeys.TABLE_REPOSITORY, {}) or {}
            if repository_type is None:
                repository_type = tbl_cfg.get(DocpipeConfigKeys.TYPE, "filesystem")
            if config is None:
                config = tbl_cfg.get(DocpipeConfigKeys.CONFIG, {}) or {}

        if repository_type not in cls._table_repositories:
            available = ", ".join(cls._table_repositories.keys()) or "none"
            raise DocpipeException(
                f"Unknown resumption table repository type: '{repository_type}'. Available: {available}"
            )

        store_class = cls._table_repositories[repository_type]
        base_dir = (
            get_data_path()
            if os.getenv(DocpipeConstants.DOCPIPE_DATA_PATH)
            else (config.get(DocpipeConfigKeys.BASE_DIR) or get_data_path())
        )
        return store_class(base_dir=base_dir)

    @classmethod
    def create_resumption_service(cls, *, config: dict[str, Any]) -> ResumptionService | None:
        """Create a ResumptionService for the given flow/operator config, or None when resumption is inactive.

        Failure records live in the configured record_repository. The node outputs are read from the configured
        table_repository.
        """
        if not is_resumption_enabled(config=config):
            return None
        job_id = str(config.get(DocpipeConstants.JOB_ID))

        def output_table_name(*, job_run_id: str, node_name: str, output_index: int, batch_num: int | None) -> str:
            folder = _node_folder(node_name=node_name, output_index=output_index, batch_num=batch_num)
            return f"{job_id}/{job_run_id}/data/{folder}"

        record_storage = cls.create_record_repository()
        table_storage = cls.create_table_repository()

        return ResumptionService(
            record_storage=record_storage,
            table_storage=table_storage,
            output_table_name=output_table_name,
            max_retry_attempts=int(
                config.get(DocpipeConstants.MAX_RETRY_ATTEMPTS, DocpipeConstants.DEFAULT_MAX_RETRY_ATTEMPTS)
            ),
        )


def register_resumption_record_repository(
    store_class: type[KeyValueStoragePort],
) -> type[KeyValueStoragePort]:
    """Register a key-value storage class as a resumption record repository via decorator."""
    return ResumptionFactory.register_resumption_record_repository(store_class)


def register_resumption_table_repository(
    store_class: type[TableStoragePort],
) -> type[TableStoragePort]:
    """Register a table storage class as a resumption table repository via decorator."""
    return ResumptionFactory.register_resumption_table_repository(store_class)


def create_resumption_service(*, config: dict[str, Any]) -> ResumptionService | None:
    """Create a ResumptionService for the given flow/operator config, or None when resumption is inactive."""
    return ResumptionFactory.create_resumption_service(config=config)
