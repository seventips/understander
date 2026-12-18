"""Control characters in outputs."""

import json

import pyoxigraph as ox
import pytest

from understander.core import escaped, printable

BACKSLASH = chr(92)
RAW = "wiki/concepts/raw"
# ESC, CR, DEL and U+009B (CSI of C1) between letters
TEXT = "A\x1bB\rC\x7fD\x9bE"
SHOWN = "A" + "".join(BACKSLASH + x for x in ("x1bB", "x0dC", "x7fD", "x9bE"))


def u(code: str) -> str:
    return BACKSLASH + "u" + code


IN_JSON = f"A{u('001b')}B{u('000d')}C{u('007f')}D{u('009b')}E"
# The YAML key holds the same characters as escapes of a double-quoted scalar
YAML_KEY = '"A' + "".join(BACKSLASH + x for x in ("x1bB", "rC", "x7fD", "x9bE")) + '"'


@pytest.fixture
def control_project(project, run):
    path = project / RAW / "steuer.md"
    path.write_text(
        f"---\n{YAML_KEY}: '[[accessibility-concept]]'\n---\n# {TEXT}\n",
        encoding="utf-8",
        newline="\n",
    )
    run(project, "read")
    return project


TITLE = f"SELECT ?t WHERE {{ <doc/{RAW}/steuer> u:title ?t }}"


def test_ask_table_shows_control_characters_as_hex_escapes(control_project, run):
    result = run(control_project, "ask", TITLE)
    assert result.out == f"| t |\n|---|\n| {SHOWN} |\n"


def test_ask_terminal_table_counts_escapes_for_column_width(control_project, run, monkeypatch):
    monkeypatch.setattr("understander.cli.commands.ask.stdout_is_terminal", lambda: True)
    result = run(control_project, "ask", TITLE)
    assert result.out == f"t\n{'-' * len(SHOWN)}\n{SHOWN}\n"


def test_check_finding_shows_control_characters_as_hex_escapes(control_project, run):
    lines = run(control_project, "check").out.splitlines()
    assert (
        f"E-FIELD-UNKNOWN {RAW}/steuer.md:1 The field '{SHOWN}' is not a relation in "
        "understander.yml. The link is ignored."
    ) in lines


def test_check_json_writes_control_characters_as_unicode_escapes(control_project, run):
    out = run(control_project, "check", "--json").out
    assert f"'{IN_JSON}'" in out
    messages = [f["message"] for f in json.loads(out)]
    assert any(f"'{TEXT}'" in m for m in messages)


def test_ask_json_writes_control_characters_as_unicode_escapes(control_project, run):
    out = run(control_project, "ask", "--json", TITLE).out
    assert f'"value": "{IN_JSON}"' in out
    assert json.loads(out)["results"]["bindings"][0]["t"]["value"] == TEXT


def test_ask_turtle_writes_control_characters_as_unicode_escapes(control_project, run):
    query = (
        f"CONSTRUCT {{ <doc/{RAW}/steuer> u:title ?t }} WHERE {{ <doc/{RAW}/steuer> u:title ?t }}"
    )
    out = run(control_project, "ask", query).out
    assert f'"{IN_JSON}"' in out
    store = ox.Store()
    store.load(out, format=ox.RdfFormat.TURTLE)
    assert [q.object.value for q in store] == [TEXT]


def test_graph_ttl_keeps_text_as_in_file(control_project):
    store = ox.Store()
    store.load(
        path=str(control_project / ".understander/local/graph.ttl"), format=ox.RdfFormat.TURTLE
    )
    assert ox.Literal(TEXT) in {q.object for q in store}


def test_message_with_control_character_in_file_name_shows_hex_escape(project, run):
    run(project, "read")
    result = run(project, "ask", "--file", "a\x7fb.rq")
    assert result.err == f"The query file a{BACKSLASH}x7fb.rq does not exist.\n"


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (
            "a\x00b\x08c\x0bd\x1fe",
            "a" + BACKSLASH + "x00b" + BACKSLASH + "x08c" + BACKSLASH + "x0bd" + BACKSLASH + "x1fe",
        ),
        ("\x7f\x80\x85\x9f", "".join(BACKSLASH + x for x in ("x7f", "x80", "x85", "x9f"))),
        ("tab\tand\nline", "tab\tand\nline"),
        ("\xa0ä日", "\xa0ä日"),
    ],
)
def test_printable_writes_control_characters_except_tab_and_line_feed(text, shown):
    assert printable(text) == shown


@pytest.mark.parametrize(
    ("text", "result"),
    [
        (f'"{u("001B")}"', f'"{u("001b")}"'),
        (f'"{BACKSLASH}r{BACKSLASH}b{BACKSLASH}f"', f'"{u("000d")}{u("0008")}{u("000c")}"'),
        ('"\x7f\x9b"', f'"{u("007f")}{u("009b")}"'),
        (f'"{BACKSLASH}{BACKSLASH}r"', f'"{BACKSLASH}{BACKSLASH}r"'),
        (f'"{BACKSLASH}{BACKSLASH}u001B"', f'"{BACKSLASH}{BACKSLASH}u001B"'),
        (f'"{u("00E9")} {u("0041")}"', f'"{u("00E9")} {u("0041")}"'),
        (
            f'"{BACKSLASH}n{BACKSLASH}t{BACKSLASH}""\n\t',
            f'"{BACKSLASH}n{BACKSLASH}t{BACKSLASH}""\n\t',
        ),
        (f"<a> <b> o:x{BACKSLASH}.y .", f"<a> <b> o:x{BACKSLASH}.y ."),
    ],
)
def test_escaped_writes_control_characters_as_unicode_escapes(text, result):
    assert escaped(text) == result
