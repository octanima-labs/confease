from confease import CLI, DEF, ENV, SYS, USR, Confease, Confitem


def test_default_order():
    assert Confease().preference == [CLI, ENV, USR, SYS, DEF]


def test_user_file_beats_system_file_regardless_of_loading_order(tmp_path, isolated_xdg):
    app_dir = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    app_dir.mkdir(parents=True)
    user = app_dir.joinpath("extra.yaml")
    system = tmp_path.joinpath("system.yaml")
    user.write_text("KEY: user\n")
    system.write_text("KEY: system\n")
    for order in ((user, system), (system, user)):
        conf = Confease.for_app("myapp")
        for path in order:
            conf.reload_files(path)
        assert conf.get_item("KEY") == Confitem("KEY", "user", USR)


def test_partial_custom_preference():
    assert Confease(preference=[DEF]).preference == [DEF, CLI, ENV, USR, SYS]


def test_file_inside_application_user_directory_is_user(isolated_xdg):
    app_dir = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp", "conf.d")
    app_dir.mkdir(parents=True)
    path = app_dir.joinpath("extra.yaml")
    path.write_text("KEY: value\n")
    conf = Confease.for_app("myapp")
    conf.reload_files(path)
    assert conf.get_item("KEY").origin == USR


def test_project_file_inside_home_is_system(tmp_path, monkeypatch):
    home = tmp_path.joinpath("home")
    monkeypatch.setenv("HOME", str(home))
    path = home.joinpath("projects", "demo", "app.yaml")
    path.parent.mkdir(parents=True)
    path.write_text("KEY: value\n")
    conf = Confease.for_app("myapp")
    conf.reload_files(path)
    assert conf.get_item("KEY").origin == SYS


def test_no_bound_application_classifies_home_file_as_system(tmp_path, monkeypatch):
    home = tmp_path.joinpath("home")
    monkeypatch.setenv("HOME", str(home))
    path = home.joinpath("conf.yaml")
    home.mkdir()
    path.write_text("KEY: value\n")
    conf = Confease(tmp_path.joinpath("settings.yaml"))
    assert conf.app is None
    conf.reload_files(path)
    assert conf.get_item("KEY").origin == SYS


def test_destination_outside_home_is_user(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.joinpath("home")))
    path = tmp_path.joinpath("srv", "settings.yaml")
    path.parent.mkdir()
    path.write_text("KEY: value\n")
    assert Confease(path).get_item("KEY") == Confitem("KEY", "value", USR)
