"""Keyed lists: declaration, combination across origins, and invalid input."""

import dataclasses
import os
from argparse import Namespace

import pytest
import yaml
from edital import EditResult

from confease import CLI, DEF, ENV, SYS, USR, Confease, ConfeaseWarning, KeyedList

SPEC = {"SOURCES": KeyedList("name", fixed=("path",))}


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


def names(value):
    return [element["name"] for element in value]


# Declarations


def test_keyed_list_declaration_values():
    assert KeyedList("name").fixed == ()
    spec = KeyedList("name", fixed=["path", "kind"])
    assert spec.fixed == ("path", "kind")
    assert spec == KeyedList("name", ("path", "kind"))
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.key = "other"  # type: ignore[misc]


@pytest.mark.parametrize(("args", "error"), [
    (("",), ValueError),
    ((1,), TypeError),
    (("name", "path"), TypeError),
    (("name", (1,)), TypeError),
    (("name", 1), TypeError),
    (("name", ("name",)), ValueError),
])
def test_invalid_keyed_list_declaration(args, error):
    with pytest.raises(error):
        KeyedList(*args)


@pytest.mark.parametrize(("keyed_lists", "error"), [
    ({"SOURCES": "name"}, TypeError),
    (["SOURCES"], TypeError),
    ({1: KeyedList("name")}, TypeError),
    ({"a..b": KeyedList("name")}, ValueError),
    ({"": KeyedList("name")}, ValueError),
    ({"a": KeyedList("name"), "a.b": KeyedList("name")}, ValueError),
])
def test_invalid_keyed_lists_option(tmp_path, keyed_lists, error):
    with pytest.raises(error):
        Confease(tmp_path.joinpath("conf.yaml"), keyed_lists=keyed_lists)


@pytest.mark.parametrize("default", ["family", {"name": "family"}, {}, [1], None])
def test_invalid_keyed_default_rejected_at_construction(tmp_path, default):
    with pytest.raises(ValueError, match="SOURCES"):
        Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": default}, keyed_lists=SPEC)


def test_keyed_lists_item_remains_configuration_key(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"keyed_lists": {"SOURCES": "name"}})
    assert conf["keyed_lists.SOURCES"] == "name"
    assert conf._keyed == {}


def test_without_declaration_lists_stay_whole(site, user):
    write(site, {"SOURCES": [{"name": "family"}], "PREFERENCE": ["apt", "snap"]})
    write(user, {"SOURCES": [{"name": "alice"}], "PREFERENCE": ["flatpak"]})
    conf = Confease.for_app("aplet", keyed_lists=None)
    assert conf["SOURCES"] == [{"name": "alice"}]
    assert conf["PREFERENCE"] == ["flatpak"]


def test_for_app_forwards_keyed_lists(site, user):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}], "PREFERENCE": ["apt", "snap"]})
    write(user, {"SOURCES": [{"name": "alice", "path": "~/alice.yml"}], "PREFERENCE": ["flatpak"]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf._keyed == SPEC
    assert names(conf["SOURCES"]) == ["family", "alice"]
    assert conf["PREFERENCE"] == ["flatpak"]


# Combination


def test_defaults_system_user_order(site, user):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}]})
    write(user, {"SOURCES": [{"name": "alice", "path": "~/alice.yml"}]})
    conf = Confease.for_app("aplet", items={"SOURCES": [{"name": "builtin"}]}, keyed_lists=SPEC)
    assert conf["SOURCES"] == [
        {"name": "builtin"},
        {"name": "family", "path": "/srv/family.yml"},
        {"name": "alice", "path": "~/alice.yml"},
    ]
    assert conf.get_item("SOURCES").origin == USR


def test_user_changes_one_field_in_place(site, user):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml", "exclude": ["steam"]},
                             {"name": "work", "path": "/srv/work.yml"}]})
    write(user, {"SOURCES": [{"name": "family", "exclude": ["docker"]}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf["SOURCES"] == [
        {"name": "family", "path": "/srv/family.yml", "exclude": ["docker"]},
        {"name": "work", "path": "/srv/work.yml"},
    ]


def test_elements_first_declared_higher_follow_in_their_order(site, user):
    write(site, {"SOURCES": [{"name": "a"}]})
    write(user, {"SOURCES": [{"name": "c"}, {"name": "a", "mode": "y"}, {"name": "b"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf["SOURCES"] == [{"name": "a", "mode": "y"}, {"name": "c"}, {"name": "b"}]


def test_result_independent_of_load_order(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"SOURCES": [{"name": "alice", "mode": "user"}]})
    extra = write(tmp_path.joinpath("extra.yaml"), {"SOURCES": [{"name": "family"},
                                                                {"name": "alice", "mode": "system"}]})
    conf = Confease(path, keyed_lists=SPEC)
    conf.reload_files(extra)
    expected = [{"name": "family"}, {"name": "alice", "mode": "user"}]
    assert conf["SOURCES"] == expected
    assert conf.get_item("SOURCES").origin == USR
    conf.load()
    assert conf["SOURCES"] == expected
    conf.set("SOURCES", [{"name": "alice", "mode": "user"}])
    assert conf["SOURCES"] == expected


def test_reregistered_file_replaces_its_contribution(tmp_path):
    extra = write(tmp_path.joinpath("extra.yaml"), {"SOURCES": [{"name": "a"}]})
    conf = Confease(tmp_path.joinpath("conf.yaml"), keyed_lists=SPEC)
    conf.reload_files(extra)
    write(extra, {"SOURCES": [{"name": "b"}]})
    conf.reload_files(extra)
    assert names(conf["SOURCES"]) == ["b"]


def test_dotted_keyed_key(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"inventory": {"sources": [{"name": "b", "mode": "u"}]}})
    conf = Confease(path, items={"inventory": {"sources": [{"name": "a"}, {"name": "b"}], "depth": 1}},
                    keyed_lists={"inventory.sources": KeyedList("name")})
    assert conf["inventory"] == {"sources": [{"name": "a"}, {"name": "b", "mode": "u"}], "depth": 1}
    assert conf.get_item("inventory.sources.0") is None


def test_same_source_list_order_kept(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), keyed_lists=SPEC)
    conf.set("SOURCES", [{"name": "z"}, {"name": "a"}])
    assert names(conf["SOURCES"]) == ["z", "a"]


def test_empty_user_list_keeps_lower_elements(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": [{"name": "a"}]}, keyed_lists=SPEC)
    conf.set("SOURCES", [])
    assert names(conf["SOURCES"]) == ["a"]
    assert conf.get_item("SOURCES").origin == USR


def test_effective_value_is_a_copy(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": [{"name": "a", "tags": ["x"]}]},
                    keyed_lists=SPEC)
    value = conf["SOURCES"]
    value[0]["tags"].append("y")
    value.append({"name": "b"})
    assert conf["SOURCES"] == [{"name": "a", "tags": ["x"]}]


def test_assigned_value_is_not_aliased(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), keyed_lists=SPEC)
    assigned = [{"name": "a", "tags": ["x"]}]
    conf.set("SOURCES", assigned)
    assigned[0]["tags"].append("y")
    assert conf["SOURCES"] == [{"name": "a", "tags": ["x"]}]


# Preference, environment, and CLI


def test_custom_preference_defaults_above_user(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"SOURCES": [{"name": "a", "mode": "y"}, {"name": "b"}]})
    conf = Confease(path, items={"SOURCES": [{"name": "a", "mode": "x"}]},
                    preference=(CLI, ENV, DEF, USR, SYS), keyed_lists=SPEC)
    assert conf["SOURCES"] == [{"name": "a", "mode": "x"}, {"name": "b"}]
    assert conf.get_item("SOURCES").origin == DEF
    assert conf.element_origins("SOURCES") == {"a": {"name": USR, "mode": DEF}, "b": {"name": USR}}


def test_environment_contribution(tmp_path, monkeypatch):
    path = write(tmp_path.joinpath("conf.yaml"), {"SOURCES": [{"name": "a", "mode": "x"}]})
    monkeypatch.setenv("SOURCES", "[{name: a, mode: e}, {name: env}]")
    conf = Confease(path, keyed_lists=SPEC)
    conf.reload_env()
    assert conf["SOURCES"] == [{"name": "a", "mode": "e"}, {"name": "env"}]
    assert conf.get_item("SOURCES").origin == ENV
    conf.load()
    assert conf["SOURCES"] == [{"name": "a", "mode": "e"}, {"name": "env"}]


def test_cli_contribution(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"SOURCES": [{"name": "a", "mode": "x"}]})
    conf = Confease(path, keyed_lists=SPEC)
    conf.reload_cli(Namespace(SOURCES=[{"name": "a", "mode": "z"}]))
    assert conf["SOURCES"] == [{"name": "a", "mode": "z"}]
    assert conf.get_item("SOURCES").origin == CLI


def test_accumulated_cli_namespaces_replace_cli_contribution(tmp_path):
    path = write(tmp_path.joinpath("conf.yaml"), {"SOURCES": [{"name": "a", "mode": "x"}]})
    conf = Confease(path, keyed_lists=SPEC)
    conf.reload_cli(Namespace(SOURCES=[{"name": "a", "mode": "z"}, {"name": "c"}]))
    conf.reload_cli(Namespace(SOURCES=[{"name": "a", "mode": "w"}]))
    conf.reload_cli(Namespace(other=1))
    assert conf["SOURCES"] == [{"name": "a", "mode": "w"}]
    conf.load()
    assert conf["SOURCES"] == [{"name": "a", "mode": "w"}]


# Invalid values


INVALID = [
    ([{"path": "/srv/a.yml"}], "SOURCES"),
    ([{"name": ""}], "SOURCES"),
    ([{"name": 3}], "SOURCES"),
    ([{"name": "family"}, {"name": "family"}], "SOURCES.*family"),
    ("family", "SOURCES"),
    ([1], "SOURCES"),
    ({"name": "family"}, "SOURCES"),
    (None, "SOURCES"),
]


@pytest.mark.parametrize(("value", "message"), INVALID)
def test_invalid_value_on_load(tmp_path, value, message):
    path = write(tmp_path.joinpath("conf.yaml"), {"SOURCES": [{"name": "ok"}]})
    conf = Confease(path, keyed_lists=SPEC)
    previous = conf._entries
    write(path, {"SOURCES": value})
    with pytest.raises(ValueError, match=message):
        conf.load()
    assert conf._entries is previous
    assert conf["SOURCES"] == [{"name": "ok"}]


@pytest.mark.parametrize(("value", "message"), INVALID)
def test_invalid_value_on_set(tmp_path, value, message):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": [{"name": "ok"}]}, keyed_lists=SPEC)
    with pytest.raises(ValueError, match=message):
        conf.set("SOURCES", value)
    assert conf["SOURCES"] == [{"name": "ok"}]
    assert conf.get_user("SOURCES") is None


def test_invalid_element_message_names_element(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), keyed_lists=SPEC)
    with pytest.raises(ValueError, match=r"SOURCES element 2 in user"):
        conf.set("SOURCES", [{"name": "a"}, {"path": "/srv/b.yml"}])


def test_invalid_system_file_is_skipped(site, user):
    write(site, {"SOURCES": [{"name": "family"}, {"name": "family"}], "region": "eu"})
    write(user, {"SOURCES": [{"name": "alice"}]})
    with pytest.warns(ConfeaseWarning, match="family"):
        conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf["SOURCES"] == [{"name": "alice"}]
    assert conf["region"] is None


def test_invalid_registered_file_is_rejected_then_skipped(tmp_path):
    extra = tmp_path.joinpath("extra.yaml")
    write(extra, {"SOURCES": "family"})
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": [{"name": "a"}]}, keyed_lists=SPEC)
    with pytest.raises(ValueError, match="SOURCES"):
        conf.reload_files(extra)
    write(extra, {"SOURCES": [{"name": "b"}]})
    conf.reload_files(extra)
    write(extra, {"SOURCES": "family"})
    with pytest.warns(ConfeaseWarning, match="extra.yaml"):
        conf.reset()
    assert names(conf["SOURCES"]) == ["a"]


# Fixed fields


def test_fixed_field_equal_repeat_accepted(site, user):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}]})
    write(user, {"SOURCES": [{"name": "family", "path": "/srv/family.yml", "exclude": ["steam"]}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf["SOURCES"] == [{"name": "family", "path": "/srv/family.yml", "exclude": ["steam"]}]
    assert conf.element_origins("SOURCES")["family"]["path"] == SYS


def test_fixed_field_added_by_higher_source(site, user):
    write(site, {"SOURCES": [{"name": "family"}]})
    write(user, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert conf.element_origins("SOURCES")["family"]["path"] == USR


def test_fixed_field_change_on_load(site, user):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}]})
    write(user, {"SOURCES": [{"name": "family"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    previous = conf._entries
    write(user, {"SOURCES": [{"name": "family", "path": "~/family.yml"}]})
    with pytest.raises(ValueError) as raised:
        conf.load()
    message = str(raised.value)
    for part in ("SOURCES", "'family'", "'path'", SYS, USR, str(site)):
        assert part in message
    assert conf._entries is previous


def test_fixed_field_change_on_set(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"SOURCES": [{"name": "a", "path": "/a"}]},
                    keyed_lists=SPEC)
    with pytest.raises(ValueError, match=r"fixed field 'path'.*default.*user"):
        conf.set("SOURCES", [{"name": "a", "path": "/b"}])
    assert conf["SOURCES"] == [{"name": "a", "path": "/a"}]


def test_fixed_field_conflict_between_system_files_skips_the_later(tmp_path, monkeypatch, user):
    first, second = tmp_path.joinpath("site-a"), tmp_path.joinpath("site-b")
    monkeypatch.setenv("XDG_CONFIG_DIRS", os.pathsep.join([str(first), str(second)]))
    important = write(first.joinpath("aplet", "config.yaml"),
                      {"SOURCES": [{"name": "family", "path": "/a"}], "region": "eu"})
    write(second.joinpath("aplet", "config.yaml"), {"SOURCES": [{"name": "family", "path": "/b"}]})
    write(user, {"SOURCES": [{"name": "alice"}]})
    with pytest.warns(ConfeaseWarning, match="fixed field 'path'") as caught:
        conf = Confease.for_app("aplet", keyed_lists=SPEC)
    assert str(important) in str(caught[0].message)
    assert conf["SOURCES"] == [{"name": "family", "path": "/b"}, {"name": "alice"}]
    assert conf["region"] is None


def test_fixed_field_change_in_embedded_editor(site, user, monkeypatch):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}]})
    calls = []
    conf = Confease.for_app("aplet", keyed_lists=SPEC, validator=calls.append)

    def edit(text, *, title, validator):
        diagnostic = validator("SOURCES:\n  - name: family\n    path: ~/family.yml\n")
        assert diagnostic is not None
        assert "fixed field 'path'" in diagnostic
        assert not diagnostic.startswith("Configuration rejected")
        assert calls == []
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert not user.exists()
    assert conf["SOURCES"] == [{"name": "family", "path": "/srv/family.yml"}]


def test_fixed_field_conflict_rejects_accepted_text(site, user, monkeypatch):
    write(site, {"SOURCES": [{"name": "family", "path": "/srv/family.yml"}]})
    conf = Confease.for_app("aplet", keyed_lists=SPEC)
    monkeypatch.setattr(conf.editor, "edit", lambda text, **kwargs: EditResult(
        "accepted", "SOURCES:\n  - name: family\n    path: ~/family.yml\n"))
    with pytest.raises(ValueError, match="fixed field"):
        conf.edit_file()
    assert not user.exists()
