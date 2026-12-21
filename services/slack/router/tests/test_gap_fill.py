"""Tasks 3.5 and 3.6: gap fill after an outage, pacing, and Retry-After."""

import json
from typing import Any

import pytest

from slack_common.metrics import MetricsRegistry
from slack_common.testing import FakeClock, FakeProducer
from slack_router.channel_type import ChannelTypeResolver
from slack_router.gap_fill import GapFillError, GapFillJob, GapFillReport, GapFillSettings, Pacer
from slack_router.gap_fill_cli import build_gap_fill_settings, main, parse_arguments, slack_timestamp
from slack_router.service import BotIdentity
from slack_router.settings import RouterSettings
from slack_router.testing import (
    BOT_ID,
    BOT_USER,
    ENV,
    TEAM,
    FakeSlack,
    mention_text,
    question_serializer,
    rate_limit_error,
)

INPUT = "docpipe-input"


def history_message(index: int, **extra: Any) -> dict[str, Any]:
    message = {"type": "message", "user": "U1", "text": f"message {index}", "ts": f"17000000{index:02d}.000100"}
    message.update(extra)
    return message


class Rig:
    """A gap-fill job over fakes, with a fake index that keeps one row per reference."""

    def __init__(self, **overrides: Any) -> None:
        self.clock = FakeClock()
        self.slack = FakeSlack(clock=self.clock)
        self.producer = FakeProducer()
        self.metrics = MetricsRegistry()
        self.settings = GapFillSettings(
            channels=overrides.pop("channels", ("C1",)),
            oldest=overrides.pop("oldest", "1600000000.000000"),
            latest=overrides.pop("latest", "1800000000.000000"),
            input_topic=INPUT,
            **overrides,
        )

    def job(self) -> GapFillJob:
        return GapFillJob(
            settings=self.settings,
            slack=self.slack,
            producer=self.producer,
            serializer=question_serializer(),
            resolver=ChannelTypeResolver(slack=self.slack, metrics=self.metrics, cache_size=10),
            bot=BotIdentity(user_id=BOT_USER, bot_id=BOT_ID, team_id=TEAM),
            clock=self.clock,
            metrics=self.metrics,
        )

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(value) for value in self.producer.values_for(INPUT) if value is not None]

    def keys(self) -> list[Any]:
        return [record.key for record in self.producer.records]

    def index(self) -> dict[str, str]:
        """The downstream index: an upsert keyed by the file reference (what the ingest flow does)."""
        rows: dict[str, str] = {}
        for event in self.events():
            if event["operation"] in ("create", "update"):
                rows[event["file_reference"]] = event["event_id"]
        return rows


def test_a_simulated_outage_emits_an_event_for_every_message_in_the_window() -> None:
    rig = Rig()
    rig.slack.history["C1"] = [history_message(index) for index in (5, 4, 3, 2, 1)]
    report = rig.job().run()
    assert report.messages_seen == 5
    assert report.events_produced == 5
    references = {event["file_reference"] for event in rig.events()}
    assert references == {f"slack://C1/message/17000000{index:02d}.000100" for index in range(1, 6)}
    assert {event["routing_key"] for event in rig.events()} == {"slack.ingest"}
    assert {event["operation"] for event in rig.events()} == {"create"}
    assert set(rig.keys()) == {f"T123:C1:17000000{index:02d}.000100" for index in range(1, 6)}


def test_running_twice_gives_identical_events_and_does_not_duplicate_indexed_rows() -> None:
    rig = Rig()
    rig.slack.history["C1"] = [history_message(index) for index in (3, 2, 1)]
    rig.job().run()
    first_index = rig.index()
    first_ids = [event["event_id"] for event in rig.events()]
    rig.job().run()
    assert [event["event_id"] for event in rig.events()] == first_ids * 2  # same deterministic identity
    assert rig.index() == first_index  # the upsert on the reference leaves exactly one row per message
    assert len(rig.index()) == 3


def test_gap_fill_never_produces_a_question_and_skips_what_the_router_would_not_ingest() -> None:
    rig = Rig()
    rig.slack.history["C1"] = [
        history_message(1, text=mention_text("a question?")),
        history_message(2, user=BOT_USER),
        history_message(3, subtype="channel_join"),
        history_message(4, text="answer\n\n_Answered via Milvus Lite + IBM Bob_"),
        history_message(5, subtype="thread_broadcast"),
        history_message(6, subtype="file_share"),
    ]
    report = rig.job().run()
    assert report.events_produced == 2
    assert {record.topic for record in rig.producer.records} == {INPUT}
    assert report.skipped == {"not_ingested": 1, "own_message": 1, "subtype": 1, "bot_footer": 1}


def test_thread_replies_are_read_and_the_parent_is_not_emitted_twice() -> None:
    rig = Rig()
    parent = history_message(1, thread_ts="1700000001.000100", reply_count=2)
    reply_a = history_message(2, thread_ts="1700000001.000100")
    reply_b = history_message(3, thread_ts="1700000001.000100", subtype="thread_broadcast")
    rig.slack.history["C1"] = [reply_b, parent]  # the broadcast reply also shows in the channel history
    rig.slack.threads[("C1", "1700000001.000100")] = [parent, reply_a, reply_b]
    report = rig.job().run()
    references = [event["file_reference"] for event in rig.events()]
    assert sorted(references) == sorted(
        [
            "slack://C1/message/1700000001.000100",
            "slack://C1/message/1700000002.000100?thread_ts=1700000001.000100",
            "slack://C1/message/1700000003.000100?thread_ts=1700000001.000100",
        ]
    )
    assert len(references) == len(set(references))
    assert report.events_produced == 3
    assert rig.slack.replies_calls[0]["ts"] == "1700000001.000100"


def test_a_window_larger_than_one_page_is_paged_at_the_configured_pace() -> None:
    rig = Rig(page_size=10, requests_per_second=0.5)
    rig.slack.history["C1"] = [history_message(index) for index in range(35, 0, -1)]
    report = rig.job().run()
    assert report.events_produced == 35
    assert len(rig.slack.history_calls) == 4  # 10 + 10 + 10 + 5
    gaps = [
        later - earlier for earlier, later in zip(rig.slack.request_times, rig.slack.request_times[1:], strict=False)
    ]
    assert gaps
    assert all(gap >= 2.0 - 1e-9 for gap in gaps)  # 0.5 requests per second: at least two seconds apart


def test_the_event_rate_is_not_exceeded() -> None:
    rig = Rig(events_per_second=4.0)
    rig.slack.history["C1"] = [history_message(index) for index in range(8, 0, -1)]
    start = rig.clock.monotonic()
    rig.job().run()
    elapsed = rig.clock.monotonic() - start
    assert elapsed >= (8 - 1) / 4.0 - 1e-9  # eight events at four per second take at least 1.75 seconds


def test_a_429_is_waited_out_for_the_retry_after_time_and_then_retried() -> None:
    rig = Rig(requests_per_second=100.0)
    rig.slack.history["C1"] = [history_message(1)]
    rig.slack.errors.append(rate_limit_error(retry_after="7"))
    report = rig.job().run()
    assert report.rate_limited == 1
    assert report.events_produced == 1
    assert 7.0 in rig.clock.sleeps
    first, second = rig.slack.request_times
    assert second - first >= 7.0
    assert rig.metrics.value("slack_gap_fill_rate_limited_total") == 1


def test_a_missing_or_malformed_retry_after_uses_a_safe_default() -> None:
    rig = Rig(requests_per_second=100.0)
    rig.slack.history["C1"] = [history_message(1)]
    rig.slack.errors.extend([rate_limit_error(retry_after=None), rate_limit_error(retry_after="soon")])
    assert rig.job().run().rate_limited == 2
    assert rig.clock.sleeps.count(30.0) == 2


def test_gap_fill_stops_when_slack_keeps_rate_limiting() -> None:
    rig = Rig(requests_per_second=100.0, max_rate_limit_retries=2)
    rig.slack.history["C1"] = [history_message(1)]
    rig.slack.errors.extend(rate_limit_error(retry_after="1") for _ in range(5))
    with pytest.raises(GapFillError, match="kept rate limiting"):
        rig.job().run()
    assert len(rig.slack.history_calls) == 3


def test_another_slack_error_stops_the_job_without_retry() -> None:
    from slack_sdk.errors import SlackApiError

    rig = Rig()
    rig.slack.history["C1"] = [history_message(1)]
    rig.slack.errors.append(SlackApiError("channel_not_found", {"ok": False, "error": "channel_not_found"}))  # type: ignore[no-untyped-call]
    with pytest.raises(GapFillError, match="Slack returned an error"):
        rig.job().run()
    assert len(rig.slack.history_calls) == 1


def test_a_delivery_failure_stops_the_job() -> None:
    rig = Rig()
    rig.slack.history["C1"] = [history_message(1)]
    rig.producer.mode = "error"
    with pytest.raises(GapFillError, match="could not be delivered"):
        rig.job().run()
    assert rig.metrics.value("slack_gap_fill_delivery_failures_total") == 1


def test_direct_conversations_and_bad_channel_ids_are_skipped() -> None:
    rig = Rig(channels=("D1", "C1", "GMPIM", "garbage"))
    rig.slack.channels["GMPIM"] = {"is_mpim": True}
    rig.slack.history["C1"] = [history_message(1)]
    rig.slack.history["GMPIM"] = [history_message(2)]
    report = rig.job().run()
    assert report.events_produced == 1
    assert report.skipped == {"invalid_channel": 2, "direct_message": 1}
    assert rig.slack.history_calls == [{"channel": "C1", "cursor": None, "limit": 200}]


def test_a_failed_channel_lookup_stops_the_job() -> None:
    rig = Rig(channels=("G1",))
    rig.slack.info_error = RuntimeError("down")
    with pytest.raises(GapFillError, match="lookup failed"):
        rig.job().run()


def test_a_message_with_a_bad_timestamp_is_skipped() -> None:
    rig = Rig(oldest="1.0")
    rig.slack.history["C1"] = [history_message(1, ts="1e9")]
    assert rig.job().run().skipped == {"invalid_identifier": 1}


def test_events_that_fail_the_schema_are_skipped() -> None:
    from slack_common.registry import SerializationFailedError

    class Rejecting:
        def serialize(self, *, value: object, topic: str) -> bytes:
            raise SerializationFailedError(topic)

    rig = Rig()
    rig.slack.history["C1"] = [history_message(1)]
    job = rig.job()
    job._serializer = Rejecting()
    assert job.run().skipped == {"schema_mismatch": 1}


def test_pacer_and_report_basics() -> None:
    clock = FakeClock()
    pacer = Pacer(clock=clock, per_second=2.0)
    pacer.wait()
    pacer.wait()
    assert clock.sleeps == [0.5]
    report = GapFillReport()
    report.skip("x")
    report.skip("x")
    assert report.skipped == {"x": 2}


def test_window_bounds_accept_iso_times_and_slack_timestamps() -> None:
    clock = FakeClock()
    now = clock.now()
    assert slack_timestamp(value="1700000000.000100", now=now) == "1700000000.000100"
    assert slack_timestamp(value="2026-01-01T00:00:00Z", now=now) == "1767225600.000000"
    assert slack_timestamp(value="2026-01-01T00:00:00", now=now) == "1767225600.000000"
    assert slack_timestamp(value="", now=now) == "1767225600.000000"
    from slack_common.settings import SettingsError

    with pytest.raises(SettingsError, match="window bound"):
        slack_timestamp(value="yesterday", now=now)


class CliRig:
    def __init__(self) -> None:
        self.clock = FakeClock()
        self.slack = FakeSlack(clock=self.clock)
        self.producer = FakeProducer()
        self.slack.history["C1"] = [history_message(2), history_message(1)]

    def run(self, argv: list[str], **env: str) -> int:
        return main(
            argv,
            env={**ENV, **env},
            slack_factory=lambda settings: self.slack,
            producer_factory=lambda settings: self.producer,
            serializer_factory=lambda settings: question_serializer(),
            clock=self.clock,
        )


def test_cli_runs_a_window_and_flushes_the_producer(caplog: pytest.LogCaptureFixture) -> None:
    rig = CliRig()
    code = rig.run(["--channel", "C1", "--oldest", "2023-01-01T00:00:00Z", "--requests-per-second", "10"])
    assert code == 0
    assert len(rig.producer.records) == 2
    assert rig.producer.flushes


def test_cli_reads_channels_from_the_environment() -> None:
    rig = CliRig()
    assert rig.run(["--oldest", "1600000000.0"], SLACK_GAP_FILL_CHANNELS="C1, ,C2") == 0
    assert [call["channel"] for call in rig.slack.history_calls] == ["C1", "C2"]


def test_cli_needs_a_channel_and_valid_settings() -> None:
    rig = CliRig()
    assert rig.run(["--oldest", "1600000000.0"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "nope"]) == 78
    assert main(["--channel", "C1", "--oldest", "1"], env={}) == 78  # no Kafka or bot token configured


def test_cli_reports_a_failed_run_with_a_nonzero_exit() -> None:
    rig = CliRig()
    rig.producer.mode = "error"
    assert rig.run(["--channel", "C1", "--oldest", "1600000000.0"]) == 1


def test_cli_refuses_to_start_with_an_app_token_without_echoing_it(capsys: pytest.CaptureFixture[str]) -> None:
    from slack_common.testing import FAKE_APP_TOKEN

    with pytest.raises(SystemExit) as exit_info:
        main(["--channel", "C1", "--oldest", "1"], env={**ENV, "SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert exit_info.value.code == 78
    assert FAKE_APP_TOKEN not in capsys.readouterr().err


def test_settings_prefer_the_command_line_over_the_environment() -> None:
    arguments = parse_arguments(["--channel", "C9", "--oldest", "1", "--page-size", "50", "--events-per-second", "5"])
    router = RouterSettings.from_environment(env=ENV)
    settings = build_gap_fill_settings(
        arguments=arguments,
        router=router,
        env={**ENV, "SLACK_GAP_FILL_CHANNELS": "C1", "SLACK_GAP_FILL_PAGE_SIZE": "10"},
        now=FakeClock().now(),
    )
    assert settings.channels == ("C9",)
    assert settings.page_size == 50
    assert settings.events_per_second == 5.0
    assert settings.requests_per_second == 0.5


def test_cli_rejects_non_positive_rates_and_page_sizes() -> None:
    rig = CliRig()
    assert rig.run(["--channel", "C1", "--oldest", "1", "--page-size", "-5"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "1", "--page-size", "0"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "1", "--page-size", "1000"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "1", "--requests-per-second", "0"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "1", "--events-per-second", "0"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "1", "--requests-per-second", "nan"]) == 78
    assert rig.run(["--channel", "C1", "--oldest", "1", "--events-per-second", "inf"]) == 78
