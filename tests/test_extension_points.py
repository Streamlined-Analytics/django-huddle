"""Composer extensions, message decorations and thread deep links (ADR-0015)."""

from __future__ import annotations

import pytest
from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.urls import reverse
from rest_framework.test import APIClient

from huddle.conf import get_composer_extensions
from huddle.conf import get_message_decorators
from huddle.exceptions import DuplicateExtensionNameError
from huddle.exceptions import InvalidExtensionError
from huddle.exceptions import InvalidExtensionNameError
from huddle.links import thread_url
from huddle.models import Message
from huddle.routing import websocket_urlpatterns
from huddle.services import ChatService
from tests import extensions

pytestmark = pytest.mark.django_db(transaction=True)

URGENT = "tests.extensions.UrgentExtension"
TICKET_NUMBER = "tests.extensions.TicketNumberExtension"
FLAG = "tests.extensions.FlagDecorator"


@pytest.fixture(autouse=True)
def _reset_recorders():
    extensions.POSTED.clear()
    extensions.DECORATOR_CALLS.clear()


@pytest.fixture
def urgent(settings):
    settings.HUDDLE_COMPOSER_EXTENSIONS = [URGENT]


@pytest.fixture
def flagged(settings):
    settings.HUDDLE_MESSAGE_DECORATORS = [FLAG]


@pytest.fixture
def alice_client(client, alice):
    client.force_login(alice)
    return client


def post_url(channel):
    return reverse("huddle:post", args=[channel.pk])


def reply_url(message):
    return reverse("huddle:reply", args=[message.pk])


def channel_page(client, channel, **params):
    return client.get(reverse("huddle:channel", args=[channel.pk]), params).content.decode()


class TestComposerFields:
    def test_without_extensions_the_composer_is_unchanged(self, alice_client, general):
        page = channel_page(alice_client, general)
        assert "huddle-composer__extension" not in page

    def test_a_channel_composer_shows_the_extension_field(self, urgent, alice_client, general):
        page = channel_page(alice_client, general)
        assert 'name="urgent"' in page
        assert "Mark as urgent" in page

    def test_a_thread_reply_composer_can_differ(self, urgent, alice_client, general, service, alice):
        root = service.post_message(alice, general, "question")
        page = alice_client.get(reverse("huddle:thread", args=[root.pk])).content.decode()
        assert "Escalate this thread" in page
        assert "Mark as urgent" not in page

    def test_an_extension_can_add_nothing_in_a_place(self, urgent, alice_client, service, alice, bob):
        direct = service.open_direct(alice, [bob])
        assert 'name="urgent"' not in channel_page(alice_client, direct)


class TestPosting:
    def test_the_extension_receives_its_cleaned_data_and_the_message(self, urgent, alice_client, general, service, bob):
        response = alice_client.post(
            post_url(general), {"text": "@Bob Jones now please", "mentions": [bob.pk], "urgent": "on"}
        )
        message = Message.objects.get(channel=general)
        assert response.status_code == 200
        assert extensions.POSTED == [
            {"message_id": message.pk, "urgent": True, "thread_id": None, "mentioned": [bob.pk]}
        ]

    def test_a_reply_knows_its_thread(self, urgent, alice_client, general, service, alice, bob):  # noqa: PLR0913
        root = service.post_message(alice, general, "question")
        alice_client.post(reply_url(root), {"text": "@Bob Jones over to you", "mentions": [bob.pk], "urgent": "on"})
        reply = Message.objects.in_thread(root).get()
        assert extensions.POSTED == [
            {"message_id": reply.pk, "urgent": True, "thread_id": root.pk, "mentioned": [bob.pk]}
        ]

    def test_an_unticked_post_still_reaches_the_extension(self, urgent, alice_client, general):
        alice_client.post(post_url(general), {"text": "Morning all"})
        assert [record["urgent"] for record in extensions.POSTED] == [False]

    def test_an_invalid_extension_form_stops_the_post(self, settings, alice_client, general):
        settings.HUDDLE_COMPOSER_EXTENSIONS = [TICKET_NUMBER]
        page = alice_client.post(post_url(general), {"text": "see ticket", "ticket_number": "0"}).content.decode()
        assert not Message.objects.filter(channel=general).exists()
        assert "greater than or equal to 1" in page
        assert 'value="0"' in page


class TestRefusal:
    def test_a_refused_message_is_not_sent_and_says_why_above_the_composer(
        self, urgent, alice_client, general, received_signals
    ):
        page = alice_client.post(post_url(general), {"text": "fire drill", "urgent": "on"}).content.decode()
        assert not Message.objects.filter(channel=general).exists()
        assert received_signals["posted"] == []
        errors_at = page.index("An urgent message must @mention someone.")
        assert errors_at < page.index("huddle-composer__input")
        assert "fire drill</textarea>" in page
        assert 'name="urgent" id="id_urgent" checked' in page

    def test_a_refused_reply_is_not_sent_and_keeps_its_fields(self, urgent, alice_client, general, service, alice):
        root = service.post_message(alice, general, "question")
        page = alice_client.post(reply_url(root), {"text": "escalating", "urgent": "on"}).content.decode()
        assert not Message.objects.in_thread(root).exists()
        assert 'id="huddle-reply-composer"' in page
        assert "An urgent message must @mention someone." in page
        assert "escalating</textarea>" in page
        assert 'name="urgent" id="id_urgent" checked' in page

    def test_refusing_after_posting_rolls_the_message_back(  # noqa: PLR0913
        self, urgent, alice_client, general, service, bob, received_signals
    ):
        page = alice_client.post(
            post_url(general), {"text": "@Bob Jones veto this", "mentions": [bob.pk], "urgent": "on"}
        ).content.decode()
        assert not Message.objects.filter(channel=general).exists()
        assert received_signals["posted"] == []
        assert received_signals["mentioned"] == []
        assert "Vetoed after posting." in page
        assert f'name="mentions" value="{bob.pk}"' in page


class TestRegistry:
    @pytest.mark.parametrize(
        ("paths", "error"),
        [
            (["tests.extensions.NotAnExtension"], InvalidExtensionError),
            (["tests.extensions.UnnamedExtension"], InvalidExtensionNameError),
            ([URGENT, "tests.extensions.SecondUrgentExtension"], DuplicateExtensionNameError),
        ],
    )
    def test_bad_composer_extensions_fail_when_loaded(self, settings, paths, error):
        settings.HUDDLE_COMPOSER_EXTENSIONS = paths
        with pytest.raises(error) as raised:
            get_composer_extensions()
        assert raised.value.context

    def test_a_composer_extension_is_not_a_decorator(self, settings):
        settings.HUDDLE_MESSAGE_DECORATORS = [URGENT]
        with pytest.raises(InvalidExtensionError) as raised:
            get_message_decorators()
        assert raised.value.context["setting"] == "HUDDLE_MESSAGE_DECORATORS"


class TestDecorations:
    def test_a_page_of_messages_is_decorated_in_one_lookup(self, flagged, alice_client, general, service, alice):
        flagged_message = service.post_message(alice, general, "[flag] check the drawings")
        for number in range(3):
            service.post_message(alice, general, f"plain {number}")
        extensions.DECORATOR_CALLS.clear()
        page = channel_page(alice_client, general)
        assert extensions.DECORATOR_CALLS == [("many", 4)]
        summary_at = page.index(f'id="huddle-thread-summary-{flagged_message.pk}"')
        assert page.index('<span class="flag-badge">Flagged for Alice</span>') > summary_at
        assert page.count("flag-badge") == 1

    def test_a_reply_shows_its_decoration_in_the_thread(self, flagged, alice_client, general, service, alice):
        root = service.post_message(alice, general, "question")
        service.post_message(alice, general, "[flag] answer", parent=root)
        page = alice_client.get(reverse("huddle:thread", args=[root.pk])).content.decode()
        assert "Flagged for Alice" in page

    def test_a_just_posted_message_uses_the_single_lookup(self, flagged, alice_client, general):
        page = alice_client.post(post_url(general), {"text": "[flag] new"}).content.decode()
        assert ("one", 1) in extensions.DECORATOR_CALLS
        assert "Flagged for Alice" in page

    def test_the_thread_panel_shows_and_refreshes_its_decoration(self, flagged, alice_client, general, service, alice):
        root = service.post_message(alice, general, "[flag] question")
        page = alice_client.get(reverse("huddle:thread", args=[root.pk])).content.decode()
        assert f'id="huddle-thread-decorations-{root.pk}"' in page
        assert "Flagged thread with 0 replies" in page
        assert page.index("Flagged thread") < page.index(f'id="huddle-message-{root.pk}"')
        replied = alice_client.post(reply_url(root), {"text": "answer"}).content.decode()
        assert f'id="huddle-thread-decorations-{root.pk}" class="huddle-thread__decorations" hx-swap-oob="true"' in (
            replied
        )
        assert "Flagged thread with 1 replies" in replied

    def test_an_undecorated_thread_has_an_empty_panel(self, flagged, alice_client, general, service, alice):
        root = service.post_message(alice, general, "question")
        page = alice_client.get(reverse("huddle:thread", args=[root.pk])).content.decode()
        assert "flag-panel" not in page

    def test_the_rest_api_includes_decoration_payloads(self, flagged, general, service, alice):
        service.post_message(alice, general, "[flag] check")
        service.post_message(alice, general, "plain")
        client = APIClient()
        client.force_authenticate(alice)
        messages = client.get(f"/api/chat/channels/{general.pk}/messages/").json()["results"]
        assert [message["decorations"] for message in messages] == [{"flag": {"text": "Flagged for Alice"}}, {}]


application = URLRouter(websocket_urlpatterns)


async def _connect(user, path="/ws/huddle/"):
    communicator = WebsocketCommunicator(application, path)
    communicator.scope["user"] = user
    await communicator.connect()
    return communicator


@pytest.mark.asyncio
async def test_a_live_message_is_decorated_with_the_single_lookup(flagged, alice, bob):
    channel = await sync_to_async(ChatService().create_channel)(alice, "general")
    await sync_to_async(ChatService().join)(bob, channel)
    communicator = await _connect(bob)
    await communicator.send_json_to({"subscribe": channel.pk})
    assert await communicator.receive_nothing(timeout=0.5)
    extensions.DECORATOR_CALLS.clear()
    await sync_to_async(ChatService().post_message)(alice, channel, "[flag] live")
    received = [await communicator.receive_from(), await communicator.receive_from()]
    message_html = next(html for html in received if "huddle-timeline" in html)
    assert "Flagged for Bob" in message_html
    assert extensions.DECORATOR_CALLS == [("one", 1)]
    await communicator.disconnect()


@pytest.mark.asyncio
async def test_a_live_reply_redraws_the_decorated_thread_summary(flagged, alice):
    channel = await sync_to_async(ChatService().create_channel)(alice, "general")
    root = await sync_to_async(ChatService().post_message)(alice, channel, "[flag] question")
    communicator = await _connect(alice)
    await communicator.send_json_to({"subscribe": channel.pk})
    assert await communicator.receive_nothing(timeout=0.5)
    await sync_to_async(ChatService().post_message)(alice, channel, "answer", parent=root)
    received = [await communicator.receive_from(), await communicator.receive_from()]
    reply_html = next(html for html in received if "thread-replies" in html)
    assert f"outerHTML:#huddle-thread-summary-{root.pk}" in reply_html
    assert "Flagged for Alice" in reply_html
    await communicator.disconnect()


@pytest.mark.asyncio
async def test_live_json_includes_decoration_payloads(flagged, alice):
    channel = await sync_to_async(ChatService().create_channel)(alice, "general")
    communicator = await _connect(alice, "/ws/huddle/?format=json")
    await communicator.send_json_to({"subscribe": channel.pk})
    assert await communicator.receive_nothing(timeout=0.5)
    await sync_to_async(ChatService().post_message)(alice, channel, "[flag] live")
    received = [await communicator.receive_json_from(), await communicator.receive_json_from()]
    created = next(event for event in received if event["type"] == "message.created")
    assert created["message"]["decorations"] == {"flag": {"text": "Flagged for Alice"}}
    await communicator.disconnect()


class TestThreadLinks:
    def test_thread_opens_that_thread_beside_the_channel(self, alice_client, general, service, alice):
        root = service.post_message(alice, general, "question")
        page = channel_page(alice_client, general, thread=root.pk)
        assert f'hx-get="{reverse("huddle:thread", args=[root.pk])}" hx-trigger="load"' in page

    def test_a_reply_opens_its_parents_thread(self, alice_client, general, service, alice):
        root = service.post_message(alice, general, "question")
        reply = service.post_message(alice, general, "answer", parent=root)
        page = channel_page(alice_client, general, thread=reply.pk)
        assert f'hx-get="{reverse("huddle:thread", args=[root.pk])}"' in page

    @pytest.mark.parametrize("value", ["", "abc", "0", "999999"])
    def test_unknown_or_malformed_threads_open_nothing(self, alice_client, general, value):
        page = channel_page(alice_client, general, thread=value)
        assert 'hx-trigger="load" hx-target="#huddle-thread"' not in page

    def test_another_channels_message_opens_nothing(self, alice_client, general, service, alice):
        elsewhere = service.create_channel(alice, "elsewhere")
        root = service.post_message(alice, elsewhere, "question")
        page = channel_page(alice_client, general, thread=root.pk)
        assert 'hx-trigger="load" hx-target="#huddle-thread"' not in page

    def test_thread_url_builds_the_link(self, general, service, alice):
        root = service.post_message(alice, general, "question")
        reply = service.post_message(alice, general, "answer", parent=root)
        channel_url = reverse("huddle:channel", args=[general.pk])
        assert thread_url(root) == f"{channel_url}?thread={root.pk}#huddle-message-{root.pk}"
        assert thread_url(reply) == f"{channel_url}?thread={root.pk}#huddle-message-{reply.pk}"
        assert thread_url(root, channel_url="/projects/7/chat/3/") == (
            f"/projects/7/chat/3/?thread={root.pk}#huddle-message-{root.pk}"
        )
        assert thread_url(root, channel_url="/chat/3/?tab=all") == (
            f"/chat/3/?tab=all&thread={root.pk}#huddle-message-{root.pk}"
        )
