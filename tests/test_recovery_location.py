"""Accepted text that cannot be drafted beside its destination survives reboots."""

import os
import re
import stat
import sys

import pytest
from edital import EditResult

from confease import Confease

pytestmark = pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0,
                                reason="requires POSIX permissions")


def recover(conf, monkeypatch, directory):
    monkeypatch.setattr(conf.editor, "edit", lambda text, **kwargs: EditResult("accepted", "key: saved\n"))
    directory.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(PermissionError) as caught:
            conf.edit_file()
    finally:
        directory.chmod(stat.S_IRWXU)
    note = next(note for note in caught.value.__notes__ if "retained at: " in note)
    return conf._path, note.split("retained at: ", 1)[1]


@pytest.mark.parametrize("bound", [False, True])
def test_unwritable_destination_directory_uses_recovery_directory(tmp_path, monkeypatch, isolated_xdg, bound):
    if bound:
        directory = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
        directory.mkdir(parents=True)
        conf = Confease.for_app("myapp", "settings.toml")
    else:
        directory = tmp_path.joinpath("locked")
        directory.mkdir()
        conf = Confease(directory.joinpath("settings.toml"))
    target, reported = recover(conf, monkeypatch, directory)
    recovery = isolated_xdg["XDG_STATE_HOME"].joinpath("confease", "recovery")
    files = list(recovery.iterdir())
    assert [str(path) for path in files] == [reported]
    assert re.fullmatch(r"settings-\d{8}-\d{6}\.toml", files[0].name)
    assert files[0].read_text() == "key: saved\n"
    assert stat.S_IMODE(recovery.stat().st_mode) == stat.S_IRWXU
    assert not target.exists()


def test_recovery_names_do_not_collide(tmp_path, monkeypatch, isolated_xdg):
    directory = tmp_path.joinpath("locked")
    directory.mkdir()
    conf = Confease(directory.joinpath("settings.yaml"))
    first = recover(conf, monkeypatch, directory)[1]
    second = recover(conf, monkeypatch, directory)[1]
    assert first != second
    assert len(list(isolated_xdg["XDG_STATE_HOME"].joinpath("confease", "recovery").iterdir())) == 2
