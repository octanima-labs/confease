"""PyYAML's C parser and the pure-Python fallback give identical results."""

import pytest
import yaml

from confease import Confease, Ini, Yaml, parsers
from confease.cli import assignments

REPRESENTATIVE = """\
base: &base
  host: localhost
  port: 5432
  timeout: 1.5e+1
database:
  <<: *base
  port: 6543
  enabled: yes
  replicas: ~
  octal: 0o17
  legacy_octal: 017
  since: 2026-12-15
  stamp: 2026-12-15T10:20:30Z
paths: [~/Apps, "$HOME/x", 'C:\\Users\\me']
description: |
  First line
  Second line
folded: >
  folded
  text
unicode: José ✓
sources:
  - name: main
    url: https://example.com
    tags: [a, b]
  - {name: mirror, url: null}
empty: {}
"""


def _outcome(text: str, *, strict: bool) -> tuple[str, object]:
    """Return the loaded value, or the error type and text."""
    try:
        return "value", parsers._yaml_load(text, strict=strict)
    except (yaml.YAMLError, ValueError) as error:
        return type(error).__name__, str(error)


def _with_both_loaders(monkeypatch, text: str, *, strict: bool) -> list[tuple[str, object]]:
    """Load ``text`` with the C parser and with the forced fallback."""
    if not parsers.HAS_LIBYAML:
        pytest.skip("PyYAML is built without libyaml")
    outcomes = []
    for available in (True, False):
        monkeypatch.setattr(parsers, "HAS_LIBYAML", available)
        outcomes.append(_outcome(text, strict=strict))
    return outcomes


def test_configuration_loader_uses_the_c_parser_when_available():
    if not parsers.HAS_LIBYAML:
        pytest.skip("PyYAML is built without libyaml")
    assert any(base.__name__ == "CParser" for base in parsers.ConfigurationLoader.__mro__)
    assert issubclass(parsers.ConfigurationLoader, parsers.ConfigurationConstructor)


@pytest.mark.usefixtures("yaml_loader")
@pytest.mark.parametrize("text", [
    "a: 1\na: 2\n",
    "database:\n  host: x\n  host: y\n",
    "list:\n  - {a: 1, a: 2}\n",
])
def test_yaml_files_reject_duplicate_keys(tmp_path, text):
    path = tmp_path.joinpath("config.yaml")
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate configuration key"):
        Yaml.load(path)


@pytest.mark.usefixtures("yaml_loader")
def test_yaml_merge_keys_are_not_duplicates(tmp_path):
    path = tmp_path.joinpath("config.yaml")
    path.write_text("base: &b {x: 1}\nchild:\n  <<: *b\n  y: 2\n", encoding="utf-8")

    assert Yaml.load(path)["child"] == {"x": 1, "y": 2}


@pytest.mark.usefixtures("yaml_loader")
@pytest.mark.parametrize("name,text", [
    ("config.ini", "[DEFAULT]\nkey = {a: 1, a: 2}\n"),
    ("config.csv", 'key,value\nkey,"{a: 1, a: 2}"\n'),
])
def test_encoded_values_reject_duplicate_keys(tmp_path, name, text):
    path = tmp_path.joinpath(name)
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate configuration key: a"):
        parsers.PARSER_CLASSES[path.suffix].load(path)


def test_duplicate_key_errors_are_identical(monkeypatch):
    first, second = _with_both_loaders(monkeypatch, "a: 1\nb:\n  c: 1\n  c: 2\n", strict=True)

    assert first == second == ("ValueError", "Duplicate configuration key: c")


@pytest.mark.usefixtures("yaml_loader")
def test_environment_values_keep_last_duplicate(monkeypatch):
    monkeypatch.setenv("SOURCES", "[{a: 1, a: 2}]")
    conf = Confease(items={"SOURCES": []})

    conf.reload_env()

    assert conf["SOURCES"] == [{"a": 2}]


@pytest.mark.usefixtures("yaml_loader")
def test_cli_assignments_keep_last_duplicate():
    assert assignments(["sources=[{a: 1, a: 2}]"]) == {"sources": [{"a": 2}]}


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("text", [
    "a: [1, 2\nb: 3\n",
    "a: b\n c: d: e\n",
    "- &a 1\n- *missing\n",
    "a: !!python/object:os.system x\n",
    "a: \x07\n",
    "key: 'unterminated\n",
])
def test_syntax_errors_are_identical(monkeypatch, text, strict):
    first, second = _with_both_loaders(monkeypatch, text, strict=strict)

    assert first == second
    assert first[0] != "value"


def test_syntax_errors_keep_the_source_excerpt(monkeypatch, tmp_path):
    if not parsers.HAS_LIBYAML:
        pytest.skip("PyYAML is built without libyaml")
    monkeypatch.setattr(parsers, "HAS_LIBYAML", True)
    path = tmp_path.joinpath("config.ini")
    path.write_text("[DEFAULT]\nkey = [1, 2\n", encoding="utf-8")

    with pytest.raises(yaml.YAMLError) as error:
        Ini.load(path)

    message = str(error.value)
    assert "expected ',' or ']', but got '<stream end>'" in message
    assert "    [1, 2\n" in message
    assert "^" in message


def test_reference_parser_wins_when_the_parsers_disagree(monkeypatch):
    if not parsers.HAS_LIBYAML:
        pytest.skip("PyYAML is built without libyaml")

    class Failing(yaml.SafeLoader):
        def get_single_data(self):
            raise yaml.YAMLError("C parser disagrees")

    monkeypatch.setitem(parsers._LOADERS, True, (Failing, parsers._PyConfigurationLoader))

    assert parsers._yaml_load("a: 1\n", strict=True) == {"a": 1}


@pytest.mark.parametrize("strict", [True, False])
def test_representative_configuration_loads_identically(monkeypatch, strict):
    first, second = _with_both_loaders(monkeypatch, REPRESENTATIVE, strict=strict)

    assert first == second
    kind, value = first
    assert kind == "value"
    assert isinstance(value, dict)
    assert value["database"] == {
        "host": "localhost", "port": 6543, "timeout": 15.0, "enabled": True, "replicas": None,
        "octal": "0o17", "legacy_octal": 15, "since": value["database"]["since"],
        "stamp": value["database"]["stamp"],
    }
    assert value["unicode"] == "José ✓"
    assert value["sources"][1] == {"name": "mirror", "url": None}
