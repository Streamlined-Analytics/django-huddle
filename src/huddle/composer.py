"""Composer extensions: extra fields on the message and thread reply composers.

A host registers :class:`ComposerExtension` subclasses in the
``HUDDLE_COMPOSER_EXTENSIONS`` setting. For every composer huddle draws, each
extension is asked for a form (:meth:`ComposerExtension.get_form`), knowing who
is writing, in which channel and in which thread (:class:`ComposerContext`).
It can return a different form per place (a channel composer and a thread
reply composer can differ) or ``None`` to add nothing there (in direct
messages, say). The forms are drawn between the message box and the send
button, each with its extension's ``template_name``.

When a message or reply is posted, each form is bound to the same POST data
as huddle's own :class:`~huddle.forms.MessageForm`, so its field names must
not clash with ``text``, ``mentions`` or ``references`` (use a form
``prefix`` if in doubt). If every form is valid, huddle opens one
transaction and:

1. calls :meth:`ComposerExtension.clean` on each extension, which may refuse
   the post by raising :class:`~huddle.exceptions.PostRefusedError`;
2. posts the message through :class:`~huddle.services.ChatService`;
3. calls :meth:`ComposerExtension.posted` on each extension with the new
   message. Raising ``PostRefusedError`` here rolls the message back too.

A refusal is shown above the composer, the message is not sent, and every
field (the text, the picked mentions, the extension fields) keeps its value.
Signals and broadcasts only go out once the transaction commits, so a refused
message is never announced.

Extensions only see posts made from the composer. ``ChatService.post_message``
and the REST API post without them.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Any
from typing import ClassVar

from django.db import transaction

from huddle.exceptions import PostRefusedError

if TYPE_CHECKING:
    from django import forms

    from huddle.forms import MessageForm
    from huddle.models import Channel
    from huddle.models import Message
    from huddle.services import ChatService

logger = logging.getLogger(__name__)

DEFAULT_EXTENSION_TEMPLATE = "huddle/components/composer_extension.html"


@dataclass(frozen=True)
class ComposerContext:
    """Where a composer is: who is writing, in which channel, and in which thread.

    ``thread`` is the thread's top-level message for a reply composer, and
    ``None`` for the channel's own composer.
    """

    user: Any
    channel: Channel
    thread: Message | None = None

    @property
    def is_reply(self) -> bool:
        """Whether this is a thread's reply composer."""
        return self.thread is not None


@dataclass(frozen=True)
class Draft:
    """The message as huddle's form cleaned it, before it is posted.

    ``mentioned`` are the people picked from autocomplete and ``references``
    the picked ``kind:id`` tokens; typed ``@names`` and codes are resolved when
    it is posted (``ChatService.encode`` shows what they would resolve to).
    """

    text: str
    mentioned: tuple[Any, ...] = ()
    references: tuple[str, ...] = ()

    @classmethod
    def from_form(cls, form: MessageForm) -> Draft:
        """The draft in a valid :class:`~huddle.forms.MessageForm`."""
        return cls(
            text=form.cleaned_data["text"],
            mentioned=tuple(form.cleaned_data["mentions"]),
            references=tuple(form.cleaned_data["references"]),
        )


class ComposerExtension:
    """Extra fields on the composer, and what to do with them. Subclass and register in settings.

    ``name`` identifies the extension (letters, digits, ``_`` or ``-``) and must
    be unique. ``template_name`` draws the form; it receives ``form``,
    ``extension`` and ``composer``. The default draws each field with its
    label and errors.
    """

    name: ClassVar[str] = ""
    template_name: ClassVar[str] = DEFAULT_EXTENSION_TEMPLATE

    def get_form(self, composer: ComposerContext, data: Mapping[str, Any] | None = None) -> forms.Form | None:
        """The form to add to this composer, bound to ``data`` when posting; ``None`` adds nothing here."""
        raise NotImplementedError

    def clean(self, composer: ComposerContext, form: forms.Form, draft: Draft) -> None:
        """Check the post before it is made; raise ``PostRefusedError`` to refuse it.

        Runs inside the posting transaction, after every form is valid.
        """

    def posted(self, composer: ComposerContext, form: forms.Form, draft: Draft, message: Message) -> None:
        """Act on the message just posted, in the same transaction.

        Raise ``PostRefusedError`` to refuse after all: the message is rolled
        back and never announced.
        """


@dataclass(frozen=True)
class ExtensionForm:
    """One extension's form on one composer."""

    extension: ComposerExtension
    form: forms.Form

    @property
    def template_name(self) -> str:
        """The template that draws this form."""
        return self.extension.template_name


class ComposerExtensions:
    """The configured composer extensions, in settings order."""

    def __init__(self, extensions: Iterable[ComposerExtension] = ()) -> None:
        self.extensions = list(extensions)

    def __bool__(self) -> bool:
        return bool(self.extensions)

    def forms_for(self, composer: ComposerContext, data: Mapping[str, Any] | None = None) -> list[ExtensionForm]:
        """Each extension's form for ``composer``, leaving out extensions that add nothing there."""
        found: list[ExtensionForm] = []
        for extension in self.extensions:
            form = extension.get_form(composer, data)
            if form is not None:
                found.append(ExtensionForm(extension=extension, form=form))
        return found


class ComposerSubmission:
    """One post from a composer: huddle's message form plus each extension's form.

    :meth:`post` posts the message, or returns ``None`` and leaves the reason
    on the forms: field errors, or a refusal as a non-field error on
    ``message_form``.
    """

    def __init__(
        self,
        composer: ComposerContext,
        message_form: MessageForm,
        extension_forms: list[ExtensionForm],
        service: ChatService,
    ) -> None:
        self.composer = composer
        self.message_form = message_form
        self.extension_forms = extension_forms
        self.service = service

    def is_valid(self) -> bool:
        """Whether huddle's form and every extension form are valid (all are checked, to show every error)."""
        results = [self.message_form.is_valid()]
        results.extend(extension_form.form.is_valid() for extension_form in self.extension_forms)
        return all(results)

    def post(self) -> Message | None:
        """Post the message, or return ``None`` if a form is invalid or an extension refused it."""
        if not self.is_valid():
            return None
        draft = Draft.from_form(self.message_form)
        try:
            return self._post_in_transaction(draft)
        except PostRefusedError as refusal:
            logger.info(
                "huddle.post.refused",
                extra={
                    "channel_id": self.composer.channel.pk,
                    "user_id": self.composer.user.pk,
                    "refusal": refusal.context,
                },
            )
            self.message_form.add_error(None, str(refusal))
            return None

    def _post_in_transaction(self, draft: Draft) -> Message:
        with transaction.atomic():
            for extension_form in self.extension_forms:
                extension_form.extension.clean(self.composer, extension_form.form, draft)
            message = self.service.post_message(
                self.composer.user,
                self.composer.channel,
                draft.text,
                mentioned=draft.mentioned,
                references=draft.references,
                parent=self.composer.thread,
            )
            for extension_form in self.extension_forms:
                extension_form.extension.posted(self.composer, extension_form.form, draft, message)
        return message
