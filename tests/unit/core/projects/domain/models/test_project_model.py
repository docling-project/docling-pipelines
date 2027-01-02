# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for Project.to_dict / Project.from_dict."""

from datetime import UTC, datetime

from docpipe.core.projects.domain.models.project import Project

CREATED = datetime(2024, 6, 1, 10, 0, 0, tzinfo=UTC)
MODIFIED = datetime(2024, 6, 2, 11, 30, 0, tzinfo=UTC)


class TestProjectFromDict:
    """Timestamp handling when a project is rebuilt from stored data."""

    def test_round_trip_through_to_dict_restores_timestamps(self):
        """ISO strings written by to_dict() are parsed back to the same timezone-aware datetimes."""
        project = Project(project_id="p1", name="Alpha", created_on=CREATED, modified_on=MODIFIED, tags=["a"])

        restored = Project.from_dict(data=project.to_dict())

        assert restored == project

    def test_z_suffix_is_read_as_utc(self):
        """A trailing Z (as other writers emit it) is read as UTC."""
        restored = Project.from_dict(
            data={"name": "Alpha", "created_on": "2024-06-01T10:00:00Z", "modified_on": "2024-06-02T11:30:00Z"}
        )

        assert (restored.created_on, restored.modified_on) == (CREATED, MODIFIED)

    def test_datetime_values_are_kept_as_given(self):
        """Timestamps that are already datetime objects are used unchanged."""
        restored = Project.from_dict(data={"name": "Alpha", "created_on": CREATED, "modified_on": MODIFIED})

        assert restored.created_on is CREATED
        assert restored.modified_on is MODIFIED

    def test_missing_timestamps_default_to_now(self):
        """Without stored timestamps the project gets fresh UTC creation and modification times."""
        before = datetime.now(UTC)

        restored = Project.from_dict(data={"project_id": "p1", "name": "Alpha"})

        assert restored.project_id == "p1"
        assert before <= restored.created_on <= datetime.now(UTC)
        assert before <= restored.modified_on <= datetime.now(UTC)
