"""Loading host extensions listed in settings: composer extensions and message decorators.

Both kinds are classes named by dotted path in a list setting, instantiated
once, and told apart by a ``name`` that must be unique within the setting.
:func:`load_extensions` does the import, type check and name check for both,
so a bad entry fails the same way, with the setting and path in ``context``.
"""

from __future__ import annotations

import re
from typing import Any

from django.utils.module_loading import import_string

from huddle.exceptions import DuplicateExtensionNameError
from huddle.exceptions import InvalidExtensionError
from huddle.exceptions import InvalidExtensionNameError

NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def extension_path(extension: Any) -> str:
    """The dotted path of an extension's class, for error messages."""
    return f"{type(extension).__module__}.{type(extension).__qualname__}"


def load_extensions[ExtensionT](setting: str, paths: list[str], expected: type[ExtensionT]) -> list[ExtensionT]:
    """One instance of each class in ``paths``, in order, each a subclass of ``expected`` with a unique name."""
    extensions: list[ExtensionT] = []
    claimed: dict[str, ExtensionT] = {}
    for path in paths:
        extension_class = import_string(path)
        if not (isinstance(extension_class, type) and issubclass(extension_class, expected)):
            raise InvalidExtensionError(setting, path, expected.__name__, extension_class)
        extension = extension_class()
        _claim_name(claimed, extension)
        extensions.append(extension)
    return extensions


def _claim_name(claimed: dict[str, Any], extension: Any) -> None:
    name: object = getattr(extension, "name", "")
    if not (isinstance(name, str) and NAME_PATTERN.fullmatch(name)):
        raise InvalidExtensionNameError(extension_path(extension), name)
    if name in claimed:
        raise DuplicateExtensionNameError(name, [extension_path(claimed[name]), extension_path(extension)])
    claimed[name] = extension
