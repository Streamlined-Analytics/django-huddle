"""Settings for django-huddle, with defaults.

``HUDDLE_POLICY``
    Dotted path to a :class:`~huddle.policy.ChatPolicy` subclass.
``HUDDLE_BASE_TEMPLATE``
    Template the chat pages extend. It must define a ``content`` block.
``HUDDLE_PAGE_SIZE``
    Messages loaded per page of channel history.
``HUDDLE_MAX_MESSAGE_LENGTH``
    Longest message body accepted, in characters.
``HUDDLE_WEBSOCKET_URL``
    Path the browser opens its chat websocket on.
``HUDDLE_REFERENCE_RESOLVERS``
    Dotted paths to :class:`~huddle.references.ReferenceResolver` subclasses
    that turn typed codes (``#B3.2``, or another ``trigger`` such as ``!0004``)
    into links to host objects. Empty means ``#`` stays plain text. Earlier
    entries win when two resolvers with the same trigger resolve the same code.
``HUDDLE_FREE_TYPED_MENTIONS``
    Whether a typed ``@handle`` (a display name without spaces, or an email
    local part) becomes a mention without being picked from autocomplete.
``HUDDLE_COMPOSER_EXTENSIONS``
    Dotted paths to :class:`~huddle.composer.ComposerExtension` subclasses
    that add fields to the message and reply composers, and may refuse a post.
``HUDDLE_MESSAGE_DECORATORS``
    Dotted paths to :class:`~huddle.decorations.MessageDecorator` subclasses
    that add badges to messages and panels to threads.
"""

from __future__ import annotations

import functools
from typing import Any

from django.conf import settings
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.utils.module_loading import import_string

from huddle.composer import ComposerExtension
from huddle.composer import ComposerExtensions
from huddle.decorations import MessageDecorator
from huddle.decorations import MessageDecorators
from huddle.exceptions import InvalidReferenceResolverError
from huddle.extensions import load_extensions
from huddle.policy import ChatPolicy
from huddle.references import ReferenceRegistry
from huddle.references import ReferenceResolver

DEFAULTS: dict[str, Any] = {
    "HUDDLE_POLICY": "huddle.policy.ChatPolicy",
    "HUDDLE_BASE_TEMPLATE": "huddle/base.html",
    "HUDDLE_PAGE_SIZE": 50,
    "HUDDLE_MAX_MESSAGE_LENGTH": 10_000,
    "HUDDLE_WEBSOCKET_URL": "/ws/huddle/",
    "HUDDLE_REFERENCE_RESOLVERS": [],
    "HUDDLE_FREE_TYPED_MENTIONS": True,
    "HUDDLE_COMPOSER_EXTENSIONS": [],
    "HUDDLE_MESSAGE_DECORATORS": [],
}


def get_setting(name: str) -> Any:
    """Return a huddle setting, falling back to its default."""
    return getattr(settings, name, DEFAULTS[name])


@functools.cache
def get_policy() -> ChatPolicy:
    """Return the configured chat policy instance (cached until settings change)."""
    policy_class = import_string(get_setting("HUDDLE_POLICY"))
    if not (isinstance(policy_class, type) and issubclass(policy_class, ChatPolicy)):
        msg = f"HUDDLE_POLICY must point at a ChatPolicy subclass, got {policy_class!r}."
        raise TypeError(msg)
    return policy_class()


@functools.cache
def get_reference_registry() -> ReferenceRegistry:
    """Return the configured reference resolvers (cached until settings change)."""
    resolvers: list[ReferenceResolver] = []
    for path in get_setting("HUDDLE_REFERENCE_RESOLVERS"):
        resolver_class = import_string(path)
        if not (isinstance(resolver_class, type) and issubclass(resolver_class, ReferenceResolver)):
            raise InvalidReferenceResolverError(path, resolver_class)
        resolvers.append(resolver_class())
    return ReferenceRegistry(resolvers)


@functools.cache
def get_composer_extensions() -> ComposerExtensions:
    """Return the configured composer extensions (cached until settings change)."""
    setting = "HUDDLE_COMPOSER_EXTENSIONS"
    return ComposerExtensions(load_extensions(setting, get_setting(setting), ComposerExtension))


@functools.cache
def get_message_decorators() -> MessageDecorators:
    """Return the configured message decorators (cached until settings change)."""
    setting = "HUDDLE_MESSAGE_DECORATORS"
    return MessageDecorators(load_extensions(setting, get_setting(setting), MessageDecorator))


@receiver(setting_changed)
def _reset_cached_settings(*, setting: str, **kwargs: Any) -> None:
    if setting == "HUDDLE_POLICY":
        get_policy.cache_clear()
    if setting == "HUDDLE_REFERENCE_RESOLVERS":
        get_reference_registry.cache_clear()
    if setting == "HUDDLE_COMPOSER_EXTENSIONS":
        get_composer_extensions.cache_clear()
    if setting == "HUDDLE_MESSAGE_DECORATORS":
        get_message_decorators.cache_clear()
