"""Configuration files are UTF-8 on every platform, with an optional byte order mark."""

import codecs
import os
import subprocess
import sys
import textwrap

import pytest
from edital import EditResult

from confease import Confease, ConfeaseWarning, Csv, Ini, Json, Toml, Xml, Yaml

BOM = codecs.BOM_UTF8
EXPECTED = {"github": {"token": "abc"}, "name": "José"}
DOCUMENTS = {
    Yaml: ("conf.yaml", "github:\n  token: abc\nname: José\n"),
    Json: ("conf.json", '{"github": {"token": "abc"}, "name": "José"}\n'),
    Toml: ("conf.toml", 'name = "José"\n\n[github]\ntoken = "abc"\n'),
    Ini: ("conf.ini", "[DEFAULT]\nname = José\n\n[github]\ntoken = abc\n"),
    Csv: ("conf.csv", "key,value\ngithub.token,abc\nname,José\n"),
}
TEXT_PARSERS = list(DOCUMENTS)


@pytest.mark.parametrize("parser", TEXT_PARSERS, ids=lambda parser: parser.__name__)
def test_byte_order_mark_is_ignored(tmp_path, parser):
    name, text = DOCUMENTS[parser]
    plain, marked = tmp_path.joinpath(name), tmp_path.joinpath("bom-" + name)
    plain.write_bytes(text.encode("utf-8"))
    marked.write_bytes(BOM + text.encode("utf-8"))
    assert parser.load(plain) == EXPECTED
    assert parser.load(marked) == EXPECTED


def test_byte_order_mark_before_first_yaml_key(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_bytes(BOM + b"github:\n  token: abc\nAPP_DIR: ~/Apps\n")
    conf = Confease(path)
    assert conf["github.token"] == "abc"
    assert conf["APP_DIR"] == "~/Apps"


@pytest.mark.parametrize("parser", TEXT_PARSERS, ids=lambda parser: parser.__name__)
def test_other_encodings_are_rejected(tmp_path, parser):
    name, text = DOCUMENTS[parser]
    path = tmp_path.joinpath(name)
    path.write_bytes(text.encode("cp1252"))
    with pytest.raises(ValueError, match="not valid UTF-8") as caught:
        parser.load(path)
    assert str(path) in str(caught.value)
    assert "save it as UTF-8" in str(caught.value)
    assert isinstance(caught.value.__cause__, UnicodeDecodeError)


def test_error_reports_file_byte_offset(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_bytes(BOM + b"a: \xe9\n")
    with pytest.raises(ValueError, match=r"\(byte 6\)"):
        Yaml.load(path)


def test_rejected_load_keeps_previous_configuration(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("name: old\n", encoding="utf-8")
    conf = Confease(path)
    previous = conf._entries
    path.write_bytes("name: José\n".encode("cp1252"))
    with pytest.raises(ValueError, match="not valid UTF-8"):
        conf.load()
    assert conf._entries is previous
    assert conf["name"] == "old"


def test_layered_system_file_in_other_encoding_is_skipped(tmp_path, monkeypatch, isolated_xdg):
    site = tmp_path.joinpath("site")
    monkeypatch.setenv("XDG_CONFIG_DIRS", str(site))
    site.joinpath("myapp").mkdir(parents=True)
    site.joinpath("myapp", "config.yaml").write_bytes("port: 1\nname: José\n".encode("cp1252"))
    user = isolated_xdg["XDG_CONFIG_HOME"].joinpath("myapp")
    user.mkdir(parents=True)
    user.joinpath("config.yaml").write_text("own: 1\n", encoding="utf-8")
    with pytest.warns(ConfeaseWarning, match="not valid UTF-8"):
        conf = Confease.for_app("myapp")
    assert conf["port"] is None
    assert conf["own"] == 1


@pytest.mark.parametrize("parser", TEXT_PARSERS, ids=lambda parser: parser.__name__)
def test_save_keeps_existing_byte_order_mark(tmp_path, parser):
    name, text = DOCUMENTS[parser]
    path = tmp_path.joinpath(name)
    path.write_bytes(BOM + text.encode("utf-8"))
    conf = Confease(path, parser=parser)
    conf.set("extra", "ñ")
    conf.save()
    data = path.read_bytes()
    assert data.startswith(BOM)
    assert not data[len(BOM):].startswith(BOM)
    assert parser.load(path) == {**EXPECTED, "extra": "ñ"}


@pytest.mark.parametrize("parser", [*TEXT_PARSERS, Xml], ids=lambda parser: parser.__name__)
def test_new_files_have_no_byte_order_mark(tmp_path, parser):
    path = tmp_path.joinpath("conf" + parser.extensions[0])
    conf = Confease(path, parser=parser)
    conf.set("name", "José")
    conf.save()
    assert not path.read_bytes().startswith(BOM)
    assert parser.load(path)["name"] == "José"


def test_save_rejects_destination_in_other_encoding(tmp_path):
    path = tmp_path.joinpath("conf.yaml")
    path.write_text("name: old\n", encoding="utf-8")
    conf = Confease(path)
    conf.set("other", 1)
    previous = conf._entries
    original = "name: José\n".encode("cp1252")
    path.write_bytes(original)
    with pytest.raises(ValueError, match="not valid UTF-8"):
        conf.save()
    assert path.read_bytes() == original
    assert conf._entries is previous
    assert conf["other"] == 1
    assert not list(tmp_path.glob(".*"))


def test_edit_keeps_byte_order_mark(tmp_path, monkeypatch):
    path = tmp_path.joinpath("conf.yaml")
    path.write_bytes(BOM + b"github:\n  token: abc\n")
    conf = Confease(path)

    def edit(text, *, title, validator):
        assert text.startswith("﻿")
        edited = text + "name: José\n"
        assert validator(edited) is None
        return EditResult("accepted", edited)

    monkeypatch.setattr(conf.editor, "edit", edit)
    conf.edit_file()
    assert path.read_bytes() == BOM + "github:\n  token: abc\nname: José\n".encode()
    assert conf["github.token"] == "abc"
    assert conf["name"] == "José"


def test_xml_follows_its_encoding_declaration(tmp_path):
    path = tmp_path.joinpath("conf.xml")
    path.write_bytes("<?xml version='1.0' encoding='ISO-8859-1'?>\n"
                     '<config><entry key="name">José</entry></config>\n'.encode("latin-1"))
    assert Xml.load(path) == {"name": "José"}


def test_template_reset_copies_exact_bytes(tmp_path):
    template = tmp_path.joinpath("seed.yaml")
    content = BOM + "name: José\r\n".encode()
    template.write_bytes(content)
    path = tmp_path.joinpath("conf.yaml")
    conf = Confease(path, template=template)
    conf.reset()
    assert path.read_bytes() == content
    assert conf["name"] == "José"


LOCALE_SCRIPT = textwrap.dedent("""
    import codecs, locale, sys
    from pathlib import Path
    from confease import Csv, Ini, Json, Toml, Yaml

    if codecs.lookup(locale.getpreferredencoding(False)).name == "utf-8":
        print("utf-8 locale")
        sys.exit(3)
    root = Path(sys.argv[1])
    expected = {"github": {"token": "abc"}, "name": "Jos\\u00e9"}
    for parser in (Yaml, Json, Toml, Ini, Csv):
        path = root.joinpath("round" + parser.extensions[0])
        parser.save(path, expected)
        assert parser.load(path) == expected, parser.__name__
        marked = root.joinpath("bom" + parser.extensions[0])
        marked.write_bytes(codecs.BOM_UTF8 + path.read_bytes())
        assert parser.load(marked) == expected, parser.__name__
    print("ok")
""")


def test_non_utf8_locale_reads_utf8(tmp_path):
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LC_", "LANG"))}
    env.update(LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", PYTHONIOENCODING="ascii:backslashreplace")
    result = subprocess.run([sys.executable, "-c", LOCALE_SCRIPT, str(tmp_path)],
                            env=env, capture_output=True, text=True, check=False)
    if result.returncode == 3:
        pytest.skip("the interpreter reports a UTF-8 locale encoding under LC_ALL=C")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
