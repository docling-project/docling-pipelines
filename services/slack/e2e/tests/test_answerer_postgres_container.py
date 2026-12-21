"""Task 4.6 evidence against a real Postgres: the migration creates the table, is repeatable, and the lease adapter works.

Needs a container engine; skipped otherwise.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from slack_answerer import migrate
from slack_answerer.adapters.postgres_lease import PostgresQuestionLeaseAdapter
from slack_answerer.domain.models import LeaseState
from slack_e2e.containers import PostgresInstance, container_engine, postgres_instance

pytestmark = [
    pytest.mark.container,
    pytest.mark.skipif(container_engine() is None, reason="no usable container engine (docker or podman)"),
]


@pytest.fixture(scope="module")
def database() -> Iterator[PostgresInstance]:
    with postgres_instance(prefix="slack-lease") as instance:
        yield instance


@pytest.fixture
def engine(database: PostgresInstance) -> Iterator[Engine]:
    migrate.upgrade(database_url=database.url)
    created = create_engine(database.url)
    with created.begin() as connection:
        connection.execute(text("TRUNCATE slack_answer_lease"))
    try:
        yield created
    finally:
        created.dispose()


def _column_shapes(engine: Engine) -> list[tuple[str, str, bool]]:
    return [
        (column["name"], str(column["type"]), column["nullable"])
        for column in inspect(engine).get_columns("slack_answer_lease")
    ]


def test_migration_creates_the_lease_table_with_the_specified_key_and_columns(engine: Engine) -> None:
    inspector = inspect(engine)

    assert "slack_answer_lease" in inspector.get_table_names()
    columns = {column["name"] for column in inspector.get_columns("slack_answer_lease")}
    assert columns == {
        "team_id",
        "channel_id",
        "message_ts",
        "state",
        "holder",
        "expires_at",
        "completed_at",
        "created_at",
    }
    assert inspector.get_pk_constraint("slack_answer_lease")["constrained_columns"] == [
        "team_id",
        "channel_id",
        "message_ts",
    ]
    assert "slack_answerer_alembic_version" in inspector.get_table_names()


def test_running_the_migration_again_changes_nothing(database: PostgresInstance, engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO slack_answer_lease (team_id, channel_id, message_ts, state, holder, expires_at) "
                "VALUES ('T1', 'C1', '1.0', 'in_progress', 'h', NOW())"
            )
        )
    before = _column_shapes(engine)

    migrate.upgrade(database_url=database.url)

    assert _column_shapes(engine) == before
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM slack_answer_lease")).scalar_one() == 1
        versions = connection.execute(text("SELECT version_num FROM slack_answerer_alembic_version")).all()
    assert versions == [("001_create_slack_answer_lease",)]


def test_the_state_check_constraint_rejects_unknown_states(engine: Engine) -> None:
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO slack_answer_lease (team_id, channel_id, message_ts, state, holder, expires_at) "
                "VALUES ('T1', 'C1', '1.0', 'bogus', 'h', NOW())"
            )
        )


def test_lease_lifecycle_on_postgres_two_replicas_and_reclaim(engine: Engine) -> None:
    leases = PostgresQuestionLeaseAdapter(engine=engine)
    key = {"team_id": "T1", "channel_id": "C1", "message_ts": "100.0"}

    assert leases.acquire(**key, holder="replica-1", ttl_seconds=30.0) is True
    assert leases.acquire(**key, holder="replica-2", ttl_seconds=30.0) is False
    assert leases.heartbeat(**key, holder="replica-1", ttl_seconds=30.0) is True
    assert leases.heartbeat(**key, holder="replica-2", ttl_seconds=30.0) is False

    # An expired in_progress lease is reclaimable by the other replica; the old holder then loses it.
    with engine.begin() as connection:
        connection.execute(text("UPDATE slack_answer_lease SET expires_at = NOW() - INTERVAL '1 second'"))
    assert leases.acquire(**key, holder="replica-2", ttl_seconds=30.0) is True
    assert leases.complete(**key, holder="replica-1") is False
    assert leases.complete(**key, holder="replica-2") is True

    record = leases.get(**key)
    assert record is not None
    assert record.state is LeaseState.COMPLETED
    assert record.holder == "replica-2"
    # A completed lease is permanent: nobody can take it again, even after the expiry time.
    assert leases.acquire(**key, holder="replica-3", ttl_seconds=30.0) is False


def test_release_and_prune_on_postgres(engine: Engine) -> None:
    leases = PostgresQuestionLeaseAdapter(engine=engine)
    for index in range(3):
        key = {"team_id": "T1", "channel_id": "C1", "message_ts": f"{index}.0"}
        assert leases.acquire(**key, holder="h", ttl_seconds=30.0)
        assert leases.complete(**key, holder="h")
    with engine.begin() as connection:
        connection.execute(text("UPDATE slack_answer_lease SET completed_at = NOW() - INTERVAL '30 days'"))

    assert leases.release(team_id="T1", channel_id="C1", message_ts="0.0") is True
    assert leases.release(team_id="T1", channel_id="C1", message_ts="0.0") is False
    assert leases.prune_completed(cutoff=datetime.now(tz=UTC) - timedelta(days=7), batch_size=1) == 1
    assert leases.prune_completed(cutoff=datetime.now(tz=UTC) - timedelta(days=7), batch_size=10) == 1
    assert leases.get(team_id="T1", channel_id="C1", message_ts="1.0") is None
