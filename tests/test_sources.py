from argparse import Namespace

import pytest

from confease import CLI, DEF, ENV, SYS, USR, Confease, Confitem


def test_reload_files_infers_parser_and_marks_origins(tmp_path, isolated_xdg):
    app_dir = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    app_dir.mkdir(parents=True)
    user_path = app_dir.joinpath("extra.json")
    system_path = tmp_path.joinpath("system.yaml")
    user_path.write_text('{"USER_VALUE": "user"}')
    system_path.write_text("SYSTEM_VALUE: system\n")
    conf = Confease.for_app("myapp")

    conf.reload_files(user_path, system_path)

    assert conf.get_item("USER_VALUE") == Confitem("USER_VALUE", "user", USR)
    assert conf.get_item("SYSTEM_VALUE") == Confitem("SYSTEM_VALUE", "system", SYS)


def test_reload_files_respects_default_user_over_system_preference(tmp_path, isolated_xdg):
    app_dir = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    app_dir.mkdir(parents=True)
    system_path = tmp_path.joinpath("system.yaml")
    user_path = app_dir.joinpath("extra.yaml")
    system_path.write_text("KEY: system\n")
    user_path.write_text("KEY: user\n")
    conf = Confease.for_app("myapp")

    conf.reload_files(user_path, system_path)

    assert conf.get_item("KEY") == Confitem("KEY", "user", USR)


def test_reload_files_raises_for_missing_and_unsupported_files(tmp_path):
    conf = Confease()

    with pytest.raises(FileNotFoundError):
        conf.reload_files(tmp_path / "missing.yaml")

    path = tmp_path / "conf.txt"
    path.write_text("KEY=value\n")
    with pytest.raises(ValueError, match="Unknown parser"):
        conf.reload_files(path)


def test_reload_env_loads_known_keys_only_and_parses_yaml_values(monkeypatch):
    monkeypatch.setenv("PORT", "5432")
    monkeypatch.setenv("ENABLED", "true")
    monkeypatch.setenv("UNKNOWN", "ignored")
    conf = Confease(items={"PORT": 1, "ENABLED": False})

    conf.reload_env()

    assert conf.get_item("PORT") == Confitem("PORT", 5432, ENV)
    assert conf.get_item("ENABLED") == Confitem("ENABLED", True, ENV)
    assert conf.get("UNKNOWN") is None


def test_reload_cli_skips_none_values_and_flattens_nested_values():
    conf = Confease(items={"OPTION": "default"})

    conf.reload_cli(Namespace(OPTION=None, OTHER="cli", database={"host": "localhost"}))

    assert conf.get_item("OPTION") == Confitem("OPTION", "default", DEF)
    assert conf.get_item("OTHER") == Confitem("OTHER", "cli", CLI)
    assert conf.get_item("database.host") == Confitem("database.host", "localhost", CLI)


def test_load_sources_accepts_readme_style_paths_and_cli_wins_by_default(tmp_path):
    path = tmp_path / "conf.yaml"
    path.write_text("KEY: file\n")
    conf = Confease(items={"KEY": "default"})

    conf.load_sources(Namespace(KEY="cli"), path)

    assert conf.get_item("KEY") == Confitem("KEY", "cli", CLI)


def test_load_sources_custom_preference_can_make_env_win(monkeypatch):
    monkeypatch.setenv("KEY", "env")
    conf = Confease(items={"KEY": "default"})

    conf.load_sources(Namespace(KEY="cli"), preference=[ENV, CLI, DEF])

    assert conf.get_item("KEY") == Confitem("KEY", "env", ENV)


def test_load_sources_keeps_existing_preference_when_not_overridden(monkeypatch):
    monkeypatch.setenv("KEY", "env")
    conf = Confease(items={"KEY": "default"}, preference=[DEF, CLI, ENV])

    conf.load_sources(Namespace(KEY="cli"))

    assert conf.preference == [DEF, CLI, ENV, USR, SYS]
    assert conf.get_item("KEY") == Confitem("KEY", "default", DEF)


def test_load_sources_applies_default_precedence_across_all_origins(tmp_path, monkeypatch):
    monkeypatch.setenv("KEY", "env")
    system_path = tmp_path / "system.yaml"
    user_path = tmp_path / "conf.yaml"
    system_path.write_text("KEY: system\n")
    user_path.write_text("KEY: user\n")
    conf = Confease(items={"KEY": "default"})

    conf.load_sources(Namespace(KEY="cli"), system_path, user_path)

    assert conf.get_item("KEY") == Confitem("KEY", "cli", CLI)


def test_reload_files_raises_when_source_keys_collide_with_existing_sections(tmp_path):
    path = tmp_path / "conf.yaml"
    path.write_text("database: sqlite\n")
    conf = Confease(items={"database": {"host": "localhost"}})

    with pytest.raises(ValueError, match="collides"):
        conf.reload_files(path)


def test_indexed_access_uses_reload_enabled_file_reads(tmp_path):
    path = tmp_path / "conf.yaml"
    path.write_text("KEY: initial\n")
    conf = Confease(path, reload=True)

    path.write_text("KEY: updated\n")

    assert conf["KEY"] == "updated"
