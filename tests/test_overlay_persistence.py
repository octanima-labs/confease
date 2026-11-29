"""Registered file, environment, and CLI sources survive every rebuild."""

import warnings
from argparse import Namespace

import pytest
from edital import EditResult

from confease import CLI, ENV, SYS, USR, Confease, ConfeaseWarning, Confitem, Yaml


@pytest.fixture
def destination(tmp_path):
    path = tmp_path.joinpath("settings.yaml")
    path.write_text("port: 8080\nname: disk\n")
    return path


def test_automatic_reload_keeps_cli_values(destination):
    conf = Confease(destination, reload=True)
    conf.reload_cli(Namespace(port=9000))
    for _ in range(3):
        assert conf.get_item("port") == Confitem("port", 9000, CLI)
    destination.write_text("port: 1\nname: changed\n")
    assert conf["port"] == 9000
    assert conf["name"] == "changed"


def test_explicit_load_keeps_environment_values(destination, monkeypatch):
    monkeypatch.setenv("DEBUG", "true")
    conf = Confease(destination, items={"DEBUG": False})
    conf.reload_env()
    conf.load()
    assert conf.get_item("DEBUG") == Confitem("DEBUG", True, ENV)


def test_environment_is_read_again_on_rebuild(destination, monkeypatch):
    monkeypatch.setenv("port", "1")
    conf = Confease(destination)
    conf.reload_env()
    assert conf["port"] == 1
    monkeypatch.setenv("port", "2")
    conf.load()
    assert conf.get_item("port") == Confitem("port", 2, ENV)


def test_alternate_source_load_keeps_overlays(destination, tmp_path):
    alternate = tmp_path.joinpath("alternate.yaml")
    alternate.write_text("port: 7000\nname: alternate\n")
    conf = Confease(destination)
    conf.reload_cli(Namespace(port=9000))
    conf.load(alternate)
    assert conf["port"] == 9000
    assert conf["name"] == "alternate"


def test_extra_file_survives_restore(destination, tmp_path):
    extra = tmp_path.joinpath("extra.yaml")
    extra.write_text("extra: value\n")
    backup = tmp_path.joinpath("history.yaml")
    backup.write_text("port: 1\n")
    conf = Confease(destination)
    conf.reload_files(extra)
    conf.restore(backup)
    assert conf.get_item("extra") == Confitem("extra", "value", SYS)
    assert conf["port"] == 1


def test_overlays_survive_template_reset(destination, tmp_path):
    template = tmp_path.joinpath("template.yaml")
    template.write_text("port: 1\n")
    conf = Confease(destination, template=template)
    conf.reload_cli(Namespace(name="cli"))
    conf.reset()
    assert conf.get_item("name") == Confitem("name", "cli", CLI)
    assert conf.get_item("port") == Confitem("port", 1, USR)


def test_overlays_survive_memory_reset(destination):
    conf = Confease(destination, items={"port": 1})
    conf.reload_cli(Namespace(name="cli"))
    conf.reset()
    assert conf["name"] == "cli"


def test_overlays_survive_edit_synchronization(destination, monkeypatch):
    conf = Confease(destination)
    conf.reload_cli(Namespace(port=9000))
    monkeypatch.setattr(conf.editor, "edit",
                        lambda text, **kwargs: EditResult("accepted", "port: 1\nname: edited\n"))
    conf.edit_file()
    assert conf["port"] == 9000
    assert conf["name"] == "edited"


def test_registered_file_later_removed_warns(destination, tmp_path):
    extra = tmp_path.joinpath("extra.yaml")
    extra.write_text("extra: value\n")
    conf = Confease(destination)
    conf.reload_files(extra)
    extra.unlink()
    with pytest.warns(ConfeaseWarning, match="extra.yaml"):
        conf.load()
    assert conf["extra"] is None
    assert conf["port"] == 8080


def test_registered_file_later_malformed_warns(destination, tmp_path):
    extra = tmp_path.joinpath("extra.yaml")
    extra.write_text("extra: value\n")
    conf = Confease(destination)
    conf.reload_files(extra)
    extra.write_text("extra: [\n")
    with pytest.warns(ConfeaseWarning, match="extra.yaml"):
        conf.load()
    assert conf["extra"] is None


def test_failed_registration_is_not_referenced(destination, tmp_path):
    valid = tmp_path.joinpath("valid.yaml")
    valid.write_text("valid: 1\n")
    conf = Confease(destination)
    with pytest.raises(FileNotFoundError):
        conf.reload_files(valid, tmp_path.joinpath("missing.yaml"))
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConfeaseWarning)
        conf.load()
    assert conf["valid"] is None


def test_reregistration_makes_file_latest(destination, tmp_path):
    first, second = tmp_path.joinpath("first.yaml"), tmp_path.joinpath("second.yaml")
    first.write_text("shared: first\n")
    second.write_text("shared: second\n")
    conf = Confease(destination)
    conf.reload_files(first, second)
    assert conf["shared"] == "second"
    conf.reload_files(first)
    conf.load()
    assert conf["shared"] == "first"
    assert len(conf._overlay_files) == 2


def test_cli_namespaces_accumulate(destination):
    conf = Confease(destination)
    conf.reload_cli(Namespace(a="first-a", b="first-b"))
    conf.reload_cli(Namespace(b="second-b"))
    conf.load()
    assert conf["a"] == "first-a"
    assert conf["b"] == "second-b"


def test_overlays_excluded_from_user_only_save(destination, tmp_path, monkeypatch):
    monkeypatch.setenv("name", "env")
    extra = tmp_path.joinpath("extra.yaml")
    extra.write_text("extra: value\n")
    conf = Confease(destination)
    conf.load_sources(Namespace(port=9000), extra)
    conf.save()
    assert Yaml.load(destination) == {"port": 8080, "name": "disk"}


def test_shadowed_value_survives_save(destination):
    conf = Confease(destination)
    conf.reload_cli(Namespace(port=9000))
    conf.save()
    assert Yaml.load(destination)["port"] == 8080
    assert conf.get("port") == 9000


def test_automatic_save_keeps_shadowed_values(destination):
    conf = Confease(destination, reload=True)
    conf.reload_cli(Namespace(port=9000))
    conf["extra"] = 1
    assert Yaml.load(destination) == {"port": 8080, "name": "disk", "extra": 1}
    assert conf["port"] == 9000


def test_deleted_value_leaves_destination(destination):
    conf = Confease(destination)
    conf.reload_cli(Namespace(port=9000))
    assert conf.delete("port")
    conf.save()
    assert Yaml.load(destination) == {"name": "disk"}


def test_failed_automatic_delete_restores_user_layer(destination, monkeypatch):
    conf = Confease(destination, reload=True)

    def fail(*args, **kwargs):
        raise OSError("save failed")

    monkeypatch.setattr(conf, "save", fail)
    with pytest.raises(OSError):
        conf.delete("name")
    monkeypatch.undo()
    conf.save()
    assert Yaml.load(destination) == {"port": 8080, "name": "disk"}


def test_user_extra_file_not_copied(isolated_xdg):
    app_dir = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    app_dir.mkdir(parents=True)
    app_dir.joinpath("config.yaml").write_text("own: 1\n")
    extra = app_dir.joinpath("extra.yaml")
    extra.write_text("extra: value\n")
    conf = Confease.for_app("myapp")
    conf.reload_files(extra)
    assert conf.get_item("extra").origin == USR
    conf.save()
    assert Yaml.load(app_dir.joinpath("config.yaml")) == {"own": 1}


def test_memory_reset_clears_unsaved_assignments(destination):
    conf = Confease(destination)
    conf.set("unsaved", 1)
    conf.reset()
    conf.save()
    assert Yaml.load(destination) == {}
