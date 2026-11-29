import pytest


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path, monkeypatch):
    """Keep platform locations inside the test directory instead of the host's."""
    root = tmp_path.joinpath("xdg")
    dirs = {
        "XDG_CONFIG_HOME": root.joinpath("config"),
        "XDG_CONFIG_DIRS": root.joinpath("site"),
        "XDG_STATE_HOME": root.joinpath("state"),
    }
    for name, path in dirs.items():
        monkeypatch.setenv(name, str(path))
    return dirs
