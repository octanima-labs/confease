"""Portable text for path values: user-directory placeholders and their expansion.

Path-typed defaults are shown with environment-variable placeholders for
user-specific prefixes, and textual overrides of those defaults are expanded
back into paths. Only variables actually set to absolute paths are used, so
every rendered placeholder expands on the machine that produced it.
"""

import ntpath
import os
import posixpath
from collections.abc import Mapping
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from types import ModuleType
from typing import Any

POSIX_VARIABLES = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "HOME")
WINDOWS_VARIABLES = ("APPDATA", "LOCALAPPDATA", "USERPROFILE")


def _module(value: Any) -> ModuleType:
    """Select path semantics from the value's flavour, else the running platform."""
    if isinstance(value, PureWindowsPath):
        return ntpath
    if isinstance(value, PurePosixPath):
        return posixpath
    return os.path


def contract_path(value: os.PathLike, environ: Mapping[str, str] | None = None) -> str:
    """Return path text with the longest matching user-directory prefix as a variable.

    POSIX paths use ``$NAME`` for XDG base directories and ``HOME``; Windows
    paths use ``%NAME%`` for ``APPDATA``, ``LOCALAPPDATA``, and ``USERPROFILE``.
    Prefixes match whole path components. Unset, relative, or root-valued
    variables are ignored, and unmatched paths are returned unchanged.

    Raises:
        TypeError: If the path does not have a text representation.
    """
    text = os.fspath(value)
    if not isinstance(text, str):
        raise TypeError(f"Path value has no text representation: {value!r}")
    module = _module(value)
    windows = module is ntpath
    environ = os.environ if environ is None else environ
    candidate = module.normcase(text)
    best: tuple[str, str] | None = None
    for name in WINDOWS_VARIABLES if windows else POSIX_VARIABLES:
        base = environ.get(name, "")
        if not base or not module.isabs(base):
            continue
        base = module.normpath(base)
        if module.dirname(base) == base:
            continue
        prefix = module.normcase(base)
        matches = candidate == prefix or (candidate.startswith(prefix) and candidate[len(prefix)] == module.sep)
        if matches and (best is None or len(base) > len(best[1])):
            best = (name, base)
    if best is None:
        return text
    name, base = best
    return (f"%{name}%" if windows else f"${name}") + text[len(base):]


def expand_path(default: os.PathLike, value: Any) -> Any:
    """Convert a textual override of a path default into the default's path type.

    Strings and path-like values are expanded with ``expandvars`` then
    ``expanduser``, using the default's path flavour. Unset variables remain
    literal. Empty strings and other values are returned unchanged.
    """
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str) or not value:
        return value
    module = _module(default)
    text = module.expanduser(module.expandvars(value))
    return type(default)(text) if isinstance(default, PurePath) else Path(text)


def path_text(value: Any, contract: bool) -> Any:
    """Return persistable text for path-like values; other values are unchanged."""
    if not isinstance(value, os.PathLike):
        return value
    text = os.fspath(value)
    if not isinstance(text, str):
        return value
    return contract_path(value) if contract else text
