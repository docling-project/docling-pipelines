# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""ProjectRepositoryFactory — creates a ProjectRepository from config/env.

Resolution order for base_dir (highest priority wins):
1. ``PROJECT_REPOSITORY_BASE_DIR`` environment variable
2. ``projects_management.project_repository.config.base_dir`` in docling-pipelines-config.yaml
3. Built-in default inside LocalProjectRepository (~/Documents/pipeline/projects)

The config file path itself is resolved via ``DOCPIPE_CONFIG_PATH`` env var, falling back
to ``_find_project_root() / "docling-pipelines-config.yaml"``.
"""

import os

from docpipe.core.projects.adapters.repositories.local.local_project_repository import (
    LocalProjectRepository,
)
from docpipe.core.projects.domain.ports.project_repository import ProjectRepository
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# Environment variable that overrides the project repository base_dir.
ENV_PROJECT_REPOSITORY_BASE_DIR = "PROJECT_REPOSITORY_BASE_DIR"

# Sub-directory under the configured base_dir where project definitions are stored.
PROJECTS_DIR_NAME = "projects"


class ProjectRepositoryFactory:
    """Factory for creating ProjectRepository instances.

    Reads storage configuration from the shared docling-pipelines-config.yaml
    under the ``projects_management`` section, with environment variable override
    support — consistent with how RepositoryFactory works for asset repositories.

    YAML configuration (docling-pipelines-config.yaml):

        projects_management:
          project_repository:
            type: local
            config:
              base_dir: /path/to/data

    Projects are stored in ``<base_dir>/projects``. The ``projects`` sub-directory is appended
    unless ``base_dir`` already ends with ``projects`` (or ``_projects``).

    Environment variable override:
        PROJECT_REPOSITORY_BASE_DIR=/path/to/data
    """

    @staticmethod
    def _resolve_base_dir() -> str | None:
        """Resolve base_dir from env var then YAML config.

        Returns:
            Path string if configured, None to use the adapter default.
        """
        # 1. Environment variable wins
        env_val = os.getenv(ENV_PROJECT_REPOSITORY_BASE_DIR)
        if env_val:
            logger.debug("ProjectRepositoryFactory: using base_dir from env var: %s", env_val)
            return env_val

        # 2. YAML config
        cfg = DocpipeConfigLoader.get(key="projects_management", default={})
        base_dir = cfg.get("project_repository", {}).get("config", {}).get("base_dir")
        if base_dir:
            logger.debug("ProjectRepositoryFactory: using base_dir from config: %s", base_dir)
            return base_dir

        # 3. Fall through — adapter uses its own default
        return None

    @classmethod
    def create_repository(cls) -> ProjectRepository:
        """Create and return a configured ProjectRepository.

        Returns:
            LocalProjectRepository pointed at the resolved base_dir.
        """
        from pathlib import Path

        base_dir = cls._resolve_base_dir()
        if base_dir:
            base_dir_path = Path(base_dir)
            resolved_base_dir = base_dir_path if base_dir_path.is_absolute() else base_dir_path.resolve()
            name = resolved_base_dir.name
            if name != PROJECTS_DIR_NAME and not name.endswith(f"_{PROJECTS_DIR_NAME}"):
                resolved_base_dir = resolved_base_dir / PROJECTS_DIR_NAME
            resolved_base_dir.mkdir(parents=True, exist_ok=True)
            return LocalProjectRepository(base_dir=str(resolved_base_dir))
        return LocalProjectRepository()
