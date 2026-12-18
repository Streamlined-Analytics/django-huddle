"""Live broadcasts are best-effort and come after the signals (ADR-0016)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from django.urls import reverse

from huddle import realtime
from huddle import signals
from huddle.models import Message

pytestmark = pytest.mark.django_db(transaction=True)


class UnreachableChannelLayer:
    """A channel layer whose backend is down: every group send raises."""

    async def group_send(self, group: str, event: dict[str, Any]) -> None:
        raise ConnectionError(group)


class RecordingChannelLayer:
    """A channel layer that records each group send in a shared timeline."""

    def __init__(self, timeline: list[str]) -> None:
        self.timeline = timeline

    async def group_send(self, group: str, event: dict[str, Any]) -> None:
        self.timeline.append(f"broadcast:{event['type']}:{event.get('action', '')}")


@pytest.fixture
def unreachable_layer(monkeypatch):
    monkeypatch.setattr(realtime, "get_channel_layer", UnreachableChannelLayer)


@pytest.fixture
def timeline(monkeypatch):
    """Signals and broadcasts in the order they happened."""
    events: list[str] = []
    monkeypatch.setattr(realtime, "get_channel_layer", lambda: RecordingChannelLayer(events))
    return events


def _failed_broadcasts(caplog) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.getMessage() == "huddle.broadcast.failed"]


class TestUnreachableChannelLayer:
    def test_reply_is_saved_and_every_signal_still_fires(
        self, service, general, alice, bob, received_signals, unreachable_layer, caplog
    ):
        root = service.post_message(alice, general, "question")
        reply = service.post_message(bob, general, "over to @Alice Smith", mentioned=[alice], parent=root)
        assert Message.objects.filter(pk=reply.pk).exists()
        assert [event["message"] for event in received_signals["posted"]] == [root, reply]
        assert [event["user"] for event in received_signals["mentioned"]] == [alice]
        assert [person.pk for person in received_signals["replied"][0]["recipients"]] == [alice.pk]

    def test_each_failed_send_is_logged_with_its_group_and_ids(
        self, service, general, alice, unreachable_layer, caplog
    ):
        message = service.post_message(alice, general, "hello")
        failures = _failed_broadcasts(caplog)
        message_failure = failures[0]
        assert message_failure.levelno == logging.ERROR
        assert message_failure.exc_info is not None
        assert message_failure.__dict__["group"] == realtime.channel_group(general.pk)
        assert message_failure.__dict__["action"] == "created"
        assert message_failure.__dict__["message_id"] == message.pk
        sidebar_groups = [record.__dict__["group"] for record in failures[1:]]
        assert sidebar_groups == [realtime.user_group(alice.pk)]

    def test_edit_delete_and_restore_still_signal(self, service, general, alice, bob, unreachable_layer, caplog):
        mentioned: list[Any] = []
        deleted: list[Any] = []
        restored: list[Any] = []

        def on_mentioned(**kwargs):
            mentioned.append(kwargs["user"])

        def on_deleted(**kwargs):
            deleted.append(kwargs["message"])

        def on_restored(**kwargs):
            restored.append(kwargs["message"])

        signals.user_mentioned.connect(on_mentioned)
        signals.message_deleted.connect(on_deleted)
        signals.message_restored.connect(on_restored)
        try:
            message = service.post_message(alice, general, "hello")
            service.edit_message(alice, message, "hello @Bob Jones", mentioned=[bob])
            service.delete_message(alice, message)
            service.restore_message(alice, message)
        finally:
            signals.user_mentioned.disconnect(on_mentioned)
            signals.message_deleted.disconnect(on_deleted)
            signals.message_restored.disconnect(on_restored)
        assert (mentioned, deleted, restored) == ([bob], [message], [message])
        logged_actions = [record.__dict__["action"] for record in _failed_broadcasts(caplog)]
        assert {"created", "updated", "deleted"} <= set(logged_actions)

    def test_posting_through_the_view_succeeds(self, client, general, alice, unreachable_layer):
        client.force_login(alice)
        response = client.post(reverse("huddle:post", args=[general.pk]), {"text": "hi"}, HTTP_HX_REQUEST="true")
        assert response.status_code == 200
        assert general.messages.filter(body="hi").exists()


class TestOrdering:
    def test_signals_are_sent_before_the_broadcasts(self, service, general, alice, timeline):
        def on_posted(**kwargs):
            timeline.append("signal:posted")

        signals.message_posted.connect(on_posted)
        try:
            service.post_message(alice, general, "hello")
        finally:
            signals.message_posted.disconnect(on_posted)
        assert timeline == ["signal:posted", "broadcast:huddle.message:created", "broadcast:huddle.channel:"]

    def test_a_failing_receiver_does_not_stop_the_broadcast(self, service, general, alice, timeline, caplog):
        def broken_receiver(**kwargs):
            raise RuntimeError

        signals.message_posted.connect(broken_receiver)
        try:
            service.post_message(alice, general, "hello")
        finally:
            signals.message_posted.disconnect(broken_receiver)
        assert "broadcast:huddle.message:created" in timeline
        assert any("on_commit" in record.getMessage() for record in caplog.records)
