"""Task 3.1: classification parity with ``_classify_socket_message`` plus the changes the change set requires."""

from typing import Any

import pytest

from slack_kafka_contracts import CANONICAL_BOT_REPLY_FOOTER
from slack_router.classify import (
    LEGACY_BOT_REPLY_FOOTERS,
    classify_event,
    contains_bot_reply_footer,
    extract_trigger,
    strip_slack_formatting,
)
from slack_router.testing import (
    BOT_ID,
    BOT_USER,
    app_mention_event,
    delete_event,
    edit_event,
    mention_text,
    message_event,
)


def classify(event: dict[str, Any]) -> Any:
    return classify_event(event=event, bot_user_id=BOT_USER, bot_id=BOT_ID)


def test_plain_message_is_created() -> None:
    decision = classify(message_event())
    assert decision.operations == ("create",)
    assert decision.question_text == ""
    assert (decision.channel_id, decision.message_ts) == ("C1", "1700000000.000100")


def test_thread_reply_keeps_its_parent() -> None:
    decision = classify(message_event(ts="1700000005.000100", thread_ts="1700000000.000100"))
    assert decision.operations == ("create",)
    assert decision.thread_ts == "1700000000.000100"


@pytest.mark.parametrize("subtype", ["file_share", "thread_broadcast"])
def test_ingested_subtypes_are_created(subtype: str) -> None:
    assert classify(message_event(subtype=subtype)).operations == ("create",)


@pytest.mark.parametrize("subtype", ["channel_join", "bot_message", "channel_topic", "pinned_item"])
def test_system_subtypes_are_dropped(subtype: str) -> None:
    decision = classify(message_event(subtype=subtype))
    assert not decision.has_output
    assert decision.reason == "subtype"


def test_unrelated_event_types_are_dropped() -> None:
    decision = classify({"type": "reaction_added", "channel": "C1"})
    assert not decision.has_output
    assert decision.reason == "not_a_message"


def test_message_without_timestamp_or_channel_is_dropped() -> None:
    assert classify(message_event(ts="")).reason == "missing_fields"
    assert classify(message_event(channel="")).reason == "missing_fields"


def test_own_messages_are_dropped_by_user_and_by_bot_id() -> None:
    assert classify(message_event(user=BOT_USER)).reason == "own_message"
    assert classify(message_event(bot_id=BOT_ID, user="UOTHER")).reason == "own_message"


@pytest.mark.parametrize("footer", [CANONICAL_BOT_REPLY_FOOTER, *LEGACY_BOT_REPLY_FOOTERS])
def test_bot_reply_footers_are_never_ingested(footer: str) -> None:
    assert classify(message_event(text=f"The answer.\n\n{footer}")).reason == "bot_footer"
    assert contains_bot_reply_footer(text=footer)


def test_footer_check_covers_edits_and_deletes() -> None:
    assert classify(edit_event(text=f"x {CANONICAL_BOT_REPLY_FOOTER}", previous_text="y")).reason == "bot_footer"
    assert classify(delete_event(text=f"x {CANONICAL_BOT_REPLY_FOOTER}")).reason == "bot_footer"


def test_mention_becomes_a_question_with_its_own_thread() -> None:
    decision = classify(message_event(text=mention_text("what is the policy?")))
    assert decision.question_text == "what is the policy?"
    assert decision.operations == ()  # a question is not indexed
    assert decision.thread_ts == decision.message_ts == "1700000000.000100"
    assert decision.user_id == "U1"


def test_mention_in_a_thread_keeps_the_parent_thread() -> None:
    decision = classify(message_event(ts="1700000005.000100", thread_ts="1700000000.000100", text=mention_text("why?")))
    assert decision.thread_ts == "1700000000.000100"
    assert decision.message_ts == "1700000005.000100"


def test_mention_broadcast_from_a_thread_is_a_question() -> None:
    decision = classify(
        message_event(
            ts="1700000005.000100",
            thread_ts="1700000000.000100",
            subtype="thread_broadcast",
            text=mention_text("answer please"),
        )
    )
    assert decision.question_text == "answer please"


def test_app_mention_is_a_question() -> None:
    assert classify(app_mention_event()).question_text == "what is the policy?"


def test_mention_with_display_name_and_ask_prefix() -> None:
    decision = classify(message_event(text=f"<@{BOT_USER}|docbot> !ask  `how do I reset?`"))
    assert decision.question_text == "how do I reset?"


def test_bare_mention_is_not_a_question() -> None:
    assert classify(message_event(text=f"<@{BOT_USER}>")).reason == "empty_question"


def test_sync_command_is_neither_a_question_nor_ingested() -> None:
    assert classify(message_event(text=f"<@{BOT_USER}> !sync")).reason == "sync_command"
    assert classify(message_event(text=f"<@{BOT_USER}> !SYNC now")).reason == "sync_command"
    assert classify(app_mention_event(text=f"<@{BOT_USER}> !sync")).reason == "sync_command"


def test_question_without_a_user_is_dropped() -> None:
    event = message_event(text=mention_text())
    del event["user"]
    assert classify(event).reason == "question_without_user"


def test_app_mention_from_a_bot_is_dropped() -> None:
    assert classify(message_event(text=mention_text(), bot_id="BOTHER")).reason == "own_message"


def test_mention_of_another_user_is_plain_content() -> None:
    assert classify(message_event(text="<@UOTHER> thanks")).operations == ("create",)


def test_edit_that_changes_text_is_a_delete_then_an_update() -> None:
    decision = classify(edit_event(text="new text", previous_text="old text"))
    assert decision.operations == ("delete", "update")
    assert decision.message_ts == "1700000000.000100"
    assert decision.edit_ts == "1700000100.000200"


def test_edit_without_change_emits_nothing() -> None:
    decision = classify(edit_event(text="same", previous_text="same"))
    assert not decision.has_output
    assert decision.reason == "edit_without_change"


def test_edit_that_only_changes_attached_file_ids_is_a_change() -> None:
    decision = classify(edit_event(text="same", previous_text="same", files=["F1"], previous_files=["F1", "F2"]))
    assert decision.operations == ("delete", "update")


def test_edit_with_the_same_files_and_text_is_no_change_even_when_file_order_differs() -> None:
    decision = classify(edit_event(text="same", previous_text="same", files=["F2", "F1"], previous_files=["F1", "F2"]))
    assert decision.reason == "edit_without_change"


def test_edit_that_removes_every_file_is_a_change() -> None:
    decision = classify(edit_event(text="same", previous_text="same", files=[], previous_files=["F1"]))
    assert decision.operations == ("delete", "update")


def test_edit_that_leaves_no_content_still_emits_the_update() -> None:
    decision = classify(edit_event(text="", previous_text="old", files=[], previous_files=None))
    assert decision.operations == ("delete", "update")


def test_edited_message_that_mentions_the_bot_is_not_ingested() -> None:
    decision = classify(edit_event(text=mention_text("changed?"), previous_text="before"))
    assert not decision.has_output
    assert decision.reason == "edited_mention"


def test_edit_falls_back_to_the_event_timestamp_when_the_message_has_no_edit_time() -> None:
    event = edit_event(text="b", previous_text="a")
    del event["message"]["edited"]
    assert classify(event).edit_ts == event["event_ts"]


def test_edit_of_an_own_message_is_dropped() -> None:
    event = edit_event(text="b", previous_text="a")
    event["message"]["user"] = BOT_USER
    assert classify(event).reason == "own_message"


def test_edit_without_identity_is_dropped() -> None:
    event = edit_event(text="b", previous_text="a")
    event["message"]["ts"] = ""
    assert classify(event).reason == "missing_fields"


def test_delete_becomes_a_delete_operation() -> None:
    decision = classify(delete_event(ts="1700000000.000100"))
    assert decision.operations == ("delete",)
    assert decision.message_ts == "1700000000.000100"
    assert decision.channel_id == "C1"


def test_delete_of_a_mention_or_own_message_is_not_a_delete() -> None:
    assert classify(delete_event(text=mention_text())).reason == "deleted_mention"
    event = delete_event()
    event["previous_message"]["user"] = BOT_USER
    assert classify(event).reason == "own_message"


def test_delete_without_identity_is_dropped() -> None:
    event = delete_event()
    event["deleted_ts"] = ""
    event["previous_message"]["ts"] = ""
    assert classify(event).reason == "missing_fields"


def test_formatting_wrappers_are_stripped_around_the_question_only() -> None:
    assert strip_slack_formatting(text="*_hello_*") == "hello"
    assert strip_slack_formatting(text="```code```") == "code"
    assert strip_slack_formatting(text="a *b* c") == "a *b* c"
    assert strip_slack_formatting(text="``") == "``"
    assert extract_trigger(text=f"<@{BOT_USER}> !ask ", bot_user_id=BOT_USER) == (
        "ask",
        "!ask",
    )  # parity: no space left
    assert extract_trigger(text=f"<@{BOT_USER}>", bot_user_id=BOT_USER) == ("", "")
    assert extract_trigger(text=f"<@{BOT_USER}> hello", bot_user_id=BOT_USER) == ("ask", "hello")


def test_a_mention_that_carries_a_footer_or_lacks_identity_is_not_a_question() -> None:
    assert classify(app_mention_event(text=f"{mention_text()} {CANONICAL_BOT_REPLY_FOOTER}")).reason == "bot_footer"
    assert classify(app_mention_event(ts="")).reason == "missing_fields"
    assert classify(app_mention_event(text="no mention here")).reason == "not_a_message"
