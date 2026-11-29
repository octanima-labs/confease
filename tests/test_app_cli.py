"""Application-bound CLI targets and location listing."""

import pytest
from edital import EditResult

from confease import Toml, Yaml
from confease.cli import main


@pytest.fixture
def editor(monkeypatch):
    calls = []

    def edit(self, text, *, title, validator):
        calls.append(title)
        assert validator(text) is None
        return EditResult("accepted", text)

    monkeypatch.setattr("confease.cli.TuiEditor.edit", edit)
    return calls


@pytest.fixture
def app_dir(isolated_xdg):
    return isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")


def test_init_application_configuration_creates_directory(app_dir, editor):
    assert main(["init", "--app", "myapp", "-i", "debug=true"]) == 0
    target = app_dir.joinpath("config.yaml")
    assert editor == [str(target)]
    assert Yaml.load(target) == {"debug": True}


def test_application_file_selects_format(app_dir, editor):
    assert main(["init", "--app", "myapp", "--file", "settings.toml", "-i", "port=1"]) == 0
    assert Toml.load(app_dir.joinpath("settings.toml")) == {"port": 1}


def test_edit_missing_application_configuration(app_dir, editor, capsys):
    assert main(["edit", "--app", "myapp"]) == 1
    assert str(app_dir.joinpath("config.yaml")) in capsys.readouterr().err
    assert not app_dir.exists()
    assert editor == []


def test_application_shorthand_matches_explicit_edit(app_dir, editor):
    app_dir.mkdir(parents=True)
    target = app_dir.joinpath("config.yaml")
    target.write_text("# keep\ndebug: false\n")
    assert main(["--app", "myapp", "-u", "debug=true"]) == 0
    assert "# keep\n" in target.read_text()
    assert Yaml.load(target) == {"debug": True}
    assert main(["edit", "--app", "myapp", "-u", "debug=false"]) == 0
    assert Yaml.load(target) == {"debug": False}
    assert editor == []


def test_restore_application_configuration(app_dir, editor):
    app_dir.mkdir(parents=True)
    target = app_dir.joinpath("config.yaml")
    target.write_text("key: current\n")
    source = app_dir.joinpath("history.yaml")
    source.write_text("key: old\n")
    assert main(["restore", "--app", "myapp", "--from", str(source)]) == 0
    assert target.read_text() == "key: old\n"


def test_cli_never_modifies_system_files(isolated_xdg, app_dir, editor):
    site = isolated_xdg["XDG_CONFIG_DIRS"].joinpath("myapp", "config.yaml")
    site.parent.mkdir(parents=True)
    site.write_text("key: system\n")
    app_dir.mkdir(parents=True)
    app_dir.joinpath("config.yaml").write_text("key: user\n")
    assert main(["--app", "myapp", "-u", "key=new", "-b"]) == 0
    assert main(["--app", "myapp"]) == 0
    assert site.read_text() == "key: system\n"
    assert list(site.parent.iterdir()) == [site]


@pytest.mark.parametrize("args", [
    ["edit", "settings.yaml", "--app", "myapp"],
    ["edit"],
    ["edit", "settings.yaml", "--file", "other.yaml"],
    ["init", "--app", "my/app"],
    ["--app", "myapp", "settings.yaml"],
])
def test_conflicting_targets(tmp_path, monkeypatch, app_dir, editor, capsys, args):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    assert "error:" in capsys.readouterr().err
    assert not any(path.is_file() for path in tmp_path.rglob("*"))
    assert editor == []


def test_paths_command_name_is_disambiguated(tmp_path, monkeypatch, editor):
    monkeypatch.chdir(tmp_path)
    tmp_path.joinpath("paths").write_text("key: 1\n")
    assert main(["./paths", "-f", "yaml", "-u", "key=2"]) == 0
    assert Yaml.load(tmp_path.joinpath("paths")) == {"key": 2}


def test_inspect_locations(isolated_xdg, app_dir, capsys):
    assert main(["paths", "--app", "myapp"]) == 0
    lines = [line.split("\t") for line in capsys.readouterr().out.splitlines()]
    assert lines == [
        ["user", "missing", str(app_dir.joinpath("config.yaml"))],
        ["system", "missing", str(isolated_xdg["XDG_CONFIG_DIRS"].joinpath("myapp", "config.yaml"))],
        ["recovery", "missing", str(isolated_xdg["XDG_STATE_HOME"].joinpath("confease", "recovery"))],
    ]
    assert not app_dir.exists()


def test_paths_reports_existing_files_and_custom_name(app_dir, capsys):
    app_dir.mkdir(parents=True)
    app_dir.joinpath("settings.toml").write_text("")
    assert main(["paths", "--app", "myapp", "--file", "settings.toml"]) == 0
    first = capsys.readouterr().out.splitlines()[0].split("\t")
    assert first == ["user", "exists", str(app_dir.joinpath("settings.toml"))]


def test_paths_requires_an_application(capsys):
    with pytest.raises(SystemExit) as error:
        main(["paths"])
    assert error.value.code != 0
    assert "--app" in capsys.readouterr().err
