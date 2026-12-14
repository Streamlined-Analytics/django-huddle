"""Links into chat: a channel with a thread open beside it.

``?thread=<message id>`` on a channel's URL opens that message's thread in
the side panel when the page loads. The id may be the thread's top-level
message or any reply in it. :func:`thread_url` builds such a link, for
notifications, emails or a host page that says "discussed in chat".
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlencode

from django.urls import reverse

if TYPE_CHECKING:
    from huddle.models import Message

THREAD_PARAMETER = "thread"


def thread_url(message: Message, *, channel_url: str | None = None) -> str:
    """A link to ``message``'s channel that opens its thread and scrolls to the message.

    ``channel_url`` is the page showing the channel, for hosts that mount
    huddle's channel view at their own URL; it defaults to ``huddle:channel``.
    The thread is the message's own, or its parent's if it is a reply.
    """
    if channel_url is None:
        channel_url = reverse("huddle:channel", kwargs={"channel_pk": message.channel_id})
    thread_id = message.parent_id or message.pk
    separator = "&" if "?" in channel_url else "?"
    query = urlencode({THREAD_PARAMETER: thread_id})
    return f"{channel_url}{separator}{query}#huddle-message-{message.pk}"
