"""Task 6.1 support: the answerer's migration runner (no database needed for these checks)."""

from pathlib import Path

import pytest

from slack_answerer import migrate


def test_build_config_points_at_the_packaged_migrations_and_escapes_percent_signs() -> None:
    config = migrate.build_config(
        database_url="postgresql+psycopg2://slack:p%40ss@db:5432/slack"  # pragma: allowlist secret
    )

    assert Path(config.get_main_option("script_location") or "") == migrate.MIGRATIONS_DIR
    assert (migrate.MIGRATIONS_DIR / "versions").is_dir()
    assert (
        config.get_main_option("sqlalchemy.url")
        == "postgresql+psycopg2://slack:p%40ss@db:5432/slack"  # pragma: allowlist secret
    )


def test_main_without_a_database_url_is_a_configuration_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert migrate.main(env={}) == migrate.EXIT_CONFIG
    assert "DATABASE_URL" in capsys.readouterr().err


def test_main_runs_the_upgrade_against_the_configured_database(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(migrate, "upgrade", lambda *, database_url: seen.append(database_url))

    assert migrate.main(env={"DATABASE_URL": "postgresql://u:p@h/db"}) == migrate.EXIT_OK
    assert migrate.main(env={"POSTGRES_URL": "postgresql://u:p@h/other"}) == migrate.EXIT_OK

    assert seen == ["postgresql://u:p@h/db", "postgresql://u:p@h/other"]


def test_the_database_url_is_never_logged(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(migrate, "upgrade", lambda *, database_url: None)

    migrate.main(env={"DATABASE_URL": "postgresql://user:hunter2@host/db"})  # pragma: allowlist secret

    captured = capsys.readouterr()
    assert "hunter2" not in captured.out + captured.err


def test_migrate_refuses_app_token_without_echoing_it(capsys: pytest.CaptureFixture[str]) -> None:
    from slack_common.startup import EXIT_APP_TOKEN_CONFIGURED
    from slack_common.testing import FAKE_APP_TOKEN

    with pytest.raises(SystemExit) as exit_info:
        migrate.main(env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN, "DATABASE_URL": "postgresql://u:p@h/db"})
    assert exit_info.value.code == EXIT_APP_TOKEN_CONFIGURED
    assert FAKE_APP_TOKEN not in capsys.readouterr().err
