"""First-open commented defaults, path placeholders and expansion, and explicit nulls."""

from argparse import Namespace
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest
import yaml
from edital import EditResult

from confease import Confease
from confease.parsers import Json, Yaml
from confease.pathvars import contract_path, expand_path

HEADER = "# Built-in defaults. Uncomment settings to override them.\n"


def uncomment(text: str) -> str:
    """Uncomment every generated configuration line, keeping the header comment."""
    lines = text.splitlines(keepends=True)
    return lines[0] + "".join(line[2:] if line.startswith("# ") else line[1:] for line in lines[1:])


class Session:
    """Embedded editor stand-in recording the initial buffer."""

    def __init__(self, respond=None):
        self.respond = respond
        self.initial: str | None = None

    def __call__(self, text, *, title, validator):
        self.initial = text
        if self.respond is None:
            return EditResult("cancelled")
        accepted = self.respond(text)
        assert validator(accepted) is None
        return EditResult("accepted", accepted)


def edit(conf, monkeypatch, respond=None) -> Session:
    session = Session(respond)
    monkeypatch.setattr(conf.editor, "edit", session)
    assert conf.edit_file() is conf
    return session


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    monkeypatch.setenv("HOME", str(path))
    return path


def test_missing_yaml_shows_nested_defaults_as_comments(tmp_path, monkeypatch):
    conf = Confease(tmp_path / "settings.yaml", autoload=False,
                    items={"APP_DIR": "~/Apps", "github": {"token": None}})
    session = edit(conf, monkeypatch)
    assert session.initial == HEADER + "# APP_DIR: ~/Apps\n# github:\n#   token: null\n"


def test_uncommented_examples_reproduce_declared_values(tmp_path, monkeypatch, home):
    items = {"APP_DIR": "~/Apps", "github": {"token": None, "retries": 3}, "empty": {},
             "tags": [1, None, "x"], "note": "first\nsecond\n", "enabled": False,
             "dir": home / "Documents" / "file.yaml"}
    path = tmp_path / "settings.yaml"
    conf = Confease(path, items=items)
    session = edit(conf, monkeypatch, uncomment)
    assert all(line.startswith("#") for line in session.initial.splitlines())
    assert "# dir: $HOME/Documents/file.yaml\n" in session.initial
    reloaded = Confease(path, items=items)
    for key, value in Confease._flatten_mapping(items).items():
        item = reloaded.get_item(key)
        assert item is not None and item.origin == "user"
        assert item.value == value and type(item.value) is type(value)


def test_effective_overrides_never_appear(tmp_path, monkeypatch):
    extra = tmp_path / "extra.yaml"
    extra.write_text("APP_DIR: /system\n")
    monkeypatch.setenv("APP_DIR", "/environment")
    conf = Confease(tmp_path / "settings.yaml", items={"APP_DIR": "~/Apps", "other": 1})
    conf.reload_files(extra)
    conf.reload_env()
    conf.reload_cli(Namespace(other=2))
    conf.set("APP_DIR", "/runtime")
    session = edit(conf, monkeypatch)
    assert session.initial == HEADER + "# APP_DIR: ~/Apps\n# other: 1\n"


def test_cancellation_creates_neither_file_nor_parents(tmp_path, monkeypatch):
    path = tmp_path / "deep" / "nested" / "settings.yaml"
    conf = Confease(path, items={"key": "value"})
    previous = conf._entries
    edit(conf, monkeypatch)
    assert not (tmp_path / "deep").exists()
    assert conf._entries is previous


def test_accepting_unchanged_comments_creates_empty_user_configuration(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    conf = Confease(path, items={"key": "value", "section": {"leaf": 1}})
    session = edit(conf, monkeypatch, lambda text: text)
    assert path.read_text() == session.initial
    assert Yaml.load(path) == {}
    assert conf._user == {}
    assert conf.get("key") == "value"
    assert conf.get_item("section.leaf").origin == "default"


def test_comments_survive_later_saves(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    conf = Confease(path, items={"key": "value"})
    session = edit(conf, monkeypatch, lambda text: text)
    conf.set("added", None)
    conf.save()
    text = path.read_text()
    assert session.initial in text
    assert "added: null\n" in text
    assert Yaml.load(path) == {"added": None}


def test_uncommented_settings_override_while_other_defaults_remain(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    conf = Confease(path, items={"APP_DIR": "~/Apps", "github": {"token": None, "user": "me"}})

    def respond(text):
        return text.replace("# github:\n#   token: null", "github:\n  token: secret")

    edit(conf, monkeypatch, respond)
    assert Yaml.load(path) == {"github": {"token": "secret"}}
    assert conf.get_item("github.token").origin == "user"
    assert conf.get("github.user") == "me"
    assert conf.get_item("APP_DIR").origin == "default"


@pytest.mark.parametrize("content", [b"", b"# only\r\nkey: kept\r\n", b"key: [\n"])
def test_existing_files_open_unchanged(tmp_path, monkeypatch, content):
    path = tmp_path / "settings.yaml"
    path.write_bytes(content)
    conf = Confease(path, autoload=False, items={"key": "default"})
    session = edit(conf, monkeypatch)
    assert session.initial == content.decode()
    assert path.read_bytes() == content


def test_explicit_template_takes_precedence(tmp_path, monkeypatch):
    template = tmp_path / "template.yaml"
    template.write_text("key: template\n")
    conf = Confease(tmp_path / "settings.yaml", items={"key": "default"})
    session = Session()
    monkeypatch.setattr(conf.editor, "edit", session)
    conf.edit_file(template=template)
    assert session.initial == "key: template\n"


@pytest.mark.parametrize("options", [
    {},
    {"items": {}},
    {"items": {"key": "value"}, "parser": Json},
    {"items": {"key": object()}},
], ids=["none", "empty", "json", "unrepresentable"])
def test_other_cases_keep_empty_buffer(tmp_path, monkeypatch, options):
    session = edit(Confease(tmp_path / "settings.yaml", **options), monkeypatch)
    assert session.initial == ""


def test_constructor_template_keeps_empty_buffer(tmp_path, monkeypatch):
    template = tmp_path / "defaults.yaml"
    template.write_text("key: value\n")
    session = edit(Confease(tmp_path / "settings.yaml", template=template), monkeypatch)
    assert session.initial == ""


def test_concurrent_creation_is_not_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    conf = Confease(path, items={"key": "value"})
    previous = conf._entries

    def edit_text(text, **kwargs):
        path.write_text("key: concurrent\n")
        return EditResult("accepted", text)

    monkeypatch.setattr(conf.editor, "edit", edit_text)
    with pytest.raises(FileExistsError):
        conf.edit_file()
    assert path.read_text() == "key: concurrent\n"
    assert conf._entries is previous


class DraftEditor:
    def __init__(self, action):
        self.action = action
        self.initial: str | None = None

    def open(self, path):
        path = Path(path)
        self.initial = path.read_text()
        self.action(path)


@pytest.mark.parametrize("save", [False, True])
def test_external_editor_receives_generated_draft(tmp_path, save):
    path = tmp_path / "settings.yaml"
    conf = Confease(path, items={"key": "value"})
    conf.editor = DraftEditor(lambda draft: draft.write_text(uncomment(draft.read_text())) if save else None)
    conf.edit_file()
    assert conf.editor.initial == HEADER + "# key: value\n"
    assert path.exists() is save
    assert conf.get_item("key").origin == ("user" if save else "default")
    assert not list(tmp_path.glob(".*"))


def test_contract_posix_prefers_longest_set_variable():
    environ = {"HOME": "/home/me", "XDG_CONFIG_HOME": "/home/me/.config/", "XDG_DATA_HOME": "relative"}
    assert contract_path(PurePosixPath("/home/me/.config/app/c.yaml"), environ) == "$XDG_CONFIG_HOME/app/c.yaml"
    assert contract_path(PurePosixPath("/home/me/Documents"), environ) == "$HOME/Documents"
    assert contract_path(PurePosixPath("/home/me"), environ) == "$HOME"
    assert contract_path(PurePosixPath("/home/meow/x"), environ) == "/home/meow/x"
    assert contract_path(PurePosixPath("/x"), {"HOME": "/"}) == "/x"


def test_contract_windows_uses_percent_variables():
    environ = {"USERPROFILE": r"C:\Users\Me", "APPDATA": r"C:\Users\Me\AppData\Roaming", "HOME": r"C:\Users\Me"}
    assert contract_path(PureWindowsPath(r"C:\Users\Me\Documents\file.yaml"), environ) == r"%USERPROFILE%\Documents\file.yaml"
    assert contract_path(PureWindowsPath(r"c:\users\me\AppData\Roaming\app"), environ) == r"%APPDATA%\app"
    assert contract_path(PureWindowsPath(r"D:\data"), environ) == r"D:\data"


def test_expand_path_types_and_edge_values(home, monkeypatch):
    monkeypatch.delenv("CONFEASE_UNSET", raising=False)
    default = Path("/default")
    assert expand_path(default, "$HOME/x") == home / "x"
    assert expand_path(default, "~/x") == home / "x"
    assert expand_path(default, Path("~/y")) == home / "y"
    assert expand_path(default, "$CONFEASE_UNSET/x") == Path("$CONFEASE_UNSET/x")
    assert expand_path(PurePosixPath("/d"), "/z") == PurePosixPath("/z")
    for value in ("", None, 3):
        assert expand_path(default, value) == value


def test_path_overrides_expand_from_every_origin(tmp_path, monkeypatch, home):
    path = tmp_path / "settings.yaml"
    path.write_text("file_dir: $HOME/file\nenv_dir: /unused\nplain: $HOME/plain\nunset: null\n")
    monkeypatch.setenv("env_dir", "~/env")
    items = {"file_dir": Path("/d"), "env_dir": Path("/d"), "cli_dir": Path("/d"), "set_dir": Path("/d"),
             "unset": Path("/d"), "plain": "text"}
    conf = Confease(path, items=items)
    conf.reload_env()
    conf.reload_cli(Namespace(cli_dir="$HOME/cli"))
    conf.set("set_dir", "~/set")
    assert conf.get("file_dir") == home / "file"
    assert conf.get("env_dir") == home / "env"
    assert conf.get("cli_dir") == home / "cli"
    assert conf.get("set_dir") == home / "set"
    assert conf.get_item("unset").value is None
    assert conf.get("plain") == "$HOME/plain"


def test_saves_keep_raw_path_text_and_contract_path_values(tmp_path, home):
    path = tmp_path / "settings.yaml"
    path.write_text("dir: $HOME/raw\n")
    conf = Confease(path, items={"dir": Path("/d"), "other": Path("/o"), "free": None})
    conf.set("other", home / "Documents")
    conf.set("free", home / "free")
    conf.save()
    assert Yaml.load(path) == {"dir": "$HOME/raw", "other": "$HOME/Documents", "free": str(home / "free")}
    assert conf.get("other") == home / "Documents"

    full = tmp_path / "full.yaml"
    Confease(full, items={"dir": home / "x"}).save(user_only=False)
    assert yaml.safe_load(full.read_text()) == {"dir": "$HOME/x"}


def test_yaml_saves_write_explicit_null(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("a: 1\nb:\n")
    conf = Confease(path)
    conf.set("a", None)
    conf.set("c", None)
    conf.save()
    assert path.read_text().endswith("a: null\nb: null\nc: null\n")
