"""Core configuration model for ``confease``.

The module exposes :class:`Confease`, a small configuration container that
combines in-code defaults, configuration files, environment variables, and
``argparse`` namespaces. Conflicts are resolved by origin precedence, which
defaults to ``CLI > ENV > USR > SYS > DEF``.
"""
import copy
import os
import shutil
import tempfile
import warnings
from argparse import Namespace
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from edital import TuiEditor

from confease.backups import create_backup, latest_backup
from confease.documents import commented_defaults, install_draft
from confease.editing import (
    VALIDATION_ERRORS,
    ConfigRejected,
    install_text,
    read_text,
    text_validator,
)
from confease.keyed import Contribution, KeyedList, fold
from confease.locations import DEFAULT_FILENAME, AppLocations, app_locations
from confease.mappings import (
    flatten,
    nest,
    normalize_flat,
    validate_key,
    validate_merge,
    validate_paths,
)
from confease.parsers import PARSER_CLASSES, PARSERS, Parser, Yaml, _yaml_load
from confease.pathvars import expand_path, path_text

CLI = 'cli' # cli params
ENV = 'env' # Environment variables
SYS = 'system' # System files and supplied files outside the application's user config directory
USR = 'user' # The destination, files inside the application's user config directory, and set() values
DEF = 'default' # Bundled configuration
ORIGINS = [
    CLI,
    ENV,
    USR,
    SYS,
    DEF
]

class ConfeaseWarning(UserWarning):
    """A configuration source was skipped while rebuilding configuration.

    Emitted for malformed or unreadable system files and for registered extra
    files that became missing, unreadable, or malformed after registration.
    Escalate with ``warnings.simplefilter("error", ConfeaseWarning)``.
    """


class _Snapshot(NamedTuple):
    """Staged effective entries with the user layer they were built from."""

    entries: list['Confitem']
    user: dict[str, Any]


class Confitem:
    """Single flattened configuration value with its source origin.

    ``Confease`` stores effective configuration as ``Confitem`` leaves. Nested
    values use dotted keys such as ``"database.host"`` while preserving the
    original Python value type.

    Items of keyed lists also keep every source's contribution, so later
    sources can be combined with earlier ones regardless of arrival order.
    """

    _contributions: tuple[Contribution, ...] | None = None
    _element_origins: dict[str, dict[Any, str]] | None = None

    def __init__(self, key: str, value: Any, origin: str):
        """Create a configuration item.

        Args:
            key: Configuration path. Nested leaves use dotted segments at any
                depth, for example ``"database.primary.host"``.
            value: Stored Python value. Values are not coerced to strings.
            origin: Source origin for the value. Must be one of
                :data:`ORIGINS`.

        Raises:
            ValueError: If ``origin`` is not a supported source origin.
        """
        self._key = str(key)
        self._value = value
        if origin in ORIGINS:
            self._origin = origin
        else:
            raise ValueError(f"Unknown origin '{origin}'. Allowed: {ORIGINS}")

    @classmethod
    def _keyed(cls, key: str, spec: KeyedList, previous: 'Confitem | None',
               contribution: Contribution, priority: Callable[[str], int]) -> 'Confitem':
        """Return a keyed-list item with ``contribution`` replacing its source's earlier one.

        Raises:
            ValueError: If the combined contributions break the keyed-list rules.
        """
        contributions = list(previous._contributions or ()) if previous is not None else []
        for index, existing in enumerate(contributions):
            if existing.source == contribution.source:
                contributions[index] = contribution
                break
        else:
            contributions.append(contribution)
        combined = fold(key, spec, contributions, priority)
        item = cls(key, combined.value, combined.origin)
        item._contributions = tuple(contributions)
        item._element_origins = combined.element_origins
        return item
    
    @property
    def key(self):
        """Return the flattened config key."""
        return self._key
    
    @property
    def value(self):
        """Return the stored value without coercion; keyed lists return a copy."""
        if self._contributions is not None:
            return copy.deepcopy(self._value)
        return self._value

    @property
    def origin(self):
        """Return the source origin that provided this value."""
        return self._origin
    
    def __eq__(self, other):
        """Compare by key for strings or by all fields for other items."""
        if isinstance(other, str):
            return other == self._key
        elif isinstance(other, Confitem):
            return (other.key, other.value, other.origin) == (self._key, self._value, self._origin)
        else:
            return False
    
    def __repr__(self):
        """Return a developer-friendly representation."""
        return f"Confitem<{self._key}, {self._value}, {self._origin}>"
    
    def __str__(self):
        """Return the string form of the stored value."""
        return str(self._value)
    


class Confease:
    """Configuration container with defaults, persistence, and precedence.

    ``Confease`` keeps one effective value per key. Values can come from
    defaults, files, environment variables, or command-line namespaces, and the
    configured ``preference`` decides which origin wins when multiple sources
    define the same key.

    Nested mappings support arbitrary depth and are flattened into dotted
    ``Confitem`` leaves internally, with placeholders for empty mappings until
    descendants populate them. Mapping/non-mapping structural changes are
    rejected, while ordinary leaf type changes remain valid. Parsers encode
    hierarchy for their format and return canonical nested mappings on load.
    Dots are reserved path separators. Lists are whole values replaced by the
    winning origin, unless declared in ``keyed_lists``: those combine every
    origin's elements by a key field (see :class:`KeyedList`) and stay single
    leaves without indexed paths.
    """

    def __init__(
        self,
        path: str | Path | None = None,
        reload: bool = False,
        parser: type[Parser] | None = Yaml,
        template: str | Path | None = None,
        preference = (CLI, ENV, USR, SYS, DEF),
        backup: bool = False,
        items: dict[str, Any] | None = None,
        *,
        autoload: bool = True,
        validator: Callable[[dict[str, Any]], object] | None = None,
        keyed_lists: Mapping[str, KeyedList] | None = None,
        _locations: AppLocations | None = None,
    ):
        """Initialize a configuration object.

        Args:
            path: Configuration file path, readable afterwards as :attr:`path`.
                When omitted, the instance is runtime-only and ``save()`` does
                not persist anything.
            reload: If true, reload the configured file before value reads and
                save immediately after ``set()``.
            parser: Parser class used for ``path``. Pass ``None`` to infer the
                parser from the file suffix.
            template: Optional default configuration file, read with the active
                parser as default-origin values without copying to ``path``.
                Cannot be combined with nonempty ``items``. Explicit ``reset()``
                restores its exact content to ``path`` and reloads it.
            preference: Origins ordered from highest to lowest priority.
                Omitted origins are appended after the provided ones.
            backup: Keep an exact sibling snapshot before persisted changes to
                an existing file. Disabled by default; automatic saves inherit
                this policy. Individual persistence operations can override it.
            items: In-code default configuration values. Arbitrarily nested
                dictionaries and empty mappings are accepted. Keys may use
                constructor option names without affecting those options. ``None`` or an empty dictionary
                provides no defaults. Replaces the former keyword-default API.
            autoload: Load an existing destination during construction by default.
                When false, defer loading until the first ordinary read, mutation,
                save, or source overlay. Recovery through transactional editing,
                reset, or restore bypasses this initial destination load. Parser,
                defaults, preference, and template validation still occur.
            validator: Optional application check of the effective configuration,
                run before ``save()``, ``restore()``, template ``reset()``,
                automatic saves, and installing ``edit_file()`` text. It receives a
                plain nested dict copy of every layer (defaults, system files, the
                candidate user values, registered files, environment, and CLI)
                merged with the active precedence; path-typed keys arrive as paths.
                It rejects by raising ``ValueError`` or ``TypeError``, reported as
                :class:`ConfigRejected`; other exceptions propagate unchanged. It
                may run several times per operation and must be side-effect free.
                Loading, construction, and source registration are never
                validated, so ``autoload=False`` with ``edit_file()`` can repair a
                rejected destination. Because the whole effective configuration is
                judged, an invalid system file, environment variable, or CLI value
                can make every candidate fail. ``None`` disables validation.
            keyed_lists: Optional mapping from a scalar or dotted configuration
                key to a :class:`KeyedList` declaration. Those lists combine the
                elements of every origin, matched by the declared key field, in
                increasing precedence; other lists stay whole values. Each origin
                must supply a list of mappings with a unique, nonempty string key
                per element, and may not change a fixed field. Invalid values are
                reported as ``ValueError`` by the operation that introduces them:
                ``load()``, ``set()``, ``edit_file()``, ``restore()``, and
                ``reset()`` raise and keep the previous configuration, and system
                or registered files are skipped with a :class:`ConfeaseWarning`.
                A lower-precedence registered file merged after a conflicting
                user value is therefore the one skipped. Keyed-list errors are
                reported before ``validator`` runs. ``None`` declares none.
            _locations: Internal application binding set by :meth:`for_app`.

        Raises:
            AttributeError: If both ``template`` and nonempty ``items`` are given.
            TypeError: If ``items`` is neither a dictionary nor ``None``, if
                ``validator`` is neither callable nor ``None``, if
                ``keyed_lists`` is not a mapping of string keys to
                :class:`KeyedList`, or a legacy/unknown constructor keyword is
                supplied.
            FileNotFoundError: If the configured template is missing.
            ValueError: If the parser, source preference, or a ``keyed_lists``
                key is invalid, or a default breaks the keyed-list rules.
        """
        if items is not None and not isinstance(items, dict):
            raise TypeError("items must be a dictionary or None")
        if validator is not None and not callable(validator):
            raise TypeError("validator must be callable or None")
        self._validator = validator
        self._keyed = self._keyed_declarations(keyed_lists)
        items = {} if items is None else items
        if path is None:
            self._path: Path | None = None
            print("[-] Runtime-only configuration. No path provided, so conf file will not persist")
        else:
            self._path = Path(path).expanduser()
        self._reload = bool(reload) # if reload, changes are saved instantly and each time conf is accessed, it is readed from file; in this way the conf 'reloads' itself
        self._backup = bool(backup)
        self._preference: list[str] | None = None
        self.preference = preference
        self._defaults: list[Confitem] = self._default_entries(items)
        self._entries: list[Confitem] | None = None
        self._user: dict[str, Any] | None = None
        self._template: Path | None = None
        self._parser: type[Parser]
        self._locations = _locations
        self._overlay_files: list[tuple[Path, type[Parser], str]] = []
        self._overlay_env = False
        self._overlay_cli: dict[str, Any] = {}
        self.editor: Any = TuiEditor()

        if template:
            if not items:
                self._template = Path(template).expanduser()
            else:
                raise AttributeError("Template and default values are not compatible. Use a single default source")
        if parser is None:
            if self._path is not None and self._path.suffix in PARSER_CLASSES:
                self._parser = PARSER_CLASSES[self._path.suffix]
            else:
                raise ValueError(f"Unknown parser '{parser}'. Allowed: {PARSERS}")
        else:
            if isinstance(parser, type) and issubclass(parser, Parser):
                self._parser = parser
            else:
                raise ValueError(f"Unknown parser '{parser}'. Allowed: {PARSERS}")

        if self._template is not None:
            self._defaults = self._default_entries(self._parser.load(self._template))

        if autoload and self._path is not None and (
                self._path.exists() or any(path.exists() for path in self._site_configs())):
            self._ensure_entries()

    @classmethod
    def for_app(cls, app: str, filename: str = DEFAULT_FILENAME, **options) -> "Confease":
        """Bind configuration to an application's platform locations.

        The destination is ``filename`` in the application's user configuration
        directory (``$XDG_CONFIG_HOME/<app>`` or ``~/.config/<app>`` on Linux and
        macOS; platformdirs' native per-user directory on Windows). The same file
        in every system configuration directory (``$XDG_CONFIG_DIRS`` entries or
        ``/etc/xdg`` on Linux and macOS) is loaded as read-only ``SYS`` values;
        earlier directories win. Malformed or unreadable system files are skipped
        with a :class:`ConfeaseWarning`. No directories or files are created until
        the destination is written. The instance reports these locations through
        :attr:`path` and :attr:`system_paths`, and the name through :attr:`app`.

        Args:
            app: Application name; nonempty and without path separators.
            filename: Bare configuration file name. Its suffix selects the parser
                unless ``parser`` is supplied.
            **options: Constructor keyword options other than ``path``, such
                as ``items``, ``autoload``, ``validator``, or ``keyed_lists``.
                Keyed lists combine the system files' elements with the user's,
                and a system file that breaks their rules is skipped with a
                :class:`ConfeaseWarning`.

        Returns:
            An application-bound ``Confease`` instance.

        Raises:
            ValueError: If a name is invalid or the suffix has no parser.
            TypeError: If ``path`` is supplied.
        """
        if "path" in options:
            raise TypeError("for_app() resolves the destination path; do not pass path")
        locations = app_locations(app, filename)
        options.setdefault("parser", None)
        return cls(locations.user_config, _locations=locations, **options)

    @property
    def app(self) -> str | None:
        """Return the bound application name, or ``None`` for explicit paths."""
        return None if self._locations is None else self._locations.app

    @property
    def path(self) -> Path | None:
        """Return the destination file, or ``None`` for runtime-only configuration.

        This is the file that ``load()``, ``save()``, ``edit_file()``,
        ``reset()``, and ``restore()`` use, with ``~`` expanded. An explicit
        relative path stays relative and resolves against the working
        directory at each operation; :meth:`for_app` destinations are absolute.
        Reading it never touches the filesystem or triggers a deferred load.
        """
        return self._path

    @property
    def system_paths(self) -> tuple[Path, ...]:
        """Return the bound application's system configuration files.

        Files are listed most important first and include files that do not
        exist. The tuple is empty without a bound application. Reading it never
        touches the filesystem or triggers a deferred load.
        """
        return self._site_configs()

    def _site_configs(self) -> tuple[Path, ...]:
        """Return system configuration files, most important first."""
        return () if self._locations is None else self._locations.site_configs

    def _file_origin(self, path: Path) -> str:
        """Classify a supplied file as USR only inside the application's user config directory."""
        if self._locations is not None and path.resolve().is_relative_to(
                self._locations.user_config.parent.resolve()):
            return USR
        return SYS

    @property
    def preference(self):
        """Return source origins ordered from highest to lowest priority."""
        return self._preference

    @preference.setter
    def preference(self, value):
        """Set source precedence, appending any omitted origins after the provided ones."""
        if value is None:
            self._preference = list(ORIGINS)
        else:
            preference = list(value)
            unknown = [origin for origin in preference if origin not in ORIGINS]
            if unknown:
                raise ValueError(f"Unknown origin in preference: {unknown}. Allowed: {ORIGINS}")
            duplicates = [origin for origin in preference if preference.count(origin) > 1]
            if duplicates:
                raise ValueError(f"Duplicate origin in preference: {duplicates}")
            self._preference = preference + [origin for origin in ORIGINS if origin not in preference]

    def _origin_priority(self, origin: str) -> int:
        """Return the numeric precedence index for an origin."""
        if self._preference is None:
            self.preference = None
        if self._preference is None:
            raise RuntimeError("Preference was not initialized")
        return self._preference.index(origin)

    @staticmethod
    def _validate_key(key: str):
        """Validate nonempty segments in a scalar or dotted path."""
        validate_key(key)

    @classmethod
    def _ensure_no_key_collisions(cls, keys):
        """Reject terminal/section collisions at any depth."""
        validate_paths(keys)

    @classmethod
    def _flatten_mapping(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Flatten arbitrary-depth mappings, retaining empty terminals."""
        return flatten(data)

    @classmethod
    def _nest_mapping(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Reconstruct arbitrary-depth sections from dotted terminal paths."""
        return nest(data)

    def _set_item(self, key: str, value: Any, origin: str, *, force: bool = False):
        """Set an item if allowed by precedence, or always when forced."""
        if self._entries is None:
            self._ensure_entries()
        if self._entries is None:
            self._entries = []

        self._entries = self._merge_entries(self._entries, {key: value}, origin, force=force)

    def _path_defaults(self) -> dict[str, os.PathLike]:
        """Return declared defaults whose overrides are expanded into paths."""
        return {entry.key: entry.value for entry in self._defaults if isinstance(entry.value, os.PathLike)}

    def _persistable(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Replace flat path values with text; path-typed keys use user-directory placeholders."""
        paths = self._path_defaults()
        return {key: path_text(value, contract=key in paths) for key, value in data.items()}

    @staticmethod
    def _keyed_declarations(keyed_lists: Mapping[str, KeyedList] | None) -> dict[str, KeyedList]:
        """Validate the ``keyed_lists`` option and return it as a plain dict."""
        if keyed_lists is None:
            return {}
        if not isinstance(keyed_lists, Mapping):
            raise TypeError("keyed_lists must be a mapping of configuration keys to KeyedList, or None")
        for key, spec in keyed_lists.items():
            if not isinstance(key, str):
                raise TypeError(f"keyed_lists keys must be strings, got {key!r}")
            if not isinstance(spec, KeyedList):
                raise TypeError(f"keyed_lists[{key!r}] must be a KeyedList, got {spec!r}")
        validate_paths(keyed_lists)
        return dict(keyed_lists)

    def _check_keyed_shapes(self, incoming: Mapping[str, Any]):
        """Reject mappings for keyed lists before they flatten into sections."""
        for key in self._keyed:
            if isinstance(incoming.get(key), Mapping) or any(
                    name.startswith(f"{key}.") for name in incoming):
                raise ValueError(f"Keyed list {key} must be a list of mappings, got a mapping")

    def _default_entries(self, data: Mapping[str, Any]) -> list[Confitem]:
        """Return default-origin leaves, combining declared keyed lists."""
        flat = self._flatten_mapping(data)
        self._check_keyed_shapes(flat)
        return [Confitem._keyed(key, self._keyed[key], None,
                                Contribution(DEF, DEF, copy.deepcopy(value)), self._origin_priority)
                if key in self._keyed else Confitem(key, value, DEF)
                for key, value in flat.items()]

    def _merge_entries(self, entries: list[Confitem], data: Mapping[str, Any],
                       origin: str, *, force: bool = False, source: str | None = None) -> list[Confitem]:
        """Stage a structurally compatible overlay before publishing any leaves.

        Overrides of path-typed defaults are expanded into the default's path type.
        Keyed lists ignore ``force`` and precedence here: ``data`` replaces the
        earlier contribution of ``source`` (``default``, ``system:<path>``,
        ``user``, ``file:<path>``, ``env``, ``cli``; derived from ``origin`` when
        omitted), or is appended, and the item is recombined.

        Raises:
            ValueError: On structural conflicts or keyed-list rule violations.
        """
        source = origin if source is None else source
        incoming = self._flatten_mapping(data)
        self._check_keyed_shapes(incoming)
        paths = self._path_defaults()
        if paths:
            incoming = {key: expand_path(paths[key], value) if key in paths else value
                        for key, value in incoming.items()}
        current = {entry.key: entry for entry in entries}
        validate_merge({key: entry.value for key, entry in current.items()}, incoming)
        for key, value in incoming.items():
            previous = current.get(key)
            spec = self._keyed.get(key)
            if spec is not None:
                current[key] = Confitem._keyed(key, spec, previous,
                                               Contribution(origin, source, copy.deepcopy(value)),
                                               self._origin_priority)
            elif (previous is None or force
                    or self._origin_priority(origin) <= self._origin_priority(previous.origin)):
                current[key] = Confitem(key, value, origin)
        effective = normalize_flat({key: entry.value for key, entry in current.items()})
        return [current[key] for key in effective]
    
    def load(self, path: str | Path | None = None):
        """Load configuration values from a file as user-origin entries.

        Validate all content and keys before replacing in-memory entries.
        Failed loads preserve the previous entries; defaults supply keys not
        defined by the file. System files of a bound application and every
        source registered through ``reload_files()``, ``reload_env()``,
        ``reload_cli()``, or ``load_sources()`` are reapplied, so they persist
        across loads. Successful loading, including from an alternate
        path, satisfies deferred initialization. With ``reload=False``, later
        ordinary access keeps those entries rather than loading the destination.

        Args:
            path: Optional file path to load instead of the instance path.

        Raises:
            FileNotFoundError: If no path is available or the target file does
                not exist.
            ValueError: If the file is not valid UTF-8 (text formats), the parser
                rejects the file shape, or keys collide.
        """
        # param path allows to override the load file
        load_path = Path(path).expanduser() if path is not None else self._path
        if load_path is None:
            raise FileNotFoundError("No configuration path provided")
        if not load_path.exists():
            raise FileNotFoundError(load_path)
        data = self._parser.load(load_path)

        self._publish(self._entries_for_load(data))

    def _entries_for_load(self, data: Mapping[str, Any] | None,
                          defaults: list[Confitem] | None = None) -> _Snapshot:
        """Rebuild authoritative entries and the user layer without changing live state.

        Layers apply in order: defaults, system files (least important first),
        destination data as ``USR``, registered files, the current environment,
        and accumulated CLI values. Unusable system or registered files are
        skipped with a :class:`ConfeaseWarning`; other errors propagate. The
        user layer is the destination data alone, so shadowed values survive.
        """
        entries = list(self._defaults if defaults is None else defaults)
        for path in reversed(self._site_configs()):
            if path.exists():
                entries = self._merge_file(entries, path, self._parser, SYS, f"{SYS}:{path}")
        if data is not None:
            entries = self._merge_entries(entries, data, USR, force=True, source=USR)
        for path, parser, origin in self._overlay_files:
            entries = self._merge_file(entries, path, parser, origin, self._file_source(path))
        if self._overlay_env:
            entries = self._merge_entries(entries, self._env_data(entries), ENV, source=ENV)
        if self._overlay_cli:
            entries = self._merge_entries(entries, self._overlay_cli, CLI, source=CLI)
        return _Snapshot(entries, {} if data is None else self._flatten_mapping(data))

    def _publish(self, snapshot: _Snapshot):
        """Replace live entries and the user layer together."""
        self._entries, self._user = snapshot.entries, dict(snapshot.user)

    def _check(self, entries: list[Confitem]):
        """Run the application validator on a nested copy of ``entries``.

        ``ValueError`` and ``TypeError`` become :class:`ConfigRejected`; other
        exceptions propagate unchanged.
        """
        if self._validator is None:
            return
        snapshot = copy.deepcopy(self._nest_mapping({entry.key: entry.value for entry in entries}))
        try:
            self._validator(snapshot)
        except ConfigRejected:
            raise
        except (ValueError, TypeError) as error:
            raise ConfigRejected(str(error)) from error

    def _validated(self, snapshot: _Snapshot) -> _Snapshot:
        """Return ``snapshot`` once the application validator accepts its entries."""
        self._check(snapshot.entries)
        return snapshot

    def _staged(self, data: Mapping[str, Any] | None,
                defaults: list[Confitem] | None = None) -> _Snapshot:
        """Rebuild entries like ``_entries_for_load`` and apply the application validator."""
        return self._validated(self._entries_for_load(data, defaults))

    @staticmethod
    def _file_source(path: Path) -> str:
        """Identify a registered file's keyed-list contribution."""
        return f"file:{path.resolve()}"

    def _merge_file(self, entries: list[Confitem], path: Path, parser: type[Parser],
                    origin: str, source: str) -> list[Confitem]:
        """Merge a layered file, or warn and keep ``entries`` when it is unusable."""
        try:
            return self._merge_entries(entries, parser.load(path), origin, source=source)
        except (OSError, *VALIDATION_ERRORS) as error:
            warnings.warn(f"Skipping configuration file {path}: {error}", ConfeaseWarning, stacklevel=2)
            return entries

    @staticmethod
    def _env_data(entries: list[Confitem]) -> dict[str, Any]:
        """Read environment variables named after known keys as YAML values."""
        return {key: _yaml_load(os.environ[key], strict=False)
                for key in {entry.key for entry in entries} if key in os.environ}

    def _initialize_entries(self):
        """Initialize defaults, system files, and registered sources without persisting."""
        self._publish(self._entries_for_load(None))

    def _ensure_entries(self):
        """Initialize ordinary use from the destination or memory-only defaults."""
        if self._entries is None:
            if self._path is not None and self._path.exists():
                self.load()
            else:
                self._initialize_entries()
    
    def _data_for_save(self, user_only: bool = True) -> dict[str, Any]:
        """Return the nested user layer, or all effective entries, for persistence."""
        if user_only:
            return self._nest_mapping(self._user or {})
        entries = self._defaults if self._entries is None else self._entries
        return self._nest_mapping(self._persistable({entry.key: entry.value for entry in entries}))

    def _backup_enabled(self, backup: bool | None) -> bool:
        """Resolve a per-operation override without changing instance policy."""
        return self._backup if backup is None else backup

    def save(self, user_only: bool = True, *, backup: bool | None = None):
        """Persist configuration to the instance path.

        Args:
            user_only: When true, write the user layer: values loaded from the
                destination plus ``set()`` assignments minus deletions, including
                values shadowed by higher-precedence origins. Values from extra
                files are never copied. When false, write all effective entries,
                including defaults and overrides from other origins.
            backup: ``None`` inherits the instance policy; a boolean overrides
                it for this save only. After candidate validation, snapshot the
                previous bytes before replacement. Backup failure aborts saving.

        Notes:
            A deferred instance initializes from its existing destination before
            saving, so unaccessed file values are retained. Initialization errors
            abort saving without changing the file or publishing partial entries.
            Runtime-only configurations created without ``path`` are a no-op
            when saved. Existing YAML, TOML, INI-family, and XML comments are
            preserved using the latest destination document. Selected in-memory
            values are authoritative; external values are not merged. Invalid
            destinations or unrepresentable values raise without replacing the
            file. Complete candidates are validated before replacement.
            A configured ``validator`` judges the entries the instance currently
            exposes, for both ``user_only`` values, before any backup or write.

        Raises:
            ConfigRejected: If the application validator rejects the entries.
                The file, backups, and in-memory entries are unchanged.
        """
        previous = self._entries
        try:
            self._ensure_entries()
            if self._path is None:
                return
            self._check(self._entries or [])
            self._path.parent.mkdir(parents=True, exist_ok=True)
            data = self._data_for_save(user_only)
            if self._backup_enabled(backup):
                self._parser.save(self._path, data, backup=True)
            else:
                self._parser.save(self._path, data)
        except Exception:
            if previous is None:
                self._entries = self._user = None
            raise

    def reset(self, *, backup: bool | None = None):
        """Restore ``items`` defaults in memory, or copy the template to disk.

        With a template, explicitly overwrite the configured path with exact
        template bytes and reload them as user-origin values. Validation or
        copy failures leave the previous file and in-memory entries unchanged.
        Without a template, reset only memory and do not write the file. Reset
        bypasses deferred destination loading, including for malformed files.
        System files and registered sources are reapplied afterwards.

        Args:
            backup: Override the instance backup policy for template restoration.
                ``None`` inherits it. Memory-only reset never creates a backup.

        Raises:
            FileNotFoundError: If template restoration lacks a target path or
                the template is missing.
            ValueError: If the template has invalid shape or keys.
            ConfigRejected: If the application validator rejects the effective
                configuration rebuilt from the template. Memory-only reset is
                never validated.
            OSError: If copying or replacing the target fails.
        """
        print("Setting default configuration...")
        if self._template is None:
            self._initialize_entries()
            return
        if self._path is None:
            raise FileNotFoundError("No configuration path provided")

        self._flatten_mapping(self._parser.load(self._template))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        draft_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                suffix=self._path.suffix, prefix=f".{self._path.name}.",
                dir=self._path.parent, delete=False,
            ) as draft_file:
                draft_path = Path(draft_file.name)
            shutil.copyfile(self._template, draft_path)
            # Validate the exact copied document before installing it.
            values = self._flatten_mapping(self._parser.load(draft_path))
            defaults = self._default_entries(values)
            snapshot = self._staged(values, defaults)
            install_draft(draft_path, self._path, backup=self._backup_enabled(backup))
        finally:
            if draft_path is not None and draft_path.exists():
                draft_path.unlink()

        self._defaults = defaults
        self._publish(snapshot)

    def restore(self, path: str | Path | None = None, *, backup: bool | None = None):
        """Restore exact backup bytes while retaining existing defaults.

        Args:
            path: Explicit source file, irrespective of filename or directory.
                When omitted, select the latest matching sibling backup by its
                embedded timestamp and collision sequence, not modification time.
            backup: Override the instance backup policy for this operation.
                ``None`` inherits it. Select and validate the source before
                backing up the destination so a subsequent restore can undo this
                one. The source backup is retained.

        Raises:
            FileNotFoundError: If no destination, source, or matching backup exists.
            ValueError: If source structure or keys conflict with retained defaults.
            ConfigRejected: If the application validator rejects the effective
                configuration rebuilt from the source; nothing is backed up or
                replaced.
            OSError: If copying, backing up, or replacing the destination fails.

        Notes:
            Validation uses the active parser. Malformed or missing destinations
            can be recovered; failures preserve the destination and live entries.
            Defaults, template, configured path, and instance policy are unchanged.
            System files and registered sources are reapplied over the restored values.
            Construct with ``autoload=False`` to recover a malformed destination
            using a fresh instance without parsing it during construction.
        """
        if self._path is None:
            raise FileNotFoundError("No configuration path provided")
        source = Path(path).expanduser() if path is not None else latest_backup(self._path)
        if not source.exists():
            raise FileNotFoundError(source)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        draft_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                suffix=self._path.suffix, prefix=f".{self._path.name}.",
                dir=self._path.parent, delete=False,
            ) as draft_file:
                draft_path = Path(draft_file.name)
            shutil.copyfile(source, draft_path)
            snapshot = self._staged(self._parser.load(draft_path))
            install_draft(draft_path, self._path, backup=self._backup_enabled(backup))
        finally:
            if draft_path is not None:
                draft_path.unlink(missing_ok=True)
        self._publish(snapshot)

    def get(self, key: str, default = None, cast = None):
        """Return a value or recursive section snapshot by path.

        Args:
            key: Scalar key, dotted nested key, or section name.
            default: Value returned when neither a leaf nor a section exists.
            cast: Optional callable used to coerce the returned value. Cast
                failures are reported and the original value is returned.

        Returns:
            The stored value, a plain dictionary snapshot for section reads, or
            ``default`` when the key is missing.
        """
        item = self.get_item(key)
        val = item.value if item is not None else self._get_section(key)
        if isinstance(val, Mapping):
            val = self._nest_mapping(self._flatten_mapping(val))
        if val is None:
            return default
        if cast:
            try:
                val = cast(val)
            except Exception as e:  # noqa: BLE001 - user-provided casts can raise arbitrary exceptions
                print(f"[!] Unable to cast '{val}' into {cast}. {e}")
        return val
    
    def get_item(self, key: str) -> Confitem | None:
        """Return the matching leaf item.

        Args:
            key: Scalar or dotted key to look up.

        Returns:
            The matching ``Confitem``, or ``None`` when no leaf exists. Section
            names do not return an item; use ``get()`` for section snapshots.
        """
        if self._entries is None:
            self._ensure_entries()
        elif self._reload:
            self.load()
        if self._entries is None:
            return None
        for entry in self._entries:
            if entry == key:
                return entry
        return None

    def element_origins(self, key: str) -> dict[str, dict[Any, str]] | None:
        """Return the origin of every field of a keyed list's effective elements.

        Args:
            key: Configuration key declared in ``keyed_lists``.

        Returns:
            Each element's key mapped to a dict from its fields to the origin
            of their effective values, in the list's order. The key field
            reports the lowest-precedence origin that declares the element.
            ``None`` when ``key`` is not a keyed list or has no value.
        """
        item = self.get_item(key)
        if item is None or item._element_origins is None:
            return None
        return {name: dict(fields) for name, fields in item._element_origins.items()}

    def get_user(self, key: str, default: Any = None) -> Any:
        """Return the user layer's value or section, as a user-only ``save()`` writes it.

        Values shadowed by other origins are returned, while values supplied
        only by defaults, system files, registered files, environment, or CLI
        are not. Keyed lists return the user's own elements without combining
        them with other origins. Loading follows the same rules as ``get()``.

        Args:
            key: Scalar key, dotted nested key, or section name.
            default: Value returned when the user layer does not define ``key``.

        Returns:
            A copy of the stored value, a plain nested dictionary snapshot for
            sections, or ``default``.
        """
        self._validate_key(key)
        if self._entries is None:
            self._ensure_entries()
        elif self._reload:
            self.load()
        user = self._user or {}
        if key in user:
            value = user[key]
        else:
            prefix = f"{key}."
            section = {name.removeprefix(prefix): value for name, value in user.items()
                       if name.startswith(prefix)}
            value = self._nest_mapping(section) if section else None
        return default if value is None else copy.deepcopy(value)

    def _get_section(self, key: str) -> dict[str, Any] | None:
        """Reconstruct descendants as a nested plain dict, or None when absent."""
        if self._entries is None:
            return None
        self._validate_key(key)
        prefix = f"{key}."
        section = {entry.key.removeprefix(prefix): entry.value for entry in self._entries if entry.key.startswith(prefix)}
        return self._nest_mapping(section) if section else None

    def set(self, key: str, value: Any):
        """Store a user-origin value.

        Args:
            key: Scalar key, dotted nested key, or section name when ``value``
                is an arbitrary-depth mapping.
            value: Python value to store. Nested dictionaries are flattened into
                dotted leaves and merged with compatible sections. Empty mappings
                can acquire descendants; assigning an empty mapping to a populated
                section preserves its descendants. Delete a path before changing
                between mapping and non-mapping structure. Other leaf type changes
                remain allowed.

        With ``reload=True``, the assignment is saved immediately; a failed
        automatic save, including an application validator rejection, restores
        the previous entries. Memory-only assignments are not validated.

        Raises:
            ValueError: If paths contain empty segments, duplicate logical keys,
                or mapping/non-mapping conflicts at any depth. Rejected mapping
                assignments leave effective entries unchanged.
            ConfigRejected: If an automatic save is rejected by the validator.
        """
        self._ensure_entries()
        entries = self._merge_entries(self._entries or [], {key: value}, USR, force=True, source=USR)
        user = self._user or {}
        incoming = self._persistable(self._flatten_mapping({key: value}))
        validate_merge(user, incoming)
        previous, previous_user = self._entries, self._user
        self._entries, self._user = entries, normalize_flat({**user, **incoming})
        if self._reload:
            try:
                self.save()
            except Exception:
                self._entries, self._user = previous, previous_user
                raise

    def delete(self, key: str) -> bool:
        """Remove an effective terminal or every descendant of a section.

        Returns true when at least one entry was removed, including null-valued
        entries, and false for a missing key. With ``reload=True``, read the
        current file first and persist through comment-preserving ``save()``.
        A failed automatic save, including an application validator rejection
        (:class:`ConfigRejected`), restores the entries before deletion.

        Deletion does not create a defaults tombstone: a later load or reset
        can supply a deleted default again. Invalid key shapes raise ValueError.
        """
        self._validate_key(key)
        if self._entries is None:
            self._ensure_entries()
        elif self._reload:
            self.load()
        previous, previous_user = self._entries or [], self._user
        def kept(name: str) -> bool:
            return name != key and not name.startswith(f"{key}.")
        remaining = [entry for entry in previous if kept(entry.key)]
        if len(remaining) == len(previous):
            return False
        self._entries = remaining
        self._user = {name: value for name, value in (previous_user or {}).items() if kept(name)}
        try:
            if self._reload:
                self.save()
        except Exception:
            self._entries, self._user = previous, previous_user
            raise
        return True

    def __getitem__(self, key: str):
        """Return ``get(key)`` so missing keys produce ``None``."""
        return self.get(key)

    def __setitem__(self, key: str, value: Any):
        """Assign through ``set(key, value)``."""
        self.set(key, value)
    
    def __str__(self):
        """Reserved for a future short printable representation."""
        # print the configuration in the console

    def to_str(self):
        """Reserved for a future detailed printable representation."""
        # print the configuration in the console
    
    def edit_file(self, *, template: str | Path | None = None, backup: bool | None = None):
        """Edit exact file text transactionally in the embedded terminal editor.

        F2 or F3 validates and accepts text; Ctrl+Q cancels, confirming discard
        if changed. Escape dismisses interactions; F1 shows help, F4 opens Find,
        and F5 opens Find/Replace. Invalid candidates stay in the same session. Only
        accepted valid text is installed, without reserialization. Cancellation
        preserves destination content and live entries, including unsaved values.

        A missing YAML target without ``template`` opens with the declared
        ``items`` defaults as commented examples, not the effective
        configuration. Accepting them unchanged creates a file with no user
        values; uncommented settings, with their parent sections, become user
        overrides. Path defaults show user-directory placeholders such as
        ``$HOME``. Defaults are displayed verbatim, so keep secrets out of
        ``items``. Constructor templates, other formats, and defaults YAML
        cannot represent keep an empty buffer. Existing files, including empty
        ones, always open with their exact contents.

        Args:
            template: Seed a missing target with this file's exact content.
                This edit-only template does not change configured defaults
                and takes precedence over generated default examples.
                Explicit acceptance creates the target even if text is unchanged.
                Existing targets ignore this argument.
            backup: ``None`` inherits the instance policy. When enabled, copy
                the existing file after acceptance and validation, immediately
                before installation. Cancellation creates no backup.

        Returns:
            The current ``Confease`` instance.

        Raises:
            FileNotFoundError: If the instance has no configured path or a
                template needed for a missing target does not exist.
            ValueError: If a needed template is invalid or line endings are mixed.
            ConfigRejected: If the application validator rejects text after an
                external editor exits, or at installation time.
            RuntimeError: If no interactive terminal is available.
            Exception: If the editor or installation fails.

        Notes:
            A configured ``validator`` runs after syntax and structure checks.
            In the embedded editor its rejection is shown in the same session as
            ``Configuration rejected: <message>`` and nothing is installed. An
            external editor that edits the destination in place has already
            written it, so a rejection keeps the previous live entries but
            leaves the rejected text on disk; drafts seeded from a template or
            generated defaults are not installed and their location is reported.

            With ``autoload=False``, a fresh instance can repair malformed text
            without ordinary destination loading. Cancellation preserves deferred
            state; successful installation satisfies initialization. System files
            and registered sources are reapplied over accepted values.
            Accepted candidates are retained with a recovery path in exception
            notes on installation failure. Missing-target installation refuses
            to overwrite a target created during editing. An explicitly assigned
            external ``TextEditor`` retains direct-file editing, pre-launch backup,
            and invalid-saved-bytes behavior, with best-effort template drafts for
            non-Vim/Neovim commands.
        """
        if self._path is None:
            raise FileNotFoundError("No configuration path provided")

        edit_path = self._path.expanduser()
        if hasattr(self.editor, "edit"):
            missing = not edit_path.exists()
            if template is not None and missing:
                source = Path(template).expanduser()
                self._entries_for_load(self._parser.load(source))
                initial = read_text(source)
            elif missing:
                initial = self._commented_defaults() or ""
            else:
                initial = read_text(edit_path)
            result = self.editor.edit(initial, title=str(edit_path),
                                      validator=text_validator(self._parser, self._staged))
            if result.outcome == "accepted":
                if result.text is None:
                    raise ValueError("Accepted editor result has no text")
                snapshot = install_text(result.text, edit_path, self._parser, self._staged,
                                        create_only=missing, backup=self._backup_enabled(backup))
                self._publish(snapshot)
            return self
        if template is not None and not edit_path.exists():
            return self._edit_missing_from_template(edit_path, Path(template).expanduser())
        if not edit_path.exists() and (generated := self._commented_defaults()) is not None:
            with tempfile.TemporaryDirectory(prefix="confease-defaults-") as directory:
                source = Path(directory, "defaults" + (self._parser.extensions[0] if self._parser.extensions
                                                       else edit_path.suffix))
                source.write_bytes(generated.encode("utf-8"))
                return self._edit_missing_from_template(edit_path, source)
        edit_path.parent.mkdir(parents=True, exist_ok=True)
        if self._backup_enabled(backup):
            create_backup(edit_path)
        self.editor.open(edit_path)
        if edit_path.exists():
            self._publish(self._staged(self._parser.load(edit_path)))
        else:
            self._initialize_entries()
        return self

    def _commented_defaults(self) -> str | None:
        """Return declared ``items`` defaults as commented YAML, if applicable."""
        if self._template is not None or not issubclass(self._parser, Yaml):
            return None
        return commented_defaults({entry.key: entry.value for entry in self._defaults})

    def _edit_missing_from_template(self, target: Path, template: Path):
        """Preload a missing file, retaining saved fallback drafts on failure."""
        # Validate before launch, without incorporating these values as defaults.
        self._entries_for_load(self._parser.load(template))
        target.parent.mkdir(parents=True, exist_ok=True)
        preload = getattr(self.editor, "_open_preloaded", None)
        if preload is not None and preload(target, template):
            if target.exists():
                self._publish(self._staged(self._parser.load(target)))
            return self

        draft: Path | None = None
        retain = False
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.",
                                             suffix=target.suffix, delete=False) as file:
                draft = Path(file.name)
            shutil.copyfile(template, draft)
            initial = self._draft_signature(draft)
            try:
                self.editor.open(draft)
            finally:
                # Preserve written work even when the editor exits unsuccessfully.
                retain = draft.exists() and self._draft_signature(draft) != initial
            if not retain:
                return self
            snapshot = self._staged(self._parser.load(draft))
            install_draft(draft, target, create_only=True)
            retain = False
            self._publish(snapshot)
        except BaseException as error:
            if retain:
                error.add_note(f"Saved editor draft retained at: {draft}")
            raise
        finally:
            if draft is not None and not retain:
                draft.unlink(missing_ok=True)
        return self

    @staticmethod
    def _draft_signature(path: Path):
        """Detect in-place and replacement saves, including unchanged bytes."""
        info = path.stat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                info.st_ctime_ns, path.read_bytes())

    
    def load_sources(self, cli: Namespace | None = None, *files, preference: list[str] | None = None):
        """Register and apply file, environment, and CLI sources.

        Sources are loaded in file, environment, then CLI order. When the same
        key appears more than once, the configured origin preference determines
        the effective value. Registered sources persist for the lifetime of the
        instance and are reapplied whenever configuration is rebuilt by
        ``load()``, automatic reload, editing, ``reset()``, or ``restore()``.

        Args:
            cli: Optional ``argparse.Namespace`` whose non-``None`` values are
                loaded with ``CLI`` origin.
            *files: Additional config files. Files inside the bound application's
                user configuration directory are ``USR`` origin; all others, and
                all files of instances without an application, are ``SYS``.
            preference: Optional source precedence override.

        Raises:
            FileNotFoundError: If any file path does not exist.
            ValueError: If a file suffix, preference, or key shape is invalid.
        """
        self._ensure_entries()
        if preference is not None:
            self.preference = preference
        self.reload_files(*files)
        self.reload_env()
        if cli:
            self.reload_cli(cli)

    def reload_files(self, *paths: str | Path) -> None:
        """Register additional config files as system or user origins.

        Files inside the bound application's user configuration directory are
        ``USR`` origin; every other file, and every file of an instance without
        an application, is ``SYS``. All files are validated before any is
        registered or applied. Registered files are read again on every rebuild;
        one that later becomes missing, unreadable, or malformed is skipped with
        a :class:`ConfeaseWarning`. Supplying a registered file again makes it
        the latest registration.

        Args:
            *paths: Config file paths. Parser selection is inferred from each
                suffix.

        Raises:
            FileNotFoundError: If a path does not exist.
            ValueError: If a suffix is unsupported or loaded keys collide.
        """
        self._ensure_entries()
        staged = self._entries or []
        registrations: list[tuple[Path, type[Parser], str]] = []
        for path in paths:
            load_path = Path(path).expanduser().absolute()
            if not load_path.exists():
                raise FileNotFoundError(load_path)

            parser = PARSER_CLASSES.get(load_path.suffix)
            if parser is None:
                raise ValueError(f"Unknown parser for '{load_path}'. Allowed: {PARSERS}")

            origin = self._file_origin(load_path)
            staged = self._merge_entries(staged, parser.load(load_path), origin,
                                         source=self._file_source(load_path))
            registrations.append((load_path, parser, origin))
        for registration in registrations:
            target = registration[0].resolve()
            self._overlay_files = [item for item in self._overlay_files
                                   if item[0].resolve() != target] + [registration]
        self._entries = staged

    def reload_cli(self, namespace: Namespace):
        """Register non-``None`` argparse namespace values as CLI-origin entries.

        Values accumulate across calls, later values winning per key, and are
        reapplied on every rebuild.

        Args:
            namespace: Parsed command-line namespace. Attribute names become
                config paths, and nested dictionaries are flattened recursively.
        """
        self._ensure_entries()
        data = self._flatten_mapping(
            {key: value for key, value in vars(namespace).items() if value is not None})
        staged = self._merge_entries(self._entries or [], data, CLI, source=CLI)
        self._overlay_cli = normalize_flat({**self._overlay_cli, **data})
        self._entries = staged

    def reload_env(self):
        """Register environment variables as an ENV-origin source.

        Only keys already present in defaults or loaded entries are considered.
        Values are parsed with ``yaml.safe_load`` so common scalar text such as
        ``true``, ``5432``, ``null``, or ``[1, 2]`` becomes the corresponding
        Python value. The environment is read again on every rebuild.
        """
        self._ensure_entries()
        entries = self._entries or []
        self._entries = self._merge_entries(entries, self._env_data(entries), ENV, source=ENV)
        self._overlay_env = True
