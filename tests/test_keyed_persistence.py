"""Keyed lists: saves, validation, origins, user-layer reads, and file formats."""

from argparse import Namespace

import pytest
import yaml
from edital import EditResult

from confease import SYS, USR, Confease, ConfigRejected, KeyedList

SPEC = {"SOURCES": KeyedList("name", fixed=("path",))}
FAMILY = {"name": "family", "path": "/srv/family.yml"}


@pytest.fixture
def site(isolated_xdg):
    return isolated_xdg["XDG_CONFIG_DIRS"].joinpath("aplet", "config.yaml")


@pytest.fixture
def user(isolated_xdg):
    return isolated_xdg["XDG_CONFIG_HOME"].joinpath("aplet", "config.yaml")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


# Saves


def test_user_save_keeps_file_minimal(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "family", "exclude": ["docker"]}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assigned = [{"name": "family", "exclude": ["docker"]}, {"name": "alice", "path": "~/alice.yml"}]
    conf.set("SOURCES", assigned)
    conf.save()
    assert yaml.safe_load(user.read_text()) == {"SOURCES": assigned}
    assert conf["SOURCES"] == [{**FAMILY, "exclude": ["docker"]}, {"name": "alice", "path": "~/alice.yml"}]


def test_full_save_writes_combined_list(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "family", "exclude": ["docker"]}, {"name": "alice", "path": "~/a.yml"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    conf.save(user_only=False)
    assert yaml.safe_load(user.read_text()) == {
        "SOURCES": [{**FAMILY, "exclude": ["docker"]}, {"name": "alice", "path": "~/a.yml"}]}


def test_delete_then_rebuild_restores_lower_elements(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "alice"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf.delete("SOURCES") is True
    assert conf["SOURCES"] is None
    conf.save()
    assert "SOURCES" not in (yaml.safe_load(user.read_text()) or {})
    conf.load()
    assert conf["SOURCES"] == [FAMILY]
    assert conf.get_user("SOURCES") is None


def test_rejected_automatic_save_restores_combined_value(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "family", "exclude": ["docker"]}]})

    def no_alice(effective):
        if any(element["name"] == "alice" for element in effective.get("SOURCES", [])):
            raise ValueError("alice is not allowed")

    conf = Confease.for_app("aplet", reload=True, keyed_lists=SPEC, validator=no_alice)
    before = user.read_bytes()
    previous = conf["SOURCES"]
    with pytest.raises(ConfigRejected, match="alice"):
        conf.set("SOURCES", [{"name": "family", "exclude": ["docker"]}, {"name": "alice"}])
    assert conf["SOURCES"] == previous == [{**FAMILY, "exclude": ["docker"]}]
    assert conf.get_user("SOURCES") == [{"name": "family", "exclude": ["docker"]}]
    assert user.read_bytes() == before


def test_set_leaves_user_registered_file_contribution(isolated_xdg):
    extra = write(isolated_xdg["XDG_CONFIG_HOME"].joinpath("aplet", "extra.yaml"),
                  {"SOURCES": [{"name": "extra", "mode": "file"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    conf.reload_files(extra)
    conf.set("SOURCES", [{"name": "mine"}])
    conf.set("SOURCES", [{"name": "mine", "mode": "set"}])
    assert conf["SOURCES"] == [{"name": "extra", "mode": "file"}, {"name": "mine", "mode": "set"}]
    assert conf.get_user("SOURCES") == [{"name": "mine", "mode": "set"}]


def test_restore_and_template_reset_combine(tmp_path, site):
    write(site, {"SOURCES": [FAMILY]})
    template = write(tmp_path.joinpath("template.yaml"), {"SOURCES": [{"name": "builtin"}]})
    conf = Confease.for_app("aplet", template=template, keyed_lists=SPEC)
    conf.reset()
    assert [element["name"] for element in conf["SOURCES"]] == ["builtin", "family"]
    backup = write(tmp_path.joinpath("backup.yaml"), {"SOURCES": [{"name": "alice"}]})
    conf.restore(backup)
    assert [element["name"] for element in conf["SOURCES"]] == ["builtin", "family", "alice"]


# Validator


def test_validator_receives_combined_list_with_candidate(site, monkeypatch):
    write(site, {"SOURCES": [FAMILY]})
    calls = []
    conf = Confease.for_app("aplet", keyed_lists=SPEC, validator=calls.append)
    conf.reload_cli(Namespace(port=9000))

    def edit(text, *, title, validator):
        assert validator("SOURCES:\n  - name: family\n    exclude: [docker]\n") is None
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert calls == [{"SOURCES": [{**FAMILY, "exclude": ["docker"]}], "port": 9000}]


def test_keyed_errors_prevent_validator(tmp_path):
    calls = []
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": [FAMILY]},
                    keyed_lists=SPEC, validator=calls.append, reload=True)
    with pytest.raises(ValueError, match="fixed field") as raised:
        conf.set("SOURCES", [{"name": "family", "path": "/other"}])
    assert not isinstance(raised.value, ConfigRejected)
    with pytest.raises(ValueError, match="more than once"):
        conf.set("SOURCES", [{"name": "a"}, {"name": "a"}])
    assert calls == []


# Origins


def test_element_origins_mixed(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "family", "exclude": ["docker"]}, {"name": "alice", "path": "~/a.yml"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf.get_item("SOURCES").origin == USR
    origins = conf.element_origins("SOURCES")
    assert origins == {"family": {"name": SYS, "path": SYS, "exclude": USR},
                       "alice": {"name": USR, "path": USR}}
    assert list(origins) == ["family", "alice"]
    origins["family"]["name"] = "changed"
    assert conf.element_origins("SOURCES")["family"]["name"] == SYS


def test_element_origins_none_for_other_keys(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"PREFERENCE": ["apt"]}, keyed_lists=SPEC)
    assert conf.element_origins("PREFERENCE") is None
    assert conf.element_origins("SOURCES") is None
    assert conf.element_origins("missing") is None


def test_keyed_list_without_paths(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "alice"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf.get_item("SOURCES.0") is None
    assert conf.get_item("SOURCES.family") is None
    assert conf.get("SOURCES.family") is None


# User layer


def test_get_user_shadowed_value(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"port": 8080})
    conf = Confease(path)
    conf.reload_cli(Namespace(port=9000))
    assert conf.get_user("port") == 8080
    assert conf.get("port") == 9000


def test_get_user_keyed_list(site, user):
    write(site, {"SOURCES": [FAMILY]})
    write(user, {"SOURCES": [{"name": "family", "exclude": ["docker"]}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    value = conf.get_user("SOURCES")
    assert value == [{"name": "family", "exclude": ["docker"]}]
    value[0]["exclude"].append("steam")
    assert conf.get_user("SOURCES") == [{"name": "family", "exclude": ["docker"]}]


def test_get_user_key_only_from_other_origins(site, user):
    write(site, {"region": "eu"})
    write(user, {"port": 1})
    conf = Confease.for_app("aplet")
    assert conf.get_user("region") is None
    assert conf.get_user("region", "none") == "none"
    assert conf["region"] == "eu"


def test_get_user_section_and_set(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"db": {"host": "a", "port": 1}})
    conf = Confease(path, items={"db": {"user": "root"}})
    conf.set("db.port", 2)
    assert conf.get_user("db") == {"host": "a", "port": 2}
    assert conf.get_user("db.user") is None
    assert conf.get("db") == {"user": "root", "host": "a", "port": 2}


def test_get_user_follows_deferred_and_reload_rules(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"port": 1})
    deferred = Confease(path, autoload=False)
    assert deferred._entries is None
    assert deferred.get_user("port") == 1
    reloading = Confease(path, reload=True)
    write(path, {"port": 2})
    assert reloading.get_user("port") == 2


def test_get_user_rejects_malformed_key(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"))
    with pytest.raises(ValueError):
        conf.get_user("a..b")


# File formats


@pytest.mark.parametrize("suffix", [".yaml", ".json", ".toml", ".ini", ".csv"])
def test_round_trip(tmp_path, suffix):
    spec = {"inventory.sources": KeyedList("name", fixed=("path",))}
    items = {"inventory": {"sources": [{"name": "builtin", "path": "/b", "exclude": ["x"]}]}}
    path = tmp_path.joinpath("conf" + suffix)
    conf = Confease(path, parser=None, items=items, keyed_lists=spec)
    mine = [{"name": "builtin", "exclude": ["y"], "enabled": False}, {"name": "alice", "path": "/a"}]
    conf.set("inventory.sources", mine)
    conf.save()
    loaded = Confease(path, parser=None, items=items, keyed_lists=spec)
    assert loaded.get_user("inventory.sources") == mine
    assert loaded["inventory.sources"] == [
        {"name": "builtin", "path": "/b", "exclude": ["y"], "enabled": False},
        {"name": "alice", "path": "/a"},
    ]
    loaded.save(user_only=False)
    full = Confease(path, parser=None, keyed_lists=spec)
    assert full["inventory.sources"] == loaded["inventory.sources"]
