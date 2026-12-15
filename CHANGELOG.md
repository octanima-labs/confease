# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [8.1.1] - 2026-12-15

### Changed

- YAML files, YAML-typed INI, CSV, and XML values, environment variables, and `confease` assignments are parsed with PyYAML's libyaml C parser when PyYAML provides it, about 6 to 10 times faster on typical configuration files. Values, duplicate-key errors, and syntax-error messages (including the source excerpt) are unchanged; without libyaml, Confease uses the pure-Python parser as before.

## [8.1.0] - 2026-12-12

### Added

- Keyword-only `keyed_lists` option for `Confease(...)` and `Confease.for_app()`, with the exported `KeyedList(key, fixed=())` declaration. A declared list combines the elements of every origin (defaults, system files, user values, registered files, environment, and CLI), matched by the key field, instead of the highest origin replacing it: elements keep the position of the lowest origin that declares them, and higher origins replace only the fields they define. Fixed fields, such as a path, cannot be changed by higher origins. Invalid values (not a list of mappings, a missing or repeated key, a changed fixed field) raise `ValueError` with the key, element, field, and origins, and system or registered files are skipped with a `ConfeaseWarning`. User-only saves write only the user's own elements; the validator and full saves see the combined list. Undeclared lists keep being replaced whole.
- `Confease.element_origins(key)` reports the origin of every field of a keyed list's elements.
- `Confease.get_user(key, default=None)` reads the user layer for any key or section: what a user-only `save()` writes, including values shadowed by other origins.

## [8.0.0] - 2026-12-08

### Added

- Read-only `Confease.path` and `Confease.system_paths` report the destination file (`None` for runtime-only configuration) and a bound application's system configuration files, most important first. Reading them never touches the filesystem or triggers a deferred load, so applications no longer need `confease.locations`, which is internal.

### Fixed

- YAML, JSON, TOML, INI-family, and CSV files are read as UTF-8 on every platform, whatever the system locale. On Windows, a file starting with a UTF-8 byte order mark (as written by PowerShell 5 `Set-Content -Encoding utf8`) no longer loses its first key, UTF-8 files with non-ASCII text (`José`) no longer load garbled, and saving such values no longer fails with "Values cannot be faithfully represented".
- Saves keep the byte order mark of a destination that starts with one; new files are still written without one.

### Breaking Changes

- Windows only: a configuration file saved in a legacy code page (such as cp1252) with non-ASCII text, which loaded until now, fails with `ValueError: Configuration file is not valid UTF-8: PATH (byte N); save it as UTF-8`, and a system or registered file like that is skipped with a `ConfeaseWarning`. Re-save it as UTF-8. ASCII-only files are unaffected. XML keeps following its encoding declaration.

## [7.1.0] - 2026-12-06

### Added

- Keyword-only `validator` option for `Confease(...)` and `Confease.for_app()`. The callable receives a nested copy of the effective configuration (defaults, system files, candidate user values, registered files, environment, and CLI) and rejects by raising `ValueError` or `TypeError`. It runs before `save()`, `restore()`, template `reset()`, automatic saves, and `edit_file()` installation; the embedded editor shows rejections in the same session. Loading and source registration are not validated.
- `ConfigRejected`, a `ValueError` subclass raised for validator rejections, with the original exception as its cause.

### Fixed

- `set()` with `reload=True` restores the previous entries when its automatic save fails, matching `delete()`.

## [7.0.0] - 2026-11-29

### Added

- `Confease.for_app(app, filename="config.yaml", **options)` binds configuration to platform locations: the user file (`~/.config/<app>` or `$XDG_CONFIG_HOME` on Linux and macOS, platformdirs' native directory on Windows) is the editable destination, and the same file in every system directory (`$XDG_CONFIG_DIRS`, `/etc/xdg`) loads as read-only `SYS` values. `Confease.app` reports the bound name.
- CLI `--app APP [--file NAME]` targets for `init`, `edit`, `restore`, and the edit shorthand, plus `confease paths --app APP` to list user, system, and recovery locations.
- `ConfeaseWarning`, emitted when a malformed or unreadable system file, or a registered extra file that later became unusable, is skipped.
- Runtime dependency on `platformdirs`.
- `Confease.edit_file()` opens a missing YAML destination with the declared `items` defaults as commented examples instead of an empty buffer. Uncommented settings become user overrides; accepting the buffer unchanged creates a file with no user values. Explicit edit templates take precedence; constructor templates, other formats, and defaults that YAML cannot represent keep the empty buffer. Applies to embedded and external editors.
- Path defaults: overrides of `os.PathLike` defaults are expanded with `expandvars` and `expanduser` into the default's path type. Path values written by Confease use placeholders for user-specific prefixes (`$XDG_*_HOME` and `$HOME`; `%APPDATA%`, `%LOCALAPPDATA%`, and `%USERPROFILE%` on Windows).

### Fixed

- Sources registered through `reload_files()`, `reload_env()`, `reload_cli()`, or `load_sources()` persist across `load()`, automatic reload, editing, `reset()`, and `restore()` instead of vanishing on the next rebuild. Registered files and the environment are read again on each rebuild.
- `set()` with a path value followed by `save()`, and `save(user_only=False)` with path defaults, no longer fail with `RepresenterError`; path values are written as text.
- YAML saves write `None` as explicit `null` instead of an empty value.
- Accepted editor text that cannot be drafted beside its destination is retained in Confease's private state directory (`~/.local/state/confease/recovery` on Linux and macOS) instead of the system temporary directory, so it survives reboots.

### Breaking Changes

- Default precedence is now `CLI > ENV > USR > SYS > DEF`: user configuration overrides system configuration. Pass `preference=[CLI, ENV, SYS, USR, DEF]` to restore the former order.
- Extra files are `USR` only inside the bound application's user configuration directory; every other file, and every file when no application is bound, is `SYS`. Location under the home directory no longer decides origin.
- A user-only `save()` writes the user layer (destination values plus `set()` minus `delete()`). Destination values overridden by CLI, environment, or system values are kept with their comments instead of being removed, and values from `USR` extra files are no longer copied into the destination. Use `delete()` or `save(user_only=False)` for the former effects.
- Registered sources no longer disappear on `load()`; construct a new instance to start without them.
- Overrides of `os.PathLike` defaults now return paths with variables and `~` expanded, instead of the raw `str`. Consumers applying string operations to them must convert with `str()`.
- YAML saves normalize `None` values to `null`, including existing empty or `~` values. Earlier versions normalized them to an empty value.

## [6.0.1] - 2026-11-09

### Changed

- Upgrade the embedded editor dependency to Edital 0.3.0 and allow compatible releases below 1.0.

## [6.0.0] - 2026-10-11

### Fixed

- Allow empty mapping defaults and existing empty sections to acquire descendants through dotted or mapping assignments and file, CLI, and known-key environment overlays, preserving per-leaf origins, reset defaults, and user-only persistence.
- Accept compatible empty parent declarations alongside descendant paths in either order across built-in parser inputs and scripted CLI assignments. Empty mappings merge into populated sections without clearing or hiding descendants.

### Changed

- Validate complete mapping assignments and individual source overlays before publishing changes, preserving prior effective values and origins when structural conflicts are rejected.

### Breaking Changes

- Reject changes between mapping and non-mapping structure, including replacing an empty mapping with a scalar or the reverse, with `ValueError`. Delete the path before redefining its structure. Ordinary non-mapping leaf type changes remain supported.

## [5.0.0] - 2026-10-10

### Added

- Support arbitrary-depth configuration mappings and dotted paths across defaults, assignments, source overlays, recursive section snapshots, and subtree deletion while retaining per-leaf source origins and precedence.
- Preserve empty mappings as present configuration values with origins, including during origin-filtered saves and round trips through every built-in format. Lists containing mappings remain whole values without indexed configuration paths.
- Support reversible deep hierarchy using native YAML, JSON, and TOML mappings, recursive XML sections, dotted INI-family section names, and full dotted CSV row keys.

### Changed

- Extend comment-preserving writes to deep configuration paths and mixed dotted/native document layouts, retaining annotations on surviving leaves, sections, and siblings during updates and deletion.
- Keep type-sensitive candidate validation and explicit failures for values unsupported by the destination format, including TOML nulls, without silently stringifying values or introducing marker encodings.

### Breaking Changes

- All built-in parser loaders now return canonical nested mappings, interpreting dots in configuration keys as path separators. Direct `Csv.load()` callers must replace flat access such as `data["database.host"]` with `data["database"]["host"]`; dotted lookups through `Confease` remain supported.
- Reject duplicate logical paths and scalar/section conflicts at any depth instead of silently overwriting values. Remove duplicate definitions or conflicting ancestors before loading affected files; empty path segments remain invalid.

## [4.0.0] - 2026-10-10

### Added

- Add keyword-only `Confease(..., autoload=False)` for deferred destination loading. First ordinary reads, mutations, saves, and source overlays initialize existing file values before use; failed loads preserve uninitialized state for retry. Default construction remains eager, and deferred loading interoperates with `reload=True`.
- Support public fresh-instance repair, template reset, and backup restore over malformed destinations without an initial parse. Successful recovery initializes entries; cancelled editing and failed recovery preserve deferred state. Configuration defaults named `autoload` use `items` independently of the loading option.

### Changed

- Use destination-bound deferred construction in CLI restore instead of private path mutation, removing its runtime-only diagnostic.

### Breaking Changes

- Replace arbitrary `Confease` constructor keyword defaults with `items: dict | None = None`. Migrate `Confease(DEBUG=False)` to `Confease(items={"DEBUG": False})`. Configuration keys can now use any constructor option name without collisions; non-dictionary, non-`None` items raise `TypeError`.
- Rename constructor `__backup__` to `backup`, without a legacy alias. Migrate `Confease(__backup__=True, backup="daily")` to `Confease(backup=True, items={"backup": "daily"})`. Templates remain incompatible with nonempty defaults, but accept omitted, `None`, or empty `items`.

## [3.0.0] - 2026-10-10

### Added

- Add `Confease.edit_file(template=PATH)` and `confease init PATH --template PATH` to preload exact template text for missing destinations without changing configured defaults. Explicit acceptance creates the target even when the template is unchanged.
- Provide embedded terminal editing through Edital 0.2.0, including contextual help, literal and regular-expression find/replace, and undoable replacements.
- Retain accepted text in a recovery file when backup or installation fails, reporting its path through CLI diagnostics or exception notes.

### Changed

- Validate interactive edits in the same session, keeping invalid candidates available for correction without changing destination content or live configuration entries.
- Install accepted text without reserialization, preserving comments, formatting, uniform LF/CRLF line endings, and final-newline presence. Cancelled sessions preserve existing files and unsaved in-memory values, and leave missing destinations absent.
- Refuse to overwrite a destination created while a missing-target editing session is open.
- Install the published `edital>=0.2.0,<0.3` dependency automatically and document its current keyboard controls and configuration-editing workflows.
- Use F2 or F3 to validate and accept text, Ctrl+Q to cancel, and Escape to dismiss interactions. F4 opens Find and F5 opens Find/Replace.

### Breaking Changes

- Interactive CLI editing and `Confease.edit_file()` now default to an embedded transactional editor requiring interactive terminal input and output, rather than external-editor discovery. Library callers can assign `conf.editor = TextEditor(...)` to retain external direct-file editing; scripted CLI updates and deletions remain noninteractive.
- Default manual-edit backups now occur after explicit acceptance and validation, immediately before installation. Cancellation and rejected candidates create no backup. Explicitly selected external editors retain pre-launch backups and their existing invalid-save behavior.

## [2.0.0] - 2026-10-07

### Added

- Add the `confease init` and `confease edit` commands, with format inference, typed assignments, leaf and section deletion, and `confease PATH` edit shorthand.
- Support interactive CLI repair through retained drafts that reopen for correction and install exact bytes only after validation.
- Add `Confease.delete()` for removing leaves or sections, with automatic persistence when `reload=True`.
- Add opt-in exact-byte backups through the `__backup__` constructor policy, per-operation `backup=` overrides, and CLI `-b|--backup` flags. Timestamped sibling backups use numeric suffixes to avoid collisions.
- Add `Confease.restore()` and `confease restore PATH [--from BACKUP]` for explicit or latest-backup recovery, including malformed or missing destinations. Backed-up restores allow consecutive restores to toggle between versions.

### Changed

- Preserve comments during structured YAML, TOML, INI-family, and XML writes, retaining the destination's latest annotations and unaffected presentation where supported.
- Validate complete serialized candidates before replacing destination files, rejecting unrepresentable values without partial writes.
- Leave missing files absent until the editor saves them; `TextEditor.open()` no longer pre-creates its target.

### Fixed

- Load configured templates as memory-only default-origin values and separate lazy initialization from explicit reset.
- Complete template-backed `reset()` with validated exact-content restoration, preserving template comments and formatting.
- Validate complete configuration content before replacing in-memory entries, preserving prior state when loading fails.

### Breaking Changes

- Remove `user_only` from `Confease.edit_file()`; migrate calls to `edit_file()`. The API now opens the real configured path without serialization, preserving comments and formatting. `save(user_only=...)` remains supported.
- Invalid manually saved edits now remain on disk and raise validation errors while preserving previous in-memory entries. Correct and save the file before reloading, or use interactive CLI repair.
- Structured saves now reject invalid existing configuration files instead of overwriting them. Repair the destination before saving, or use `confease edit PATH` to repair it interactively.
- Reserve `restore` as a CLI command. To edit a configuration file named `restore`, use `confease ./restore` and supply `--format` when needed.

## [1.0.0] - 2026-08-13

### Added

- Add the `Confease` configuration container with defaults, user/system files, environment variables, and `argparse.Namespace` source loading.
- Add configurable source precedence with CLI, environment, system, user, and default origins.
- Add typed configuration persistence for YAML, JSON, TOML, CSV, INI-family formats, and XML.
- Add one-level nested configuration keys with dotted leaf access and section snapshots.
- Add indexed access and assignment through `conf[key]` and `conf[key] = value`.
- Add safe config-file editing through a blocking `TextEditor` and `Confease.edit_file()` draft-validation workflow.
- Add release, documentation deployment, and pre-commit automation for package maintenance.

### Changed

- Preserve original Python value types instead of stringifying `Confitem.value`.
- Store CSV and INI-family scalar values as YAML text so common Python values round-trip across flat formats.
- Keep defaults memory-only unless callers explicitly save the full effective configuration with `save(user_only=False)`.
- Treat nested-capable parsers as nested mappings while CSV persists flat dotted keys with a `key,value` header.

### Documentation

- Add practical README guidance for installation, quickstart usage, precedence, nested keys, environment variables, supported file formats, and editor workflows.
- Add Sphinx documentation with user guides, parser/file-format guidance, troubleshooting notes, and autodoc-based API reference pages.

### Tests

- Add focused coverage for core configuration behavior, parser round-tripping, source precedence, persistence, indexed access, and editor safety.
