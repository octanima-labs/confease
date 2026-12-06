"""Application validators judge the effective configuration before it is persisted."""

from argparse import Namespace
from pathlib import Path

import pytest
import yaml
from edital import EditResult

from confease import Confease, ConfigRejected

KNOWN = {"apt", "pip"}


class Check:
    """Record effective snapshots and reject unknown PREFERENCE entries."""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, effective):
        self.calls.append(effective)
        unknown = set(effective.get("PREFERENCE", [])) - KNOWN
        if unknown:
            raise ValueError(f"Invalid PREFERENCE entries: {', '.join(sorted(unknown))}")


class WritingEditor:
    """External editor that writes fixed text to the path it opens."""

    def __init__(self, content: str):
        self.content = content
        self.path: Path | None = None

    def open(self, path):
        self.path = Path(path)
        self.path.write_text(self.content)


def files(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()}


# Constructor option


def test_validator_none_keeps_behavior(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    conf = Confease(path, items={"PREFERENCE": ["apt"]}, validator=None)
    conf.set("PREFERENCE", ["aptt"])
    conf.save()
    assert yaml.safe_load(path.read_text()) == {"PREFERENCE": ["aptt"]}


def test_non_callable_validator_is_rejected(tmp_path):
    with pytest.raises(TypeError, match="validator"):
        Confease(tmp_path.joinpath("conf.yaml"), validator=1)


def test_validator_item_remains_configuration_key(tmp_path):
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"validator": 1})
    assert conf["validator"] == 1
    conf.save()
    assert conf._validator is None


def test_for_app_passes_validator(isolated_xdg):
    check = Check()
    conf = Confease.for_app("aplet", items={"PREFERENCE": ["apt"]}, validator=check)
    conf.set("PREFERENCE", ["aptt"])
    with pytest.raises(ConfigRejected):
        conf.save()
    assert not isolated_xdg["XDG_CONFIG_HOME"].joinpath("aplet", "config.yaml").exists()


# Effective snapshot


def test_snapshot_merges_every_layer_with_candidate(isolated_xdg, tmp_path, monkeypatch):
    site = isolated_xdg["XDG_CONFIG_DIRS"].joinpath("aplet")
    site.mkdir(parents=True)
    site.joinpath("config.yaml").write_text("region: eu\n")
    extra = tmp_path.joinpath("extra.yaml")
    extra.write_text("extra: 1\n")
    monkeypatch.setenv("TIMEOUT", "7")
    monkeypatch.setenv("CONFEASE_TEST_DIR", str(tmp_path))
    check = Check()
    conf = Confease.for_app("aplet", items={"TIMEOUT": 5, "PREFERENCE": ["apt"], "cache": Path("unused")},
                            validator=check)
    conf.load_sources(Namespace(port=9000), extra)
    assert check.calls == []

    def edit(text, *, title, validator):
        assert validator("PREFERENCE: [pip]\ncache: $CONFEASE_TEST_DIR/cache\n") is None
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert check.calls == [{
        "TIMEOUT": 7,
        "PREFERENCE": ["pip"],
        "cache": tmp_path.joinpath("cache"),
        "region": "eu",
        "extra": 1,
        "port": 9000,
    }]
    assert isinstance(check.calls[0]["cache"], Path)


def test_higher_precedence_source_shadows_candidate(tmp_path, monkeypatch):
    check = Check()
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"PREFERENCE": ["apt"]}, validator=check)
    conf.reload_cli(Namespace(PREFERENCE=["aptt"]))

    def edit(text, *, title, validator):
        assert validator("PREFERENCE: [pip]\n") == "Configuration rejected: Invalid PREFERENCE entries: aptt"
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert check.calls[0]["PREFERENCE"] == ["aptt"]


def test_snapshot_mutation_leaves_live_values(tmp_path):
    def mutate(effective):
        effective["section"]["values"].append("mutated")
        effective["section"]["other"] = 1

    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"section": {"values": ["a"]}}, validator=mutate)
    conf.save(user_only=False)
    assert conf["section"] == {"values": ["a"]}


def test_syntax_error_precedes_validator(tmp_path, monkeypatch):
    check = Check()
    conf = Confease(tmp_path.joinpath("conf.yaml"), validator=check)

    def edit(text, *, title, validator):
        diagnostic = validator("PREFERENCE: [\n")
        assert diagnostic is not None
        assert not diagnostic.startswith("Configuration rejected")
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert check.calls == []


# Rejection reporting


@pytest.mark.parametrize("error", [ValueError, TypeError])
def test_rejection_wraps_original(tmp_path, error):
    def reject(effective):
        raise error("bad value")

    conf = Confease(tmp_path.joinpath("conf.yaml"), validator=reject)
    with pytest.raises(ConfigRejected, match="^bad value$") as raised:
        conf.save()
    assert isinstance(raised.value, ValueError)
    assert type(raised.value.__cause__) is error


def test_application_bug_propagates_unchanged(tmp_path, monkeypatch):
    def broken(effective):
        raise KeyError("bug")

    conf = Confease(tmp_path.joinpath("conf.yaml"), validator=broken)
    with pytest.raises(KeyError):
        conf.save()

    def edit(text, *, title, validator):
        validator("a: 1\n")
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    with pytest.raises(KeyError):
        conf.edit_file()


# Embedded editor


def test_embedded_rejection_then_correction(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    check = Check()
    conf = Confease(path, backup=True, validator=check)
    previous = conf._entries

    def edit(text, *, title, validator):
        diagnostic = validator("PREFERENCE: [aptt]\n")
        assert diagnostic == "Configuration rejected: Invalid PREFERENCE entries: aptt"
        assert path.read_text() == "PREFERENCE: [apt]\n"
        assert conf._entries is previous
        assert validator("PREFERENCE: [pip] # fixed\n") is None
        return EditResult("accepted", "PREFERENCE: [pip] # fixed\n")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert path.read_text() == "PREFERENCE: [pip] # fixed\n"
    assert conf["PREFERENCE"] == ["pip"]
    assert len(list(tmp_path.glob("*.bkp"))) == 1


def test_embedded_cancel_after_rejection(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    conf = Confease(path, backup=True, validator=Check())
    previous = conf._entries

    def edit(text, *, title, validator):
        assert validator("PREFERENCE: [aptt]\n") is not None
        return EditResult("cancelled")

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert files(tmp_path) == {"conf.yaml": b"PREFERENCE: [apt]\n"}
    assert conf._entries is previous


def test_embedded_install_rejection_retains_text(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    conf = Confease(path, validator=Check())
    previous = conf._entries
    monkeypatch.setattr(conf.editor, "edit",
                        lambda text, **kwargs: EditResult("accepted", "PREFERENCE: [aptt]\n"))
    with pytest.raises(ConfigRejected) as raised:
        conf.edit_file()
    assert path.read_text() == "PREFERENCE: [apt]\n"
    assert conf._entries is previous
    assert any("retained at" in note for note in raised.value.__notes__)


# External editors


def test_external_in_place_rejection_keeps_live_entries(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    conf = Confease(path, validator=Check())
    conf.editor = WritingEditor("PREFERENCE: [aptt]\n")
    with pytest.raises(ConfigRejected):
        conf.edit_file()
    assert path.read_text() == "PREFERENCE: [aptt]\n"
    assert conf["PREFERENCE"] == ["apt"]


def test_external_seeded_draft_rejection_is_not_installed(tmp_path):
    template = tmp_path.joinpath("seed.yaml")
    template.write_text("PREFERENCE: [aptt]\n")
    target = tmp_path.joinpath("nested", "conf.yaml")
    conf = Confease(target, validator=Check())
    editor = WritingEditor("PREFERENCE: [aptt] # saved\n")
    conf.editor = editor
    with pytest.raises(ConfigRejected) as raised:
        conf.edit_file(template=template)
    assert not target.exists()
    assert editor.path is not None and editor.path.exists()
    assert any(str(editor.path) in note for note in raised.value.__notes__)


# Persistence operations


def test_save_rejection_leaves_file_entries_and_backups(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("# keep\nPREFERENCE: [apt]\n")
    conf = Confease(path, validator=Check())
    conf.set("PREFERENCE", ["aptt"])
    for user_only in (True, False):
        with pytest.raises(ConfigRejected, match="aptt"):
            conf.save(user_only, backup=True)
    assert files(tmp_path) == {"conf.yaml": b"# keep\nPREFERENCE: [apt]\n"}
    assert conf["PREFERENCE"] == ["aptt"]


def test_runtime_only_save_is_not_validated():
    conf = Confease(items={"PREFERENCE": ["aptt"]}, validator=Check())
    conf.save()


def test_restore_rejection(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    source = tmp_path.joinpath("old.snapshot")
    source.write_text("PREFERENCE: [aptt]\n")
    conf = Confease(path, validator=Check())
    previous = conf._entries
    with pytest.raises(ConfigRejected):
        conf.restore(source, backup=True)
    assert files(tmp_path) == {"conf.yaml": b"PREFERENCE: [apt]\n", "old.snapshot": b"PREFERENCE: [aptt]\n"}
    assert conf._entries is previous


def test_template_reset_rejection(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    template = tmp_path.joinpath("template.yaml")
    template.write_text("PREFERENCE: [aptt]\n")
    conf = Confease(path, template=template, validator=Check())
    previous, defaults = conf._entries, conf._defaults
    with pytest.raises(ConfigRejected):
        conf.reset(backup=True)
    assert files(tmp_path) == {"conf.yaml": b"PREFERENCE: [apt]\n", "template.yaml": b"PREFERENCE: [aptt]\n"}
    assert conf._entries is previous
    assert conf._defaults is defaults


def test_memory_reset_is_not_validated(tmp_path):
    check = Check()
    conf = Confease(tmp_path.joinpath("conf.yaml"), items={"PREFERENCE": ["aptt"]}, validator=check)
    conf.reset()
    assert check.calls == []


# Automatic saves


def test_rejected_assignment_is_restored(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [apt]\n")
    conf = Confease(path, reload=True, validator=Check())
    with pytest.raises(ConfigRejected):
        conf["PREFERENCE"] = ["aptt"]
    assert conf["PREFERENCE"] == ["apt"]
    assert conf._user == {"PREFERENCE": ["apt"]}
    assert path.read_text() == "PREFERENCE: [apt]\n"


def test_rejected_deletion_is_restored(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [aptt]\nother: 1\n")
    check = Check()
    conf = Confease(path, reload=True, autoload=False, validator=check)
    with pytest.raises(ConfigRejected):
        conf.delete("other")
    assert conf["other"] == 1
    assert path.read_text() == "PREFERENCE: [aptt]\nother: 1\n"


def test_failed_autosave_without_validator_restores_assignment(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("key: 1\n")
    conf = Confease(path, reload=True)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(conf._parser, "save", fail)
    with pytest.raises(OSError, match="disk full"):
        conf.set("key", 2)
    monkeypatch.undo()
    assert conf._user == {"key": 1}
    assert conf["key"] == 1


# Unvalidated operations


def test_loading_and_registration_never_validate(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("PREFERENCE: [aptt]\n")
    extra = tmp_path.joinpath("extra.yaml")
    extra.write_text("PREFERENCE: [bad]\n")
    monkeypatch.setenv("PREFERENCE", "[worse]")
    check = Check()
    conf = Confease(path, validator=check)
    conf.load()
    conf.load_sources(Namespace(other=1), extra)
    conf.reload_files(extra)
    conf.reload_env()
    conf.reload_cli(Namespace(PREFERENCE=["worst"]))
    conf.set("PREFERENCE", ["also-bad"])
    conf.delete("other")
    assert conf["PREFERENCE"] == ["also-bad"]
    assert check.calls == []


def test_autoload_false_edit_opens_rejected_destination(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_bytes(b"PREFERENCE: [aptt]\r\n")
    check = Check()
    conf = Confease(path, autoload=False, validator=check)
    seen = []
    monkeypatch.setattr(conf.editor, "edit",
                        lambda text, **kwargs: seen.append(text) or EditResult("cancelled"))
    conf.edit_file()
    assert seen == ["PREFERENCE: [aptt]\r\n"]
    assert check.calls == []
