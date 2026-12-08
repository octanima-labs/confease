"""Platform configuration and state locations for application-bound configuration.

Linux, macOS, and other non-Windows systems follow the XDG Base Directory
specification (``~/.config/<app>``, ``$XDG_CONFIG_HOME``, ``$XDG_CONFIG_DIRS``,
``$XDG_STATE_HOME``). Windows uses platformdirs' native defaults. No author
directory level is added on any platform.

This module is internal. Applications read an instance's locations through
``Confease.path``, ``Confease.system_paths``, and ``Confease.app``.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from platformdirs.api import PlatformDirsABC

DEFAULT_FILENAME = "config.yaml"
RECOVERY_APP = "confease"


@dataclass(frozen=True)
class AppLocations:
    """Resolved configuration files for one application.

    Attributes:
        app: Application name used as the directory name.
        user_config: Editable per-user configuration file.
        site_configs: Read-only system configuration files, most important first.
    """

    app: str
    user_config: Path
    site_configs: tuple[Path, ...]


def _backend_class() -> type[PlatformDirsABC]:
    """Select native directories on Windows and XDG directories elsewhere."""
    if sys.platform == "win32":
        from platformdirs.windows import Windows
        return Windows
    from platformdirs.unix import Unix
    return Unix


def _backend(app: str) -> PlatformDirsABC:
    """Build the platform backend without an author level, listing every site directory."""
    return _backend_class()(app, appauthor=False, multipath=True)


def _validate_name(value: str, label: str) -> None:
    """Reject names that would escape or nest beneath their directory."""
    if not isinstance(value, str) or value.strip() in {"", ".", ".."}:
        raise ValueError(f"Invalid {label}: {value!r}")
    if any(separator in value for separator in ("/", "\\", os.sep, os.altsep or "/")):
        raise ValueError(f"Invalid {label}: {value!r} must not contain path separators")


def app_locations(app: str, filename: str = DEFAULT_FILENAME) -> AppLocations:
    """Resolve the user and system configuration files of an application.

    Resolution reads environment variables only; it does not touch the
    filesystem.

    Args:
        app: Application name. Must be nonempty and contain no path separators.
        filename: Bare configuration file name placed in each directory.

    Returns:
        The resolved :class:`AppLocations`.

    Raises:
        ValueError: If ``app`` or ``filename`` is empty or contains path separators.
    """
    _validate_name(app, "application name")
    _validate_name(filename, "configuration file name")
    backend = _backend(app)
    sites = tuple(Path(directory).joinpath(filename)
                  for directory in backend.site_config_dir.split(os.pathsep) if directory)
    return AppLocations(app, backend.user_config_path.joinpath(filename), sites)


def recovery_dir() -> Path:
    """Return Confease's durable per-user directory for retained editor text.

    The directory lives in Confease's own state directory, which survives
    reboots, and is not created by this call.
    """
    return _backend(RECOVERY_APP).user_state_path.joinpath("recovery")
