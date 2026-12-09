# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ProjectRepositoryFactory.

Covers the resolution paths for base_dir:
  1. projects_management.project_repository.config.base_dir in YAML config
  2. Built-in adapter default (YAML not configured)
No environment variable overrides the YAML value.
"""

from pathlib import Path

import pytest
import yaml

from docpipe.core.projects.adapters.repositories.local.local_project_repository import (
    LocalProjectRepository,
)
from docpipe.core.projects.factories.project_repository_factory import (
    ProjectRepositoryFactory,
)
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@pytest.fixture(autouse=True)
def reset_config_loader():
    """Clear the DocpipeConfigLoader cache before and after each test."""
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


# ── helpers ──────────────────────────────────────────────────────────────


def _write_yaml(path, content: dict) -> None:
    """Write a dict as YAML to *path*."""
    with Path(path).open("w") as fh:
        yaml.safe_dump(content, fh)


# ── YAML config path ──────────────────────────────────────────────────────


class TestYAMLConfigResolution:
    """YAML config is the only source of base_dir."""

    def test_yaml_config_sets_base_dir(self, tmp_path, monkeypatch):
        """Factory reads base_dir from the YAML config file."""
        yaml_dir = tmp_path / "yaml-projects"
        yaml_dir.mkdir()

        config_path = tmp_path / "config.yaml"
        _write_yaml(
            config_path,
            {"projects_management": {"project_repository": {"config": {"base_dir": str(yaml_dir)}}}},
        )

        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        repo = ProjectRepositoryFactory.create_repository()

        assert isinstance(repo, LocalProjectRepository)
        assert repo._base_dir == yaml_dir / "projects"

    def test_yaml_missing_projects_section_falls_through(self, tmp_path, monkeypatch):
        """YAML without projects_management section → adapter default."""
        config_path = tmp_path / "config.yaml"
        _write_yaml(config_path, {"some_other_section": {}})

        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        repo = ProjectRepositoryFactory.create_repository()

        # Should still be a LocalProjectRepository — just using its own default
        assert isinstance(repo, LocalProjectRepository)

    def test_yaml_config_missing_base_dir_key_falls_through(self, tmp_path, monkeypatch):
        """YAML has the section but no base_dir key → adapter default."""
        config_path = tmp_path / "config.yaml"
        _write_yaml(
            config_path,
            {"projects_management": {"project_repository": {"config": {}}}},
        )

        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        repo = ProjectRepositoryFactory.create_repository()

        assert isinstance(repo, LocalProjectRepository)

    def test_invalid_yaml_falls_through_to_default(self, tmp_path, monkeypatch):
        """Malformed YAML does not raise — factory falls through to the adapter default."""
        config_path = tmp_path / "bad.yaml"
        config_path.write_text("key: [\n  bad yaml")  # intentionally broken

        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        # Should not raise; malformed YAML is caught and logged internally
        repo = ProjectRepositoryFactory.create_repository()

        assert isinstance(repo, LocalProjectRepository)

    def test_config_file_not_found_falls_through(self, tmp_path, monkeypatch):
        """Non-existent config file path → adapter default (no exception)."""
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "nonexistent.yaml"))

        repo = ProjectRepositoryFactory.create_repository()

        assert isinstance(repo, LocalProjectRepository)

    def test_yaml_base_dir_gets_projects_subdirectory(self, tmp_path, monkeypatch):
        """A data-level base_dir gets the ``projects`` sub-directory appended."""
        data_dir = tmp_path / "data"

        config_path = tmp_path / "config.yaml"
        _write_yaml(
            config_path,
            {"projects_management": {"project_repository": {"config": {"base_dir": str(data_dir)}}}},
        )

        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        repo = ProjectRepositoryFactory.create_repository()

        assert repo._base_dir == data_dir / "projects"
        assert (data_dir / "projects").is_dir()

    def test_project_repository_base_dir_env_var_is_ignored(self, tmp_path, monkeypatch):
        """PROJECT_REPOSITORY_BASE_DIR is no longer read; the YAML value is used."""
        yaml_dir = tmp_path / "from-yaml"

        config_path = tmp_path / "config.yaml"
        _write_yaml(
            config_path,
            {"projects_management": {"project_repository": {"config": {"base_dir": str(yaml_dir)}}}},
        )

        monkeypatch.setenv("PROJECT_REPOSITORY_BASE_DIR", str(tmp_path / "from-env"))
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        repo = ProjectRepositoryFactory.create_repository()

        assert repo._base_dir == yaml_dir / "projects"

    def test_base_dir_already_ending_in_projects_is_not_doubled(self, tmp_path, monkeypatch):
        """A base_dir that already ends in ``projects`` is used as is."""
        projects_dir = tmp_path / "data" / "projects"

        config_path = tmp_path / "config.yaml"
        _write_yaml(
            config_path,
            {"projects_management": {"project_repository": {"config": {"base_dir": str(projects_dir)}}}},
        )

        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        repo = ProjectRepositoryFactory.create_repository()

        assert repo._base_dir == projects_dir


# ── Default fallback ─────────────────────────────────────────────────────


class TestDefaultFallback:
    """When YAML is not configured, adapter default is used."""

    def test_no_config_returns_local_repository(self, tmp_path, monkeypatch):
        """Factory returns a LocalProjectRepository when nothing is configured."""
        # Point DOCPIPE_CONFIG_PATH at a path that does not exist
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "absent.yaml"))

        repo = ProjectRepositoryFactory.create_repository()

        assert isinstance(repo, LocalProjectRepository)

    def test_resolve_base_dir_returns_none_when_unconfigured(self, tmp_path, monkeypatch):
        """_resolve_base_dir() returns None when YAML is not set."""
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "absent.yaml"))

        result = ProjectRepositoryFactory._resolve_base_dir()

        assert result is None
