# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Factory wiring the resumption service to its storages and repositories."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from docpipe.core.constants.constants import DocpipeConfigKeys, DocpipeConstants
from docpipe.core.data_access.data_access_utils import DataAccessConstants, DataAccessUtils
from docpipe.core.models.session_info import get_session_info
from docpipe.core.orchestration.application.services.resumption_service import ResumptionService
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from docpipe.utils.infrastructure.filesystem import get_data_path
from docpipe.utils.infrastructure.logging import get_logger

if TYPE_CHECKING:
    from docpipe.storage.interfaces.key_value_storage_port import KeyValueStoragePort
    from docpipe.storage.interfaces.table_storage_port import TableStoragePort

logger = get_logger(__name__)


class ResumptionFactory:
    """Factory for creating resumption record and table repositories.

    Maintains registries of KeyValueStoragePort and TableStoragePort classes for resumption.
    Repositories self-register using ``@register_resumption_record_repository`` and
    ``@register_resumption_table_repository`` decorators on storage classes.
    """

    _record_repositories: ClassVar[dict[str, type[KeyValueStoragePort]]] = {}
    _table_repositories: ClassVar[dict[str, type[TableStoragePort]]] = {}

    @classmethod
    def create_resumption_service(cls, *, config: dict[str, Any]) -> ResumptionService | None:
        """Create a ResumptionService for the given flow/operator config, or None when resumption is inactive.

        Failure records live in the configured record_repository. The node outputs are read from the table
        repository, which must match how the executors write them (parquet files saved through ``DataAccess``). Its
        root and the table names are built with ``DataAccessUtils``, the logic the writer uses: by default
        ``<DOCPIPE_DATA_PATH>/<job_id>/<job_run_id>/data/<node name>_<output index>[/<batch_num>]``, or, when
        ``data_local_config.output_folder`` is set, ``<output_folder>/<node name>_<output index>[/<batch_num>]``.
        """
        cls._ensure_registered()
        if not ResumptionFactory.is_resumption_enabled(config=config):
            return None
        session_info = get_session_info()
        job_id = (session_info.job_id if session_info else None) or str(config.get(DocpipeConstants.JOB_ID, ""))
        current_run_id = (session_info.job_run_id if session_info else None) or str(
            config.get(DocpipeConstants.JOB_RUN_ID, "")
        )
        custom_output_folder = DataAccessUtils.custom_intermediate_output_folder(
            config=config, job_id=job_id, job_run_id=current_run_id
        )

        record_storage = cls.create_record_repository()
        table_storage = cls.create_table_repository(
            base_dir=DataAccessUtils.intermediate_output_root(custom_output_folder=custom_output_folder)
        )

        return ResumptionService(
            record_storage=record_storage,
            table_storage=table_storage,
            custom_output_folder=custom_output_folder,
            table_name_resolver=DataAccessUtils.node_output_table_name,
            max_retry_attempts=int(
                config.get(DocpipeConstants.MAX_RETRY_ATTEMPTS, DocpipeConstants.DEFAULT_MAX_RETRY_ATTEMPTS)
            ),
        )

    @classmethod
    def create_record_repository(cls) -> KeyValueStoragePort:
        """Create a record repository instance from docling-pipelines-config.yaml."""
        cls._ensure_registered()
        resumption_config = DocpipeConfigLoader.get(key=DocpipeConfigKeys.RESUMPTION, default={}) or {}
        record_config = resumption_config.get(DocpipeConfigKeys.RECORD_REPOSITORY, {}) or {}
        repository_type = record_config.get(DocpipeConfigKeys.TYPE, "filesystem")
        config = record_config.get(DocpipeConfigKeys.CONFIG, {}) or {}

        if repository_type not in cls._record_repositories:
            available = ", ".join(cls._record_repositories.keys()) or "none"
            raise DocpipeException(
                f"Unknown resumption record repository type: '{repository_type}'. Available: {available}"
            )

        store_class = cls._record_repositories[repository_type]
        if repository_type == "duckdb":
            database_path = config.get(DocpipeConfigKeys.DATABASE_PATH) or str(
                Path(get_data_path()) / "duckdb" / "resumption.duckdb"
            )
            return store_class(database_path=database_path)

        base_dir = config.get(DocpipeConfigKeys.BASE_DIR) or get_data_path()
        return store_class(base_dir=base_dir)

    @classmethod
    def create_table_repository(cls, *, base_dir: str | None = None) -> TableStoragePort:
        """Create a table repository instance from docling-pipelines-config.yaml.

        The repository reads the node outputs, which the executors always write as parquet files on disk through
        ``DataAccess``. Its ``type`` must therefore match how node outputs are written; ``filesystem`` is the only type
        that can read them. The root is the output folder defined by ``DataAccessUtils`` (see
        ``DataAccessUtils.intermediate_output_root``), so ``base_dir`` must not be configured in the config file.

        Args:
            base_dir: Root folder of the node outputs; defaults to DOCPIPE_DATA_PATH.

        Raises:
            DocpipeException: If the repository type is unknown or ``base_dir`` is configured.
        """
        cls._ensure_registered()
        resumption_config = DocpipeConfigLoader.get(key=DocpipeConfigKeys.RESUMPTION, default={}) or {}
        table_config = resumption_config.get(DocpipeConfigKeys.TABLE_REPOSITORY, {}) or {}
        repository_type = table_config.get(DocpipeConfigKeys.TYPE, "filesystem")
        config = table_config.get(DocpipeConfigKeys.CONFIG, {}) or {}

        if repository_type not in cls._table_repositories:
            available = ", ".join(cls._table_repositories.keys()) or "none"
            raise DocpipeException(
                f"Unknown resumption table repository type: '{repository_type}'. Available: {available}"
            )

        if config.get(DocpipeConfigKeys.BASE_DIR):
            raise DocpipeException(
                "resumption.table_repository.config.base_dir is not supported: node outputs are saved to the output "
                "folder defined by DataAccessUtils (DOCPIPE_DATA_PATH or data_local_config.output_folder). "
                "Remove base_dir from docling-pipelines-config.yaml."
            )

        store_class = cls._table_repositories[repository_type]
        return store_class(base_dir=base_dir or DataAccessUtils.intermediate_output_root(custom_output_folder=None))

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
    def _ensure_registered(cls) -> None:
        """Ensure built-in storage classes are imported so their registration decorators run."""
        if (
            "filesystem" not in cls._record_repositories
            or "duckdb" not in cls._record_repositories
            or "filesystem" not in cls._table_repositories
        ):
            # Lazy import to avoid circular dependencies during module loading
            from docpipe.storage.duck_db.duckdb_key_value_storage import (  # noqa: F401
                DuckDBKeyValueStorage,
            )
            from docpipe.storage.file_system.key_value_file_system_storage import (  # noqa: F401
                KeyValueFileSystemStorage,
            )
            from docpipe.storage.file_system.table_file_system_storage import (  # noqa: F401
                TableFileSystemStorage,
            )

    @staticmethod
    def is_resumption_enabled(*, config: dict[str, Any]) -> bool:
        """Resumption is opt-in and reads the intermediate node output, so it is inactive unless enabled or in memory."""
        if not config.get(DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION, False):
            return False
        storage_type = config.get(DocpipeConstants.DATA_STORAGE_TYPE, "")
        return bool(storage_type) and storage_type != DataAccessConstants.MEMORY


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
