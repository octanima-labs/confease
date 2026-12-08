"""Instances expose their destination and system configuration files read-only."""

import os
import sys
from pathlib import Path

import pytest

from confease import Confease


@pytest.fixture
def sites(monkeypatch, tmp_path):
    first, second = tmp_path.joinpath("site-a"), tmp_path.joinpath("site-b")
    monkeypatch.setenv("XDG_CONFIG_DIRS", os.pathsep.join([str(first), str(second)]))
    return first, second


def test_application_bound_locations(sites, isolated_xdg):
    conf = Confease.for_app("myapp", "config.yaml")
    assert conf.path == isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp", "config.yaml")
    assert conf.system_paths == tuple(site.joinpath("myapp", "config.yaml") for site in sites)


@pytest.mark.skipif(sys.platform == "win32", reason="XDG system directories apply to Linux and macOS")
def test_default_system_location(monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_DIRS")
    conf = Confease.for_app("confease-test-app")
    expected = Path("/etc/xdg").joinpath("confease-test-app", "config.yaml")
    assert conf.system_paths == (expected,)
    assert not expected.exists()


def test_explicit_home_path_is_expanded():
    conf = Confease("~/settings.yaml", autoload=False)
    assert conf.path == Path.home().joinpath("settings.yaml")
    assert conf.system_paths == ()


def test_relative_path_stays_relative():
    conf = Confease("settings.yaml", autoload=False)
    assert conf.path == Path("settings.yaml")
    assert not conf.path.is_absolute()


def test_runtime_only_configuration():
    conf = Confease(items={"a": 1})
    assert conf.path is None
    assert conf.system_paths == ()


def test_reading_locations_keeps_deferred_configuration_unloaded(tmp_path):
    target = tmp_path.joinpath("broken.yaml")
    target.write_text("a: [\n")
    conf = Confease(target, autoload=False)
    assert conf.path == target
    assert conf.system_paths == ()
    assert conf._entries is None


def test_locations_on_unloaded_application_configuration(sites, isolated_xdg):
    user = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    user.mkdir(parents=True)
    user.joinpath("config.yaml").write_text("a: [\n")
    conf = Confease.for_app("myapp", autoload=False)
    assert conf.path == user.joinpath("config.yaml")
    assert len(conf.system_paths) == 2
    assert conf._entries is None
    assert not sites[0].exists()


@pytest.mark.parametrize("name", ["path", "system_paths"])
def test_locations_are_read_only(tmp_path, name):
    conf = Confease(tmp_path.joinpath("conf.yaml"))
    with pytest.raises(AttributeError):
        setattr(conf, name, tmp_path.joinpath("other.yaml"))
    assert conf.path == tmp_path.joinpath("conf.yaml")
    assert conf.system_paths == ()


def test_same_named_configuration_keys(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"path": "x", "system_paths": "y"})
    assert conf["path"] == "x"
    assert conf["system_paths"] == "y"
    assert conf.path == tmp_path.joinpath("conf.yaml")
    assert conf.system_paths == ()
