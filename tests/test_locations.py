import os
import sys
from pathlib import Path

import pytest
from platformdirs.unix import Unix
from platformdirs.windows import Windows

from confease.locations import _backend_class, app_locations, recovery_dir


@pytest.fixture
def xdg(tmp_path, monkeypatch):
    if sys.platform == "win32":
        pytest.skip("XDG resolution applies to non-Windows systems")
    home = tmp_path.joinpath("home")
    monkeypatch.setenv("HOME", str(home))
    for name in ("XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", "XDG_STATE_HOME"):
        monkeypatch.delenv(name, raising=False)
    return home


def test_default_xdg_locations(xdg):
    locations = app_locations("myapp")
    assert locations.app == "myapp"
    assert locations.user_config == xdg.joinpath(".config", "myapp", "config.yaml")
    assert locations.site_configs == (Path("/etc/xdg").joinpath("myapp", "config.yaml"),)
    assert recovery_dir() == xdg.joinpath(".local", "state", "confease", "recovery")


def test_xdg_overrides_and_site_order(xdg, tmp_path, monkeypatch):
    config_home = tmp_path.joinpath("config-home")
    first, second = tmp_path.joinpath("a"), tmp_path.joinpath("b")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("XDG_CONFIG_DIRS", os.pathsep.join([str(first), str(second)]))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path.joinpath("state")))
    locations = app_locations("myapp", "settings.toml")
    assert locations.user_config == config_home.joinpath("myapp", "settings.toml")
    assert locations.site_configs == (first.joinpath("myapp", "settings.toml"),
                                      second.joinpath("myapp", "settings.toml"))
    assert recovery_dir() == tmp_path.joinpath("state", "confease", "recovery")


def test_resolution_does_not_touch_filesystem(xdg):
    app_locations("myapp")
    recovery_dir()
    assert not xdg.exists()


@pytest.mark.parametrize("app", ["", " ", ".", "..", "my/app", "my\\app"])
def test_invalid_application_names(xdg, app):
    with pytest.raises(ValueError, match="application name"):
        app_locations(app)


@pytest.mark.parametrize("filename", ["", "..", "conf/settings.yaml", "conf\\settings.yaml"])
def test_invalid_file_names(xdg, filename):
    with pytest.raises(ValueError, match="configuration file name"):
        app_locations("myapp", filename)


@pytest.mark.parametrize(("platform", "backend"), [("win32", Windows), ("darwin", Unix), ("linux", Unix)])
def test_backend_selection(monkeypatch, platform, backend):
    monkeypatch.setattr(sys, "platform", platform)
    assert _backend_class() is backend


def test_backend_omits_author_level_and_lists_all_sites(monkeypatch):
    calls = []

    class Recorder(Unix):
        def __init__(self, *args, **kwargs):
            calls.append((args, kwargs))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("confease.locations._backend_class", lambda: Recorder)
    app_locations("myapp")
    assert calls == [(("myapp",), {"appauthor": False, "multipath": True})]
