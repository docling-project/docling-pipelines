# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the legacy payload normalisation of JobsAPIExecuteModel."""

from typing import Any

from docpipe.api.dto.job_run_dto import JobModel, JobRunConfigurationModel, JobsAPIExecuteModel

_FLOW_ID = "550e8400-e29b-41d4-a716-446655440000"


def _normalise(payload: dict[str, Any]) -> tuple[JobModel, JobRunConfigurationModel]:
    """Validate a legacy payload and return the resulting job and job_run configuration."""
    entity = JobsAPIExecuteModel.model_validate(payload).entity
    assert entity.job is not None
    assert entity.job_run is not None
    assert entity.job_run.configuration is not None
    return entity.job, entity.job_run.configuration


class TestLegacyPayloadNormalisation:
    """Top-level legacy fields are mapped into the ``entity`` envelope."""

    def test_configuration_is_used_when_flow_config_is_absent(self):
        """Without flow_config, the legacy configuration becomes the job configuration."""
        job, _ = _normalise({"flow_id": _FLOW_ID, "configuration": {"batch_size": "5"}})

        assert job.configuration == {"batch_size": "5"}
        assert job.asset_ref == _FLOW_ID
        assert job.name == _FLOW_ID

    def test_metadata_is_placed_in_the_job_run_configuration(self):
        """Legacy metadata ends up under entity.job_run.configuration.metadata."""
        job, run_configuration = _normalise(
            {"job_id": _FLOW_ID, "flow_name": "Invoices", "flow_config": {}, "metadata": {"source": "cli"}}
        )

        assert run_configuration.metadata == {"source": "cli"}
        assert job.name == "Invoices"

    def test_missing_metadata_leaves_job_run_configuration_empty(self):
        """Without metadata the job_run configuration carries no metadata and no user id."""
        job, run_configuration = _normalise({"job_id": _FLOW_ID, "flow_config": {"a": "1"}})

        assert run_configuration.metadata == {}
        assert run_configuration.user_id is None
        assert job.configuration == {"a": "1"}
