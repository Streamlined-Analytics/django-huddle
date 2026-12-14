"""Composer extensions and message decorators used by the extension-point tests."""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Sequence
from typing import Any

from django import forms

from huddle.composer import ComposerContext
from huddle.composer import ComposerExtension
from huddle.composer import Draft
from huddle.decorations import MessageDecorator
from huddle.exceptions import PostRefusedError
from huddle.models import Message

POSTED: list[dict[str, Any]] = []
DECORATOR_CALLS: list[tuple[str, int]] = []


class UrgentForm(forms.Form):
    urgent = forms.BooleanField(required=False, label="Mark as urgent")

    def __init__(self, *args: Any, escalating: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if escalating:
            self.fields["urgent"].label = "Escalate this thread"


class UrgentExtension(ComposerExtension):
    """A tick in named channels, relabelled in threads, absent from direct messages."""

    name = "urgent"

    def get_form(self, composer: ComposerContext, data: Mapping[str, Any] | None = None) -> forms.Form | None:
        if composer.channel.is_direct:
            return None
        return UrgentForm(data, escalating=composer.is_reply)

    def clean(self, composer: ComposerContext, form: forms.Form, draft: Draft) -> None:
        if form.cleaned_data["urgent"] and not draft.mentioned:
            raise PostRefusedError("An urgent message must @mention someone.", channel_id=composer.channel.pk)

    def posted(self, composer: ComposerContext, form: forms.Form, draft: Draft, message: Message) -> None:
        if "veto" in draft.text:
            raise PostRefusedError("Vetoed after posting.", message_id=message.pk)
        POSTED.append(
            {
                "message_id": message.pk,
                "urgent": form.cleaned_data["urgent"],
                "thread_id": composer.thread.pk if composer.thread is not None else None,
                "mentioned": [person.pk for person in draft.mentioned],
            }
        )


class TicketNumberForm(forms.Form):
    ticket_number = forms.IntegerField(required=False, min_value=1, label="Ticket number")


class TicketNumberExtension(ComposerExtension):
    """A field that can fail its own validation."""

    name = "ticket-number"

    def get_form(self, composer: ComposerContext, data: Mapping[str, Any] | None = None) -> forms.Form | None:
        return TicketNumberForm(data)


class FlagDecorator(MessageDecorator):
    """Badges messages whose text starts with ``[flag]``; a panel on threads whose top message does."""

    name = "flag"
    template_name = "tests/flag_badge.html"
    thread_template_name = "tests/flag_panel.html"

    def decorate_many(self, viewer: Any, messages: Sequence[Message]) -> Mapping[Any, Any]:
        DECORATOR_CALLS.append(("many", len(messages)))
        return {message.pk: f"Flagged for {viewer.first_name}" for message in messages if _flagged(message)}

    def decorate(self, viewer: Any, message: Message) -> Any | None:
        DECORATOR_CALLS.append(("one", 1))
        return f"Flagged for {viewer.first_name}" if _flagged(message) else None

    def decorate_thread(self, viewer: Any, thread: Message) -> Any | None:
        if not _flagged(thread):
            return None
        return {"replies": Message.objects.in_thread(thread).count()}

    def payload(self, value: Any) -> Any | None:
        return {"text": value}


def _flagged(message: Message) -> bool:
    return message.body.startswith("[flag]")


class NotAnExtension:
    name = "nope"


class UnnamedExtension(ComposerExtension):
    pass


class SecondUrgentExtension(UrgentExtension):
    pass
