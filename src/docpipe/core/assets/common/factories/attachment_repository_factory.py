"""Factory for creating AttachmentRepository adapters with decorator-based registration.

Adapters self-wire their own dependencies via a ``create(*, config)`` classmethod.
"""

from typing import Any, ClassVar

from docpipe.core.assets.common.domain.ports.attachment_repository import AttachmentRepository
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)


class AttachmentRepositoryFactory:
    """Factory for creating AttachmentRepository adapters.

    Maintains a registry of available adapters and delegates instantiation to
    each adapter's own ``create(*, config)`` classmethod.

    Usage:
        # Register an adapter
        @AttachmentRepositoryFactory.register(name="duckdb", display_name="DuckDB")
        class DuckDBAttachmentRepository(AttachmentRepository):
            ...

        # Create an adapter instance
        adapter = AttachmentRepositoryFactory.create(
            adapter_name="duckdb", config={"database_path": "/path/to/db"}
        )
    """

    _adapters: ClassVar[dict[str, type[AttachmentRepository]]] = {}
    _adapter_metadata: ClassVar[dict[str, dict[str, str]]] = {}

    @classmethod
    def register(cls, *, name: str, display_name: str):
        """Decorator to register an AttachmentRepository adapter class.

        Args:
            name: Unique identifier for the adapter (e.g., "duckdb").
            display_name: Human-readable name (e.g., "DuckDB").

        Returns:
            The decorator function that registers the adapter class.
        """

        def decorator(adapter_class: type[AttachmentRepository]) -> type[AttachmentRepository]:
            if name in cls._adapters:
                logger.warning("Attachment repository adapter '%s' is already registered. Overwriting.", name)

            cls._adapters[name] = adapter_class
            cls._adapter_metadata[name] = {
                "name": name,
                "display_name": display_name,
                "class": adapter_class.__name__,
            }
            logger.debug("Registered attachment repository adapter: %s", name)
            return adapter_class

        return decorator

    @classmethod
    def create(cls, *, adapter_name: str, config: dict[str, Any]) -> AttachmentRepository:
        """Create an AttachmentRepository adapter instance.

        Validates the config then delegates to the adapter's own
        ``create(*, config)`` classmethod, which is responsible for wiring
        its own dependencies.

        Args:
            adapter_name: Name of the adapter to create (e.g., "duckdb").
            config: Configuration dictionary passed as-is to the adapter.

        Returns:
            Initialized adapter instance.

        Raises:
            DocpipeException: If adapter_name is not registered, configuration
                is invalid, or instantiation fails.
        """
        if adapter_name not in cls._adapters:
            available = ", ".join(cls._adapters.keys()) if cls._adapters else "none"
            raise DocpipeException(
                message=f"Unknown attachment repository adapter: '{adapter_name}'. Available adapters: {available}",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        adapter_class = cls._adapters[adapter_name]
        logger.debug("Creating attachment repository adapter: %s", adapter_name)

        validation_errors = adapter_class.validate_config(config=config)
        if validation_errors:
            error_msg = "; ".join(validation_errors)
            raise DocpipeException(
                message=f"Invalid configuration for adapter '{adapter_name}': {error_msg}",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        try:
            return adapter_class.create(config=config)
        except DocpipeException:
            raise
        except Exception as e:
            raise DocpipeException(
                message=f"Failed to create attachment repository adapter '{adapter_name}': {e!s}",
                status_code=500,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from e

    @classmethod
    def create_from_config(
        cls,
        *,
        asset_type_name: str = "documentset",
        adapter_name: str | None = None,
        config_override: dict[str, Any] | None = None,
    ) -> AttachmentRepository:
        """Create an attachment repository by reading the repository type from config.

        Reads ``assets_management.<asset_type_name>_repository`` via
        ``AssetRepositoryFactory.get_repository_config``, so callers no longer
        resolve the adapter name themselves. A ``postgres`` repository type
        co-locates attachments in PostgreSQL with the full connection config;
        any other type falls back to ``storage_adapter`` (default ``duckdb``)
        with only ``database_path``.

        Args:
            asset_type_name: Config key prefix, e.g. ``DocumentSet.get_config_key()``.
            adapter_name: Runtime override. Wins over the config file; the
                config shape still follows the resolved adapter.
            config_override: Values merged on top of the resolved config,
                e.g. a ``database_path`` from operator config.

        Returns:
            Initialized adapter instance.
        """
        from docpipe.core.assets.common.factories.asset_repository_factory import (
            AssetRepositoryFactory,
            RepositoryType,
        )
        from docpipe.core.constants.constants import DocpipeConstants

        repo_type, repo_config = AssetRepositoryFactory.get_repository_config(asset_type_name=asset_type_name)
        database_path = repo_config.get("database_path", DocpipeConstants.DOCUMENT_SET_DEFAULT_DB_PATH)
        resolved_adapter = adapter_name or (
            RepositoryType.POSTGRES.value
            if repo_type.lower() == RepositoryType.POSTGRES.value
            else repo_config.get("storage_adapter", RepositoryType.DUCKDB.value)
        )
        if resolved_adapter.lower() == RepositoryType.POSTGRES.value:
            config: dict[str, Any] = {**repo_config, "database_path": database_path}
            resolved_adapter = RepositoryType.POSTGRES.value
        else:
            config = {"database_path": database_path}
        if config_override:
            config = {**config, **config_override}
        return cls.create(adapter_name=resolved_adapter, config=config)

    @classmethod
    def list_adapters(cls) -> list[dict[str, str]]:
        """List all registered adapter names with their metadata.

        Returns:
            List of dictionaries with keys: name, display_name, class.
        """
        return list(cls._adapter_metadata.values())

    @classmethod
    def get_adapter_info(cls, *, adapter_name: str) -> dict[str, str]:
        """Get information about a registered adapter.

        Args:
            adapter_name: Name of the adapter.

        Returns:
            Dictionary with keys: name, display_name, class.

        Raises:
            DocpipeException: If adapter_name is not registered.
        """
        if adapter_name not in cls._adapters:
            available = ", ".join(cls._adapters.keys()) if cls._adapters else "none"
            raise DocpipeException(
                message=f"Unknown attachment repository adapter: '{adapter_name}'. Available adapters: {available}",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )
        return cls._adapter_metadata[adapter_name].copy()
