"""Application-bound configuration resolves platform locations and system layers."""

import os
import stat
import sys

import pytest

from confease import SYS, USR, Confease, ConfeaseWarning, Confitem, Json, Toml, Yaml


@pytest.fixture
def dirs(isolated_xdg, monkeypatch, tmp_path):
    first, second = tmp_path.joinpath("site-a"), tmp_path.joinpath("site-b")
    monkeypatch.setenv("XDG_CONFIG_DIRS", os.pathsep.join([str(first), str(second)]))
    user = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    return user, first.joinpath("myapp"), second.joinpath("myapp")


def write(directory, text, name="config.yaml"):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory.joinpath(name)
    path.write_text(text)
    return path


def test_default_filename(dirs):
    conf = Confease.for_app("myapp")
    assert conf._path == dirs[0].joinpath("config.yaml")
    assert conf._parser is Yaml
    assert conf.app == "myapp"


def test_custom_filename_selects_parser(dirs):
    conf = Confease.for_app("myapp", "settings.toml")
    assert conf._path == dirs[0].joinpath("settings.toml")
    assert conf._parser is Toml


def test_explicit_parser_and_unknown_suffix(dirs):
    assert Confease.for_app("myapp", "settings", parser=Json)._parser is Json
    with pytest.raises(ValueError, match="Unknown parser"):
        Confease.for_app("myapp", "settings.unknown")


def test_path_option_rejected(dirs, tmp_path):
    with pytest.raises(TypeError, match="path"):
        Confease.for_app("myapp", path=tmp_path.joinpath("x.yaml"))


@pytest.mark.parametrize("app", ["", "my/app"])
def test_invalid_application_name(dirs, app):
    with pytest.raises(ValueError, match="application name"):
        Confease.for_app(app)
    assert not dirs[0].parent.exists()


def test_missing_directories_are_not_created(dirs):
    conf = Confease.for_app("myapp", items={"key": 1})
    assert conf["key"] == 1
    assert not dirs[0].exists()
    conf.save()
    assert dirs[0].joinpath("config.yaml").exists()


def test_xdg_override(dirs, isolated_xdg):
    conf = Confease.for_app("myapp")
    assert conf._path.parent.parent == isolated_xdg["XDG_CONFIG_HOME"]


@pytest.mark.skipif(sys.platform == "win32", reason="XDG applies outside Windows")
def test_macos_uses_xdg(monkeypatch, tmp_path):
    home = tmp_path.joinpath("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert Confease.for_app("myapp")._path == home.joinpath(".config", "myapp", "config.yaml")


def test_multiple_system_directories(dirs):
    _, first, second = dirs
    write(first, "port: 1\nonly_a: a\n")
    write(second, "port: 2\nonly_b: b\n")
    conf = Confease.for_app("myapp")
    assert conf.get_item("port") == Confitem("port", 1, SYS)
    assert conf["only_a"] == "a"
    assert conf["only_b"] == "b"


def test_user_overrides_system(dirs):
    user, first, _ = dirs
    write(first, "port: 80\n")
    write(user, "port: 8080\n")
    assert Confease.for_app("myapp").get_item("port") == Confitem("port", 8080, USR)


def test_system_values_without_user_file(dirs):
    user, first, _ = dirs
    write(first, "port: 80\n")
    conf = Confease.for_app("myapp")
    assert conf._entries is not None
    assert conf["port"] == 80
    assert not user.exists()


def test_deferred_construction_reads_nothing(dirs):
    _, first, _ = dirs
    write(first, "port: [\n")
    conf = Confease.for_app("myapp", autoload=False)
    assert conf._entries is None


def test_malformed_system_file(dirs):
    user, first, second = dirs
    write(first, "port: [\n")
    write(second, "port: 2\nsite: b\n")
    write(user, "own: 1\n")
    with pytest.warns(ConfeaseWarning, match="site-a"):
        conf = Confease.for_app("myapp")
    assert conf.get_item("port") == Confitem("port", 2, SYS)
    assert conf["own"] == 1


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="requires POSIX permissions")
def test_unreadable_system_file(dirs):
    _, first, second = dirs
    blocked = write(first, "port: 1\n")
    write(second, "site: b\n")
    blocked.chmod(0)
    try:
        with pytest.warns(ConfeaseWarning, match="site-a"):
            conf = Confease.for_app("myapp")
        assert conf["port"] is None
        assert conf["site"] == "b"
    finally:
        blocked.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_explicit_load_keeps_system_values(dirs):
    user, first, _ = dirs
    write(first, "site_only: 1\n")
    write(user, "own: 1\n")
    conf = Confease.for_app("myapp")
    conf.load()
    assert conf.get_item("site_only") == Confitem("site_only", 1, SYS)


def test_automatic_reload_observes_system_changes(dirs):
    user, first, _ = dirs
    site = write(first, "port: 1\n")
    write(user, "own: 1\n")
    conf = Confease.for_app("myapp", reload=True)
    assert conf["port"] == 1
    site.write_text("port: 2\n")
    assert conf["port"] == 2


def test_user_only_save_omits_system_values(dirs):
    user, first, _ = dirs
    write(first, "port: 80\n")
    conf = Confease.for_app("myapp")
    conf.set("own", 1)
    conf.save()
    assert Yaml.load(user.joinpath("config.yaml")) == {"own": 1}
    assert first.joinpath("config.yaml").read_text() == "port: 80\n"


def test_system_files_are_never_written(dirs):
    _, first, _ = dirs
    site = write(first, "port: 80\n")
    conf = Confease.for_app("myapp", backup=True)
    conf.set("port", 1)
    conf.save(user_only=False)
    conf.delete("port")
    conf.save()
    assert site.read_text() == "port: 80\n"
    assert sorted(path.name for path in first.iterdir()) == ["config.yaml"]
