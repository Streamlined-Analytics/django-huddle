"""Message decorations: a host's badge on a message, or panel at the top of a thread.

A host registers :class:`MessageDecorator` subclasses in the
``HUDDLE_MESSAGE_DECORATORS`` setting. A decorator returns a value for each
message it wants to decorate (anything its template can draw), and huddle
draws it with the decorator's ``template_name``:

- a top-level message's decorations sit in its thread summary, which is
  redrawn live whenever the thread gets a reply, so a decoration that depends
  on the replies stays current;
- a reply's decorations sit under its text;
- :meth:`MessageDecorator.decorate_thread` adds a panel at the top of the
  thread side panel, drawn with ``thread_template_name`` and redrawn after
  the viewer posts a reply there.

Lookups are batched: a page of messages costs one
:meth:`~MessageDecorator.decorate_many` call per decorator, however many
messages it holds, and a single message pushed over the websocket costs one
:meth:`~MessageDecorator.decorate` call. Decorations are computed per viewer,
like everything else a websocket connection renders, so they may depend on
what the viewer may see.
"""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Any
from typing import ClassVar

if TYPE_CHECKING:
    from huddle.models import Message


class MessageDecorator:
    """Decorate messages and thread panels for a viewer. Subclass and register in settings.

    ``name`` identifies the decorator (letters, digits, ``_`` or ``-``), is
    unique, and keys its decorations in the JSON payloads. ``template_name``
    draws one message's decoration and ``thread_template_name`` the thread
    panel's; each receives the value as ``decoration``, and the full context
    of the surrounding template (``message_view`` or ``thread``, ``viewer``,
    ``csrf_token`` in a view).
    """

    name: ClassVar[str] = ""
    template_name: ClassVar[str] = ""
    thread_template_name: ClassVar[str] = ""

    def decorate_many(self, viewer: Any, messages: Sequence[Message]) -> Mapping[Any, Any]:
        """Decorations for a page of messages, keyed by message pk. Leave out undecorated messages.

        Called once per page, so look everything up in a fixed number of queries.
        """
        return {}

    def decorate(self, viewer: Any, message: Message) -> Any | None:
        """The decoration for one message (a live websocket update, or a just-posted message).

        Defaults to :meth:`decorate_many` for that one message; override it
        when a single lookup can be cheaper.
        """
        return self.decorate_many(viewer, [message]).get(message.pk)

    def decorate_thread(self, viewer: Any, thread: Message) -> Any | None:
        """A panel for the top of ``thread``'s side panel, or ``None`` for none."""
        return None

    def payload(self, value: Any) -> Any | None:
        """The decoration as JSON for the REST API and websocket JSON mode; ``None`` leaves it out."""
        return None


@dataclass(frozen=True)
class Decoration:
    """One decorator's value for one message or thread, and the template that draws it."""

    decorator: MessageDecorator
    value: Any
    template_name: str

    @property
    def name(self) -> str:
        """The decorator's name."""
        return self.decorator.name

    def payload(self) -> Any | None:
        """The decoration as JSON, or ``None`` when the decorator doesn't send it."""
        return self.decorator.payload(self.value)


class MessageDecorators:
    """The configured decorators, in settings order, and their batched lookups."""

    def __init__(self, decorators: Sequence[MessageDecorator] = ()) -> None:
        self.decorators = list(decorators)

    def __bool__(self) -> bool:
        return bool(self.decorators)

    def for_page(self, viewer: Any, messages: Sequence[Message]) -> dict[Any, tuple[Decoration, ...]]:
        """Each message's decorations, keyed by pk, with one ``decorate_many`` call per decorator."""
        found: dict[Any, list[Decoration]] = {message.pk: [] for message in messages}
        if not messages:
            return {}
        for decorator in self.decorators:
            values = decorator.decorate_many(viewer, messages)
            for message in messages:
                self._add(found[message.pk], decorator, values.get(message.pk))
        return {pk: tuple(decorations) for pk, decorations in found.items()}

    def for_message(self, viewer: Any, message: Message) -> tuple[Decoration, ...]:
        """One message's decorations, with one ``decorate`` call per decorator."""
        found: list[Decoration] = []
        for decorator in self.decorators:
            self._add(found, decorator, decorator.decorate(viewer, message))
        return tuple(found)

    def for_thread(self, viewer: Any, thread: Message) -> tuple[Decoration, ...]:
        """The thread panel's decorations."""
        found: list[Decoration] = []
        for decorator in self.decorators:
            value = decorator.decorate_thread(viewer, thread)
            if value is not None:
                found.append(Decoration(decorator=decorator, value=value, template_name=decorator.thread_template_name))
        return tuple(found)

    @staticmethod
    def _add(found: list[Decoration], decorator: MessageDecorator, value: Any) -> None:
        if value is not None:
            found.append(Decoration(decorator=decorator, value=value, template_name=decorator.template_name))
