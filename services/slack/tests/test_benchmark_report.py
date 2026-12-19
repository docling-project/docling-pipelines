"""Tasks 6.8 and 6.9: the local benchmark report states what it is and computes its figures correctly."""

import pytest

from slack_e2e.benchmark import BANNER, BenchmarkReport, calls_between, main, project_calls_per_minute, render


def test_calls_between_returns_only_the_calls_made_in_the_window() -> None:
    before = {"conversations.info": 1, "users.list": 1}
    after = {"conversations.info": 1, "users.list": 3, "conversations.history": 4}
    assert calls_between(before=before, after=after) == {"conversations.history": 4, "users.list": 2}


def test_report_derives_per_message_figures() -> None:
    report = BenchmarkReport(
        messages=4,
        wall_seconds=20.0,
        slack_calls={"conversations.history": 4, "files.info": 4},
        rows=8,
        collections=["c"],
    )
    assert report.total_calls == 8
    assert report.calls_per_message == 2.0
    assert report.seconds_per_message == 5.0
    assert report.rows_per_message == 2.0


def test_an_empty_report_has_zero_figures_and_no_projection() -> None:
    report = BenchmarkReport(messages=0, wall_seconds=0.0)
    assert (report.calls_per_message, report.seconds_per_message, report.rows_per_message) == (0.0, 0.0, 0.0)
    assert project_calls_per_minute(report=report, messages_per_minute=60) == {}


def test_projection_scales_the_measured_mix() -> None:
    report = BenchmarkReport(messages=10, wall_seconds=1.0, slack_calls={"conversations.history": 10, "files.info": 5})
    assert project_calls_per_minute(report=report, messages_per_minute=30) == {
        "conversations.history": 30.0,
        "files.info": 15.0,
    }


def test_render_always_opens_with_the_not_a_benchmark_banner() -> None:
    report = BenchmarkReport(
        messages=2, wall_seconds=4.0, slack_calls={"files.info": 2}, rows=2, collections=["slack_messages"]
    )
    text = render(report=report, messages_per_minute=60)
    assert text.splitlines()[0] == BANNER
    assert "not the 6.8/6.9 benchmark" in BANNER
    assert "files.info: 2" in text
    assert "collections: 1 (slack_messages)" in text
    assert "projected slack calls per minute at 60 messages per minute" in text
    assert "files.info: 60.0" in text
    assert "collections: 0 (none)" in render(report=BenchmarkReport(messages=1, wall_seconds=1.0))


def test_main_rejects_a_non_positive_message_count() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--messages", "0"])
    assert exit_info.value.code == 2
