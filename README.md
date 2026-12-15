# confease

`confease` is a small Python configuration helper for applications that need predictable precedence across defaults, configuration files, environment variables, and CLI arguments.

Use it when you want one shared configuration object that can load user and system config files, accept `argparse` overrides, read typed environment values, and persist user preferences without building a full settings framework.

> Status: `confease` is an alpha prototype. The public API is intentionally small, but behavior may still change before a stable release.

## Installation

When published, install from PyPI:

```bash
pip install confease
```

For local development from this repository:

```bash
git clone https://github.com/octanima-labs/confease.git
cd confease
hatch run pytest
```

The package requires Python 3.11 or newer. The `edital` dependency provides the
Textual editor. Interactive editing needs terminal input and output; no separately
installed editor application is required. Scripted edits do not start the TUI.

Edital 0.2.0 is available on PyPI and is installed automatically as a dependency
(`edital>=0.2.0,<0.3`). Hatch uses this published dependency for local development.
For pip-based development, install Confease in editable mode:

```bash
python -m pip install -e /path/to/confease/public
```

## Quickstart

### Command line

The installed `confease` command creates, edits, and restores configuration files:

```bash
# Open a new, preloaded buffer in the embedded terminal editor
confease init settings.yaml -i debug=true -i database.port=5432

# Preload an exact template; leave the target absent if you abandon the edit
confease init settings.yaml --template defaults.yaml

# Edit or repair an existing file interactively
confease edit settings.yaml
confease settings.yaml                 # shorthand for edit

# Apply a validated batch without opening an editor
confease settings.yaml -u database.host=localhost -u retries=3
confease edit settings.yaml -d obsolete -d database.port

# Keep the original before an interactive or scripted edit
confease edit settings.yaml -b
confease settings.yaml --backup -u retries=5

# Restore the latest matching backup, or choose a source explicitly
confease restore settings.yaml
confease restore settings.yaml --from settings-20261007-143052.yaml.bkp

# Back up the current version too, so another restore can undo this restore
confease restore settings.yaml -b

# Target an application's user configuration instead of a path
confease init --app my-app -i debug=true      # ~/.config/my-app/config.yaml
confease --app my-app -u retries=3
confease edit --app my-app --file settings.toml

# List the user, system, and recovery locations in precedence order
confease paths --app my-app
```

`--app APP [--file NAME]` replaces `PATH` in `init`, `edit`, `restore`, and the
shorthand; supplying both, or `--file` without `--app`, is an argument error.
`NAME` defaults to `config.yaml` and its suffix selects the format. Accepted
`init` creates missing directories. System configuration files are never
modified. `confease paths --app APP` prints tab-separated `role`, `exists` or
`missing`, and absolute path lines without creating anything.

`-i/--item`, `-u/--update`, and `-d/--delete` are repeatable. Updates add or replace
values; the last assignment to the same leaf wins. A deletion names a leaf or an
entire section. Missing keys produce warnings and the batch continues. Supplying
any update or deletion selects noninteractive editing. A batch cannot update a
deleted leaf or a child of a deleted section, but deleting a scalar and adding a
child can convert it into a section.

`init --template PATH` is mutually exclusive with `--item`. It preloads exact
template text, using the format selected from the destination or `--format`
regardless of the template's suffix. **F2/F3 (Accept & close)** explicitly accepts the
buffer, including an unchanged template. Cancellation leaves the target absent.
Invalid templates fail before launch; invalid edits stay available for correction.

`init` refuses existing destinations, and `edit` requires an existing file. Format
selection uses `-f/--format` first, then a recognized suffix. Extensionless `init`
defaults to YAML; extensionless `edit`/`restore` and unknown suffixes require an override:

```bash
confease init settings -f toml -i debug=true
confease edit settings -f toml -u debug=false
```

Supported format names are `yaml`, `yml`, `json`, `toml`, `ini`, `cfg`, `conf`,
`config`, `xml`, and `csv`. A format override keeps the path unchanged; INI-family
suffixes use INI syntax. Use `./init`, `./edit`, `./restore`, or `./paths` to disambiguate files named after
commands, and `--` before paths starting with a dash.

Values use YAML syntax regardless of the file format:

```bash
confease settings.yaml -u enabled=true -u 'servers=[alpha, beta]'
confease settings.yaml -u 'label="true"' -u 'token=a=b=c'
```

Shell quoting differs from value quoting: `label="true"` reaches the command as
`label=true` and becomes a boolean, whereas `'label="true"'` retains the inner
quotes and becomes a string. YAML also interprets tokens such as `yes` as booleans.
Assignments split at the first `=`. Invalid keys and values that the destination
cannot represent (such as TOML `null`) are rejected before replacement.

Interactive `init` and `edit` use one embedded Textual session:

| Key | Action |
| --- | --- |
| **F1** | Show contextual keyboard help. |
| **F2 / F3** | Validate and accept the current text, then close. |
| **Ctrl-Q** | Cancel; changed text requires discard confirmation. |
| **Esc** | Dismiss help, a dialog, or search; otherwise leave the session open. |
| **F4** | Find text; Enter locates the next occurrence, wrapping to the start. |
| **F5** | Find/Replace, with replace-one and replace-all actions. |
| **Ctrl-Z / Ctrl-Y** | Undo / redo. |
| **Shift + arrows** | Select text. |
| **F7** | Select all. |

Find and Find/Replace support literal text or Python regular expressions.
Replacements are undoable and must pass configuration validation on acceptance.
Editing uses an in-memory buffer without cached or resumable drafts: accept to
install the changes, or cancel to discard them.

Validation errors appear in the same session, preserving text, cursor, and undo
history. Only accepted valid text is installed, preserving comments, formatting,
uniform LF/CRLF line endings, and final-newline presence. Mixed line endings and
bare-CR separators are rejected rather than silently normalized. Existing invalid
files can be opened for repair. Cancellation returns CLI status 130; other failures
return nonzero. The original destination stays untouched until installation.

If installation or backup fails after acceptance, the CLI reports a recovery file
containing the accepted text. When no draft can be written beside the destination,
the text goes to Confease's private state directory, which survives reboots
(`~/.local/state/confease/recovery` or `$XDG_STATE_HOME/confease/recovery` on Linux
and macOS). Confease never deletes recovery files. Interactive invocation with redirected input or
output reports a terminal error; use `--update`/`--delete` for scripted editing.

Scripted edits require a valid source document and preserve comments through
round-trip document adapters. Unaffected order and formatting are retained where
supported, but structured edits are not byte-for-byte formatting guarantees.
Deleting a key removes its attached comments; document headers and footers remain.
Validation checks file syntax, supported key structure, and representability;
application-specific rules still belong to your application.

### Python library

Create one shared configuration object near your application entry point:

```python
from argparse import ArgumentParser

from confease import Confease

parser = ArgumentParser()
parser.add_argument("--debug", dest="DEBUG", action="store_true")
parser.add_argument("--database-host", dest="database", action="store_const", const={"host": "db.internal"})
args = parser.parse_args()

conf = Confease.for_app(
    "my-app",
    items={
        "APP_DIR": "~/Apps",
        "DEBUG": False,
        "database": {"host": "localhost", "port": 5432},
    },
)

conf.load_sources(args)
```

#### Application Locations

`Confease.for_app(app, filename="config.yaml", **options)` accepts every constructor
option except `path` and resolves conventional locations:

| Platform | User file (editable destination, `USR`) | System files (read-only, `SYS`) |
| --- | --- | --- |
| Linux, macOS | `$XDG_CONFIG_HOME/<app>/<file>`, default `~/.config/<app>/<file>` | each `$XDG_CONFIG_DIRS` entry, default `/etc/xdg/<app>/<file>` |
| Windows | `%LOCALAPPDATA%\<app>\<file>` | `%PROGRAMDATA%\<app>\<file>` |

The filename suffix selects the parser unless `parser` is given. Names must be
nonempty and free of path separators. Nothing is created until the destination is
written. When several system directories define a key, the one listed first wins;
the user file overrides them all. Malformed or unreadable system files are skipped
with a `ConfeaseWarning`. System values persist across `load()` and automatic
reloads and are never saved to the user file. `conf.app` returns the bound name,
or `None` for configurations constructed from an explicit path.

Read an instance's locations instead of recomputing them:

```python
conf = Confease.for_app("myapp", autoload=False)
conf.path          # ~/.config/myapp/config.yaml (expanded), the editable destination
conf.system_paths  # (/etc/xdg/myapp/config.yaml,), most important first, existing or not
inventory = conf.path.parent.joinpath("inventory.yaml")
```

`path` is the file that `load()`, `save()`, `edit_file()`, `reset()`, and `restore()`
use, with `~` expanded. It is `None` for runtime-only configuration, and an explicit
relative path stays relative. `system_paths` is empty without a bound application.
Both are read-only and never touch the filesystem or trigger a deferred load.

Pass in-code defaults through `items`, a dictionary supporting arbitrary-depth nested
sections. Omitted `items`, `items=None`, and `items={}` provide no defaults;
other input types raise `TypeError`. Configuration keys can use any constructor
option name, including `path`, `backup`, or `items`, without changing those options.
Values retain their Python types and participate as default-origin entries.

Empty dictionaries declare sections that can be populated later, including by a
loaded user configuration:

```python
conf = Confease(items={"plugins": {}})
conf["plugins.example"] = {"enabled": True}
assert conf["plugins"] == {"example": {"enabled": True}}

conf.set("plugins", {})  # Empty merge: existing descendants are retained.
conf.reset()            # Restore the original empty default in memory.
assert conf["plugins"] == {}
```

These rules apply at every nesting depth. Empty sections retain their presence and
source origin while empty; after population, individual descendants carry their
own origins and participate in normal leaf precedence and user-only persistence.
An empty section does not block additions from a lower-priority source. Environment
overlays still look up only known keys: a mapping value at a known empty section can
populate it, but unknown dotted environment names are not discovered.

Mapping/non-mapping changes raise `ValueError`: neither `a = 2` followed by
`a.b = "hello"` nor replacing `a = {}` with `a = 2` is allowed. Ordinary leaf
type changes, such as `2` to `"hello"`, remain valid. To deliberately redefine a
section as a value (or the reverse), call `conf.delete("a")` before setting it
again. Empty mapping assignments merge rather than clear sections; use deletion
to remove their contents. A rejected mapping assignment or individual source
overlay preserves the prior effective values and origins.

#### Constructor Migration

The constructor now separates defaults from controls. Replace old calls as follows:

```python
# Before
conf = Confease("settings.yaml", __backup__=True, DEBUG=False)

# Now
conf = Confease("settings.yaml", backup=True, items={"DEBUG": False})
```

Arbitrary configuration keywords and the legacy `__backup__` option are no longer
accepted; they raise `TypeError`. The existing positional option order is retained,
with `backup` in the former `__backup__` slot and `items` appended after it.

#### Application Validator

Pass the keyword-only `validator` option (also accepted by `for_app()`) to reject
configuration your application cannot use before it is written:

```python
from confease import ConfigRejected, Confease

KNOWN = {"apt", "pip"}

def validate(effective):
    unknown = set(effective.get("PREFERENCE", [])) - KNOWN
    if unknown:
        raise ValueError(f"Invalid PREFERENCE entries: {', '.join(sorted(unknown))}")

conf = Confease.for_app("aplet", items={"PREFERENCE": ["apt"]},
                        autoload=False, validator=validate)
conf.edit_file()
```

The callable receives a plain nested `dict` copy of the effective configuration
the instance would expose after the change: defaults, system files, the candidate
user values, and every registered file, environment, and CLI source, merged with
the active precedence. Path-typed keys arrive as paths, as `conf[key]` returns them.
It rejects by raising `ValueError` or `TypeError`; Confease raises
`ConfigRejected` (a `ValueError` subclass) with the same message and the original
exception as `__cause__`. Other exceptions propagate unchanged, so application bugs
are not reported as rejections. The return value is ignored. The validator runs
only after syntax and structure checks pass, may run several times per operation,
and must be side-effect free.

| Operation | On rejection |
| --- | --- |
| `edit_file()`, embedded editor | Message shown in the same session; nothing installed |
| `edit_file()`, external `TextEditor` | `ConfigRejected` after exit; live entries kept |
| `save()` | `ConfigRejected`; file, backups, and entries unchanged |
| `restore()`, `reset()` with a template | `ConfigRejected`; file and entries unchanged |
| `set()`/`delete()` with `reload=True` | `ConfigRejected`; previous entries restored |

Construction, `load()`, automatic reads, `reload_files()`, `reload_env()`,
`reload_cli()`, `load_sources()`, memory-only `set()`/`delete()`, and `reset()`
without a template are not validated, so `autoload=False` with `edit_file()`
always opens a destination the validator would reject. `save()` judges the
entries currently in memory. The `confease` CLI never runs application validators.

Because the whole effective configuration is judged, a bad system file,
environment variable, or CLI value can make every candidate fail, and a user file
cannot override environment or CLI values. Validate your own command-line
arguments before registering them. A key named `validator` in `items` remains an
ordinary configuration key.

#### Deferred Loading And Recovery

By default, construction immediately loads an existing destination and reports
invalid content. Use the keyword-only `autoload=False` option to bind a path
without parsing it, writing files, creating directories, or taking backups:

```python
conf = Confease("settings.yaml", autoload=False, items={"retries": 3})
```

Parser, preference, defaults, and any configured template are still validated.
The first ordinary read, assignment, deletion, save, or source overlay loads the
existing destination; if it is missing, defaults initialize in memory. Source
overlays include `reload_cli()`, `reload_env()`, `reload_files()`, and
`load_sources()`. First-use loading preserves unrelated file values before a
mutation or save. Invalid content blocks that operation without changing the
file or initializing entries; retry after repairing the destination.

Recovery operations bypass ordinary first-use loading, making these public
patterns suitable for malformed destinations:

```python
# Repair exact destination text in the embedded editor
conf = Confease("settings.yaml", autoload=False, backup=True)
conf.edit_file()

# Replace the destination with exact template bytes
conf = Confease("settings.yaml", template="defaults.yaml", autoload=False)
conf.reset(backup=True)

# Recover the latest backup, or an explicit source
conf = Confease("settings.yaml", autoload=False)
conf.restore(backup=True)
# conf.restore("historical.snapshot", backup=True)
```

Cancelled transactional editing and failed recovery preserve deferred state;
a later ordinary read still tries to load the destination. Successful recovery
or explicit `load(alternate_path)` initializes entries, so later access with
`reload=False` keeps that state. Reset without a template deliberately initializes
only defaults in memory, even if the destination is malformed.

`autoload=False` also works with `reload=True`: first ordinary use initializes
once, then established automatic-read and automatic-save behavior applies.
First use of a missing destination can read defaults without creating it; later
automatic reads require the configured file to exist.

A configuration key named `autoload` remains independent of the loading option:

```python
conf = Confease(autoload=False, items={"autoload": "application-value"})
conf["autoload"]  # "application-value"
```

Migrate former keyword defaults named `autoload` to `items={"autoload": value}`.

Read values with `get()` or indexed access:

```python
conf.get("APP_DIR")          # "~/Apps"
conf["APP_DIR"]             # "~/Apps"
conf.get("MISSING")          # None
conf["MISSING"]             # None
conf.get("DEBUG", cast=bool) # False
```

Update values with `set()` or indexed assignment:

```python
conf.set("DEBUG", True)
conf["APP_DIR"] = "/srv/app"
conf.save()
```

By default, `save()` writes the user layer: values loaded from the destination,
plus `set()` assignments, minus deletions. Destination values that a CLI,
environment, or system value overrides are kept with their comments, and values
from extra files stay in their own files. Use `save(user_only=False)` when you want
to persist the full effective configuration, including defaults and overrides.

`save()` preserves comments in existing YAML, TOML, INI-family, and XML files. It
reads the destination's latest document to retain externally edited comments,
then applies the selected in-memory values. External values are not implicitly
merged. Invalid destinations or unrepresentable output cause an error without
replacing the file. JSON has no comment syntax; CSV retains its `key,value` format.
Concurrent-writer merging and locking are not provided.

## Backups And Restore

Enable backups for an instance or for a single operation:

```python
conf = Confease("settings.yaml", backup=True)
conf.set("retries", 5)
conf.save()                       # inherits the instance policy
conf.save(backup=False)           # skips the snapshot for this save only
conf.edit_file(backup=True)       # snapshots after acceptance, before installation
conf.reset(backup=True)           # snapshots when restoring a template to disk

conf.restore()                   # latest matching sibling; inherits backup=True
conf.restore("older.snapshot", backup=False)  # explicit source, any filename
```

The constructor's `backup` option controls the instance policy; a configuration
default named `backup` belongs in `items`. Backups are disabled by default.
On `save()`, `edit_file()`, `reset()`, and `restore()`, `backup=None`
inherits the instance policy; `True` or `False` overrides that operation only.
With `reload=True, backup=True`, every automatic save triggered by `set()`, indexed
assignment, or a successful `delete()` snapshots the previous file. Memory-only
operations and first writes to missing files have no previous document to back up.

The policy and a config key named `backup` can coexist:

```python
conf = Confease("settings.yaml", backup=True, items={"backup": "daily"})
conf.get("backup")               # "daily" as a default unless the file overrides it
conf.save(backup=False)           # skips a snapshot; does not change the config key
```

Snapshots copy exact bytes, preserving original comments, formatting, and even
malformed content being repaired. They live beside the destination:

```text
settings-20261007-143052.yaml.bkp
settings-20261007-143052-001.yaml.bkp   # another snapshot in the same second
settings-20261007-143052-002.yaml.bkp
```

The timestamp uses local time in `YYYYMMDD-HHMMSS` form. Increasing collision
suffixes are padded to at least three digits; existing backups are never
overwritten. For `settings`, the name is `settings-20261007-143052.bkp`; for
`app.settings.toml`, it is `app.settings-20261007-143052.toml.bkp`.

Draft-based writes validate first, then back up immediately before replacement.
Cancelled or rejected embedded editing creates no snapshot, for both CLI and API
sessions. Explicit external API editing backs up before launching its editor, so
its snapshot remains even if no changes are saved. A backup failure aborts
replacement or direct editor launch. Complete
snapshots remain available if subsequent installation fails. Backups are not
pruned automatically; manage their retention as needed.

Without a source path, `restore()` selects a backup matching the destination's
exact name and extension, ordered by embedded timestamp and numeric suffix,
not modification time. With an explicit source it accepts any filename or
directory. It validates the exact candidate with the active parser, installs
the bytes without reserialization, retains the source, and reloads restored
values as user-origin entries with existing default fallbacks. Defaults and the
configured template do not change. Missing or invalid sources raise an error;
an invalid latest backup does not silently fall back to an older one.

Restore can create a missing destination or replace malformed content. The CLI
supports recovery without loading a broken destination first and chooses the
parser from the destination or `--format`, not from the backup's `.bkp` suffix:

```bash
confease restore settings --from history.json.bkp -f json -b
```

With backups enabled, restore selects its source **before** snapshotting the
current destination. Consecutive latest-backup restores therefore toggle
between versions, including within the same second. This assumes chronological
backup timestamps; a clock rollback or future-dated imported backup can change
which file is latest. Use an explicit source for deterministic recovery in that
case. Backups do not add locking or concurrent-writer merging.

## Nested Keys

`Confease` supports arbitrary nesting depth, independently of the file format.
Internally, terminal values are stored as dotted paths with individual origins:

```python
conf.set("database", {"host": "localhost", "port": 5432})

conf.get("database.host")    # "localhost"
conf["database.host"]        # "localhost"
conf.get("database")         # {"host": "localhost", "port": 5432}
conf["database"]["host"]     # "localhost"

conf.set("database.primary", {"connection": {"host": "db.internal"}})
conf["database.primary.connection.host"]  # "db.internal"
conf["database"]["primary"]["connection"]["host"]  # "db.internal"
conf["database.primary"]    # {"connection": {"host": "db.internal"}}
```

Section access at any depth returns a plain nested snapshot dictionary. Changes
to its structure do not assign configuration values. Missing subkeys raise
`KeyError`, so write nested values through dotted keys or `set()`:

```python
conf["database.port"] = 5433
```

Mapping assignments merge compatible leaves and retain unspecified siblings.
Dots in keys always separate paths: `{"a.b": {"c": 1}}` means `a → b → c`.
Empty path segments, duplicate logical paths, and scalar/section conflicts such
as `a.b = 1` alongside `a.b.c = 2` are rejected. Literal-dot escaping is not supported.

Empty mappings are retained: `conf.set("units", {})` makes `conf["units"]` return
`{}`, distinct from an absent key, and gives that mapping a user origin. Lists
remain whole values, including lists containing mappings; there are no indexed
configuration paths such as `units.0.name`. The highest-precedence origin's list
replaces the others unless the key is declared as a [keyed list](#keyed-lists).

Delete a leaf or a section explicitly:

```python
conf.delete("database.port")  # True if present, including a null-valued leaf
conf.delete("database")       # removes all leaves in the section
conf.delete("database.primary.connection")  # removes only this deep subtree
conf.delete("absent")         # False
conf.save()
```

With `reload=True`, deletion reads the current file and saves immediately. A
failed automatic save restores the entries before deletion. Deleting an
effective default does not create a tombstone: a later `load()` or `reset()` can
provide that default again.

## Source Precedence

By default, sources are resolved in this order:

```text
CLI > ENV > USR > SYS > DEF
```

Origins mean:

- `CLI`: values from an `argparse.Namespace` passed to `load_sources()` or `reload_cli()`.
- `ENV`: known environment variables loaded by `reload_env()`.
- `USR`: the configured destination, extra files inside the bound application's
  user configuration directory, and values assigned with `set()`.
- `SYS`: system files of a bound application and every other extra file passed to
  `reload_files()` or `load_sources()`, including all extra files when no
  application is bound. Living under the home directory does not matter.
- `DEF`: defaults supplied through `items` or values read from a configured template.

Sources passed to `reload_files()`, `reload_env()`, `reload_cli()`, or
`load_sources()` stay registered for the lifetime of the instance. They are
reapplied whenever configuration is rebuilt: `load()`, automatic reload,
`edit_file()`, `reset()`, and `restore()`. Registered files and the environment are
read again on each rebuild; CLI namespaces accumulate, later values winning per
key. Supplying a file again makes it the latest registration. A registered file
that later disappears or becomes malformed is skipped with a `ConfeaseWarning`.
Escalate these warnings when partial configuration is unacceptable:

```python
import warnings
from confease import ConfeaseWarning

warnings.simplefilter("error", ConfeaseWarning)
```

Customize precedence with `preference`:

```python
conf = Confease("conf.yaml", preference=["env", "cli", "user", "default"])
conf.load_sources(args, "conf.yaml", preference=["cli", "env", "user", "default"])
```

Omitted origins are appended after the origins you provide.

## Keyed Lists

Registries such as a list of named sources can combine every origin's elements
instead of letting the highest origin replace the whole list. Declare the key
and the field that identifies each element:

```python
from confease import Confease, KeyedList

conf = Confease.for_app(
    "aplet",
    keyed_lists={"SOURCES": KeyedList("name", fixed=("path",))},
)
```

With this system file (`/etc/xdg/aplet/config.yaml`):

```yaml
SOURCES:
  - name: family
    path: /srv/family.yml
    exclude: [steam]
```

and this user file (`~/.config/aplet/config.yaml`):

```yaml
SOURCES:
  - name: family
    exclude: [docker]
  - name: alice
    path: ~/alice.yml
```

the effective list is:

```python
conf["SOURCES"]
# [{"name": "family", "path": "/srv/family.yml", "exclude": ["docker"]},
#  {"name": "alice", "path": "~/alice.yml"}]
conf.get_item("SOURCES").origin   # "user", the highest contributing origin
conf.element_origins("SOURCES")
# {"family": {"name": "system", "path": "system", "exclude": "user"},
#  "alice": {"name": "user", "path": "user"}}
conf.get_user("SOURCES")          # the user file's two elements, as written
```

Rules, applied in increasing precedence under the active `preference`:

- Elements are matched by the key field. An element keeps the position of the
  lowest origin that declares it; elements only higher origins declare follow
  in each origin's order.
- A higher element replaces the fields it defines, whole, and keeps the lower
  values of the fields it omits. It cannot remove an element or a field; use
  explicit values such as `enabled: false`.
- Fixed fields keep their first value. Repeating it is fine; a different value
  is an error naming the key, element, field, and both origins.
- Every origin's value must be a list of mappings with a unique, nonempty string
  key per element.

Invalid values raise `ValueError` from the operation that introduces them
(`load()`, `set()`, `restore()`, `reset()`, `edit_file()`), keeping the previous
configuration; the embedded editor reports them in the same session, before the
application validator runs. System and registered files that break the rules are
skipped with a `ConfeaseWarning`.

`set()` replaces only the user's elements, and a user-only `save()` writes them
exactly as assigned, never copying system elements. `save(user_only=False)`
writes the combined list. The `validator` receives the combined list.
`get_user(key)` works for any key or section and returns what a user-only save
writes, which helps when adding or removing only the user's own elements:

```python
mine = conf.get_user("SOURCES", [])
conf["SOURCES"] = [*mine, {"name": "bob", "path": "~/bob.yml"}]
conf.save()
```

## Environment Variables

`reload_env()` only imports environment variables whose keys are already known from defaults or loaded files. Values are parsed with `yaml.safe_load`, so common scalar text recovers Python types:

```bash
export DEBUG=true
export PORT=5432
```

```python
conf = Confease(items={"DEBUG": False, "PORT": 8000})
conf.reload_env()

conf["DEBUG"] # True
conf["PORT"]  # 5432
```

## File Formats

The parser is inferred from the path suffix when `parser=None` is used, or you can pass a parser class explicitly.

Supported suffixes:

- `.yaml`, `.yml`
- `.json`
- `.toml`
- `.ini`, `.cfg`, `.conf`, `.config`
- `.xml`
- `.csv`

```python
from confease import Confease, Json

yaml_conf = Confease("conf.yaml", parser=None)
json_conf = Confease("conf.json", parser=Json)
```

Every built-in parser loads a canonical nested mapping. YAML, JSON, and TOML
use native hierarchy; XML uses recursive sections. INI-family formats encode
hierarchy in dotted section names, and CSV uses full dotted row keys with the
existing `key,value` header. Loading reverses those encodings.

For example, this YAML configuration:

```yaml
key:
  one: 1
  subkey:
    two: 2
    subsubkey:
      three: 3
      subsubsubkey: hello
```

can be represented natively in TOML:

```toml
[key]
one = 1

[key.subkey]
two = 2

[key.subkey.subsubkey]
three = 3
subsubsubkey = "hello"
```

INI uses the same paths as flat section names, reconstructed by Confease on load:

```ini
[key]
one = 1

[key.subkey]
two = 2

[key.subkey.subsubkey]
three = 3
subsubsubkey = hello
```

XML uses the existing vocabulary recursively:

```xml
<config>
  <section name="key">
    <entry key="one">1</entry>
    <section name="subkey">
      <entry key="two">2</entry>
      <section name="subsubkey">
        <entry key="three">3</entry>
        <entry key="subsubsubkey">hello</entry>
      </section>
    </section>
  </section>
</config>
```

CSV stores terminal paths:

```csv
key,value
key.one,1
key.subkey.two,2
key.subkey.subsubkey.three,3
key.subkey.subsubkey.subsubsubkey,hello
```

INI-family, XML entry text, and CSV values use YAML typing to preserve numbers,
booleans, nulls, and supported lists. New empty mappings use native empty nodes
in YAML/JSON/TOML/XML and explicit `{}` values in INI options or CSV rows;
existing empty INI section headers also load as empty mappings.

Switching formats preserves structure and types within the target format's
supported value domain. TOML has no null value, and JSON does not support native
Python dates, for example. Unsupported values fail saving before replacement;
values are not silently stringified and no TOML null markers are introduced.

YAML text (YAML files, YAML-typed values, environment variables, and `confease`
assignments) is parsed with PyYAML's libyaml C parser when PyYAML provides it,
which is several times faster, and with the pure-Python parser otherwise. Results
and error messages are identical either way.

### Text Encoding

YAML, JSON, TOML, INI-family, and CSV files are read as UTF-8 on every platform,
whatever the system locale. A leading UTF-8 byte order mark is ignored on load and
kept on save; new files are written without one. Files in other encodings, such as
a Windows legacy code page with non-ASCII text, fail to load with a `ValueError`
naming the file; re-save them as UTF-8. XML follows its own encoding declaration.

### CSV Loader Migration

Direct `Csv.load()` now returns nested dictionaries rather than flat dotted keys:

```python
from confease import Csv, Ini

data = Csv.load("conf.csv")
data["key"]["subkey"]["two"]  # 2; formerly data["key.subkey.two"]
Ini.save("conf.ini", data)    # the same shared mapping works across parsers
```

`Confease["key.subkey.two"]` continues to support dotted lookup. Existing shallow
files remain readable, but older Confease versions cannot read the newly supported
deep representations. See [file-format guidance](docs/file-formats.md) for details.

## Edit Config Files

`edit_file()` preloads exact file text in the embedded editor without serializing
in-memory values. It returns the same configuration instance after acceptance or
cancellation:

```python
conf = Confease("settings.yaml", items={"retries": 3})
conf.edit_file()
```

F2 or F3 accepts validated text and installs it before updating live entries. Ctrl+Q
cancels, preserving the file and live entries, including unsaved in-memory values.
A missing file stays absent on cancellation. Parent directories are created when
needed for installation. Installation failure retains accepted text in a recovery
file and adds its path to the exception notes. Text that cannot be drafted beside
the destination is retained in Confease's durable recovery directory; run
`confease paths --app APP` to locate it.

### Preload a missing file

Pass an edit-only template to show its contents automatically when the target
does not exist:

```python
conf = Confease("settings.yaml")
conf.edit_file(template="defaults.yaml")
```

The template is validated with the active parser before launch. Existing targets
open normally and ignore the template argument. This argument does not change the
instance's configured defaults or constructor template; to use the same file for
both, pass it explicitly to both the constructor and `edit_file()`. F2 or F3 creates the
target even if the preloaded text is unchanged. Installation refuses to overwrite
a target created during editing. First creation has no previous file to back up.

### Commented defaults on first edit

Without an edit template, a missing YAML file opens with the declared `items`
defaults as commented examples, never effective environment, CLI, or runtime values:

```python
conf = Confease("settings.yaml", items={"APP_DIR": "~/Apps", "github": {"token": None}})
conf.edit_file()
```

```yaml
# Built-in defaults. Uncomment settings to override them.
# APP_DIR: ~/Apps
# github:
#   token: null
```

Uncommented settings, together with their parent sections, become user overrides.
Accepting the buffer unchanged creates a file with no user values. Existing files,
including empty ones, open unchanged. Other formats and constructor templates keep
an empty buffer. Defaults are displayed verbatim, so keep secrets out of `items`.

Path defaults (`os.PathLike` values) are shown with user-directory placeholders
such as `$HOME/Documents` or `%USERPROFILE%\Documents`. Text overrides of a path
default are expanded with `expandvars` and `expanduser` and returned as paths. See
[path defaults](docs/configuration.md#path-defaults).

### Application rules while editing

With a constructor `validator` (see [Application Validator](#application-validator)),
F2 or F3 also runs your application's check after syntax and structure
validation. A rejection appears in the same session as
`Configuration rejected: <message>`, keeping text, cursor, and undo history;
nothing is installed and no backup is taken until a corrected candidate passes.

### Edital integration

The reusable editor now lives in the independent `edital` package. Import
`edit_text`, `TuiEditor`, `EditResult`, and `Validator` directly from `edital`;
Confease no longer exports editor APIs or contains a `confease.tui_editor` module.
See Edital's documentation for standalone text editing. Confease supplies its
parser/key validator and owns installation, backups, recovery files, and live
configuration synchronization. UI imports remain lazy.

### Explicit external editors

The public external launcher remains available for library consumers:

```python
from confease import TextEditor

conf.editor = TextEditor("code")
conf.edit_file()
```

This explicitly selected path edits the real file and validates after editor exit.
Invalid saves, including those an application validator rejects, remain on disk
while previous live entries are retained; enabled
backups happen before launch. External command discovery uses `EDITOR`, then
`VISUAL`, then available fallbacks, adding wait flags for known graphical editors.
It does not configure the default TUI or the CLI.

For missing-target template preloading, Vim/Neovim use native unsaved buffers;
other external commands use seeded drafts with best-effort filesystem save
detection. A detected save is validated before create-only installation. Saving
unchanged text is reliable in the TUI but best-effort for external draft editors.
Written fallback drafts are retained on failure with recovery paths in exception
notes. The external launcher still requires its executable to be installed.

**Upgrading:** Embedded transactional editing is now the default; explicitly
assign `TextEditor(...)` to keep direct-file behavior. Default backups now happen
after acceptance, not before launch. Replace `edit_file(user_only=...)` with
`edit_file()`; `save(user_only=...)` is unchanged.

## Templates And Reset

Use a template instead of `items` defaults when defaults belong in a file:

```python
conf = Confease("conf.yaml", template="defaults.yaml")  # defaults.yaml must exist
conf.get("DEBUG")  # falls back to the template if absent from conf.yaml
conf.reset()       # explicitly overwrites conf.yaml with exact template content
```

Template values are `DEF` defaults in memory; initialization and reads do not copy them to the target. Explicit template-backed `reset()` validates the template, restores its exact bytes (including comments), and reloads the target as `USR` values. Missing or invalid templates leave the existing file and entries unchanged. Without a template, `reset()` resets `items` defaults only in memory. A template cannot be combined with nonempty `items`; omitted, `None`, or empty `items` are allowed.

See [configuration guidance](docs/configuration.md) for details.

## Documentation

- Documentation: <https://octanima-labs.github.io/confease>
- Repository: <https://github.com/octanima-labs/confease>
- Issues: <https://github.com/octanima-labs/confease/issues>

## License

MIT
