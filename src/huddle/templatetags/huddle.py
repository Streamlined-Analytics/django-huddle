"""Template tags for huddle's components: ``{% load huddle %}``."""

from __future__ import annotations

from typing import Any

from django import template

from huddle.composer import ComposerContext
from huddle.conf import get_composer_extensions

register = template.Library()


@register.inclusion_tag("huddle/components/composer_extensions.html", takes_context=True)
def composer_extensions(context: template.Context, channel: Any, thread: Any = None) -> dict[str, Any]:
    """The host's extra composer fields for ``channel`` (and ``thread`` in a reply composer).

    A view that refused a post puts the bound forms in the context as
    ``composer_extension_forms``, so they are drawn again with their values
    and errors. Otherwise each extension builds a fresh form for the viewer.
    Works in any template that has ``viewer`` (or ``request``) in its context.
    """
    bound_forms = context.get("composer_extension_forms")
    if bound_forms is not None:
        return {"extension_forms": bound_forms}
    viewer = context.get("viewer") or context["request"].user
    composer = ComposerContext(viewer, channel, thread=thread)
    return {"extension_forms": get_composer_extensions().forms_for(composer), "composer": composer}
