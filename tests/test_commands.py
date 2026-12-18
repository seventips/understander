"""Team commands."""

import json
import sys
import time
import unicodedata

import pyoxigraph as ox
import pytest

from tests.conftest import EXPECTED
from tests.test_limits import ROWS, SLOW
from tests.test_links import symlink
from understander import graph
from understander.cli import main

CALLS = json.loads((EXPECTED / "commands.json").read_text(encoding="utf-8"))
DEMO_COMMANDS = ["in-conflict", "open-acs", "open-replaced", "open-srs", "release-gaps"]
FOLDER = ".understander/commands"


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def write_command(project, name: str, text: str | bytes) -> None:
    path = project / FOLDER / name
    if isinstance(text, str):
        text = text.encode("utf-8")
    path.write_bytes(text)


def help_text(monkeypatch, capsys, folder, *args: str) -> tuple[str, str]:
    """Output and errors of a call that argparse ends with SystemExit, such as --help."""
    monkeypatch.chdir(folder)
    with pytest.raises(SystemExit):
        main(list(args))
    captured = capsys.readouterr()
    return captured.out, captured.err


def warning(file: str, problem: str) -> str:
    return f"Warning: {FOLDER}/{file} is not available as a command. {problem}\n"


# The help lists the team commands in their own group, with parameters and description


def test_help_lists_each_team_command_of_demo_project_with_description(
    project, monkeypatch, capsys
):
    out, err = help_text(monkeypatch, capsys, project, "--help")
    assert err == ""
    lines = " ".join(out.split())
    # Each command with its parameters in capitals
    usages = {"in-conflict": "in-conflict ID", "release-gaps": "release-gaps TAG"}
    for name in DEMO_COMMANDS:
        description = (project / FOLDER / f"{name}.rq").read_text(encoding="utf-8")
        first = description.splitlines()[0].removeprefix("# description: ")
        assert f"{usages.get(name, name)} {first}" in lines


def test_help_of_team_command_names_parameters_and_limits(project, monkeypatch, capsys):
    out, _err = help_text(monkeypatch, capsys, project, "in-conflict", "--help")
    assert out.startswith("usage: understander in-conflict")
    assert "ID of a document, for example A11Y/NFR-01" in out
    for option in ("--json", "--timeout", "--max-rows"):
        assert option in out


def test_help_with_percent_sign_in_description_prints_it(project, monkeypatch, capsys):
    # argparse formats help texts with %
    write_command(
        project,
        "share.rq",
        "# description: 100% done, such as X%20Y\n# param: id 50% of it\n"
        "SELECT ?id WHERE { ?id a u:Document }\n",
    )
    assert "100% done, such as X%20Y" in help_text(monkeypatch, capsys, project, "--help")[0]
    assert "50% of it" in help_text(monkeypatch, capsys, project, "share", "--help")[0]


@pytest.mark.parametrize("call", CALLS, ids=[" ".join([c["command"], *c["args"]]) for c in CALLS])
def test_team_command_json_gives_rows_of_reference(read_project, run, call):
    result = run(read_project, call["command"], *call["args"], "--json")
    assert (result.code, result.err) == (0, "")
    data = json.loads(result.out)
    expected = call["result"]
    assert data["head"] == expected["head"]

    def rows(bindings):
        return sorted(json.dumps(b, sort_keys=True) for b in bindings)

    assert rows(data["results"]["bindings"]) == rows(expected["results"]["bindings"])


def test_text_parameter_is_literal_and_output_is_table_of_short_forms(read_project, run):
    result = run(read_project, "release-gaps", "release-1")
    assert (result.code, result.err) == (0, "")
    assert result.out == "| tag | document |\n|---|---|\n| release-1 | A11Y/FR-02 |\n"


def test_team_command_without_rows_prints_no_results(read_project, run):
    assert run(read_project, "release-gaps", "release-9").out == "No results.\n"


# A wrong number of arguments, an unknown ID or a part as a document parameter ends the call
# with exit code 2


@pytest.mark.parametrize(
    "args", [["in-conflict"], ["in-conflict", "A11Y/NFR-01", "x"], ["open-srs", "x"]]
)
def test_team_command_with_wrong_number_of_arguments_ends_with_2(
    read_project, monkeypatch, capsys, args
):
    monkeypatch.chdir(read_project)
    with pytest.raises(SystemExit) as info:
        main(args)
    assert info.value.code == 2
    assert capsys.readouterr().out == ""


def test_team_command_with_unknown_id_ends_with_2(read_project, run):
    result = run(read_project, "in-conflict", "A11Y/XX-99")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "No document has the ID or the name 'A11Y/XX-99'.\n"
        "Name a document with its ID or with the name of its file without .md, as in a link.\n"
        "`understander list` shows the IDs of all documents.\n"
    )


def test_team_command_with_part_as_document_parameter_ends_with_2(read_project, run):
    result = run(read_project, "in-conflict", "A11Y/SR-01#ac-1")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "A11Y/SR-01#ac-1 is a part of A11Y/SR-01. `id` takes the ID of a document.\n"
    )


# A broken file of a team command, or one that leads outside the project folder, is reported
# with its name, and the other commands stay usable


BROKEN = [
    (
        "Open-Items.rq",
        "# description: x\nSELECT ?s WHERE { ?s ?p ?o }\n",
        (
            "The name of a command consists of lowercase letters a to z, digits and hyphens "
            "and starts with a letter."
        ),
    ),
    (
        "ask.rq",
        "# description: x\nSELECT ?s WHERE { ?s ?p ?o }\n",
        "ask is a standard command of understander.",
    ),
    (
        "visualize.rq",
        "# description: x\nASK { ?s ?p ?o }\n",
        "visualize is a standard command of understander.",
    ),
    ("empty.rq", "", "The line # description: is missing."),
    ("no-text.rq", "# description:\nASK { ?s ?p ?o }\n", "The line # description: is missing."),
    (
        "bad-name.rq",
        "# description: x\n# param: ?id x\nSELECT ?id WHERE { ?id ?p ?o }\n",
        "The parameter name ?id is no valid name of a SPARQL variable, such as id.",
    ),
    (
        "no-name.rq",
        "# description: x\n# param:\nSELECT ?s WHERE { ?s ?p ?o }\n",
        "A line # param: has no name.",
    ),
    (
        "twice.rq",
        "# description: x\n# param: id first\n# param: id second\nSELECT ?id WHERE { ?id ?p ?o }\n",
        "The parameter id has more than one line # param:.",
    ),
    (
        "late.rq",
        "SELECT ?s WHERE { ?s ?p ?o }\n# description: x\n",
        "The line # description: is missing.",
    ),
    (
        "latin.rq",
        "# description: Pr\xfcfung\nASK {}\n".encode("latin-1"),
        "The file is not saved as UTF-8.",
    ),
]


@pytest.mark.parametrize(("file", "text", "problem"), BROKEN, ids=[b[0] for b in BROKEN])
def test_broken_file_is_reported_with_name_and_others_stay_usable(
    read_project, run, file, text, problem
):
    write_command(read_project, file, text)
    result = run(read_project, "release-gaps", "release-1")
    assert result.err == warning(file, problem)
    assert (result.code, result.out.splitlines()[-1]) == (0, "| release-1 | A11Y/FR-02 |")


def test_broken_file_is_missing_in_help(project, monkeypatch, capsys):
    write_command(project, "no-text.rq", "SELECT ?s WHERE { ?s ?p ?o }\n")
    out, err = help_text(monkeypatch, capsys, project, "--help")
    assert "no-text" not in out
    assert err == warning("no-text.rq", "The line # description: is missing.")


def test_team_command_linked_outside_project_is_warning_and_others_run(read_project, run, tmp_path):
    outside = tmp_path / "outside.rq"
    outside.write_text("# description: x\nASK { ?s ?p ?o }\n", encoding="utf-8")
    link = read_project / FOLDER / "linked.rq"
    symlink(link, outside)
    result = run(read_project, "open-srs")
    assert result.err == warning(
        "linked.rq", f"It leads to {outside.resolve()}, outside the project folder."
    )
    assert result.code == 0


def test_commands_folder_that_is_a_file_is_warning(project, run):
    # The demo project has the folder; a project with a file of that name
    commands = project / FOLDER
    for path in commands.iterdir():
        path.unlink()
    commands.rmdir()
    commands.write_text("", encoding="utf-8")
    result = run(project, "read")
    assert result.code == 0
    assert result.err.startswith(f"Warning: {FOLDER} cannot be read: ")


@pytest.mark.parametrize(
    ("file", "text"),
    [
        ("bom.rq", b"\xef\xbb\xbf# description: x\r\n# param: id\tx\r\nASK { ?id ?p ?o }\r\n"),
        ("star.rq", b"# description: x\n# param: id x\nSELECT * WHERE { ?id ?p ?o }\n"),
        # A header line is a comment line, also without space after #
        ("nospace.rq", b"#description: x\n#param: id x\nASK { ?id ?p ?o }\n"),
        # The key ends at the first colon
        (
            "colon.rq",
            b"# description: List: open\n# param: id A document: its id\nASK { ?id ?p ?o }\n",
        ),
        ("param-first.rq", b"# param: id x\n# description: x\nASK { ?id ?p ?o }\n"),
    ],
)
def test_file_with_variant_of_header_or_select_star_is_command(read_project, run, file, text):
    write_command(read_project, file, text)
    result = run(read_project, file.removesuffix(".rq"), "A11Y/NFR-01")
    assert (result.code, result.err) == (0, "")


def test_folder_with_suffix_of_command_file_is_skipped(read_project, run):
    # a.rq sorts before the files of the demo project
    (read_project / FOLDER / "a.rq").mkdir()
    result = run(read_project, "open-srs")
    assert (result.code, result.err) == (0, "")


def test_comment_in_query_is_no_header_line(read_project, run):
    # Header lines stand before the first line of the query
    write_command(
        read_project,
        "commented.rq",
        "\n# description: x\n\n# param: id x\nSELECT ?id WHERE {\n"
        "  # param: other x\n  ?id ?p ?o\n}\n",
    )
    result = run(read_project, "commented", "A11Y/NFR-01")
    assert (result.code, result.err) == (0, "")


@pytest.mark.parametrize(
    ("query", "output"),
    [
        ("ASK { ?id ?p ?o }", "true\n"),
        ("CONSTRUCT { ?id a u:Thing } WHERE { ?id ?p ?o }", "a u:Thing"),
        ("DESCRIBE ?id", "u:document"),
    ],
)
def test_team_command_with_ask_construct_or_describe_prints_like_ask(
    read_project, run, query, output
):
    # Each kind of query, with the output of ask
    write_command(read_project, "kind.rq", f"# description: x\n# param: id x\n{query}\n")
    result = run(read_project, "kind", "A11Y/NFR-01")
    assert (result.code, result.err) == (0, "")
    assert output in result.out


def test_slow_team_command_holds_up_no_other_call(read_project, run, monkeypatch):
    # understander runs no query of a team command before it is called. pyoxigraph
    # evaluates ASK and a query with ORDER BY or GROUP BY when it prepares it. Each query of a
    # command reaches pyoxigraph through graph.query.
    values = " ".join(str(i) for i in range(400))
    where = (
        f"VALUES ?a {{ {values} }} VALUES ?b {{ {values} }} VALUES ?c {{ {values} }} "
        "OPTIONAL { ?id ?x ?y } FILTER(?a + ?b + ?c < 0)"
    )
    queries = {
        "slow-ask": f"ASK {{ {where} }}",
        "slow-order": f"SELECT ?id WHERE {{ {where} }} ORDER BY ?a",
        "slow-group": f"SELECT ?id (COUNT(*) AS ?n) WHERE {{ {where} }} GROUP BY ?id",
        "slow-construct": f"CONSTRUCT {{ ?id ?x ?y }} WHERE {{ {where} }} ORDER BY ?a",
    }
    for name, query in queries.items():
        write_command(read_project, f"{name}.rq", f"# description: x\n# param: id x\n{query}\n")
    texts = []
    query = graph.query

    def recorded(store, config, text, substitutions=None):
        texts.append(text)
        return query(store, config, text, substitutions)

    monkeypatch.setattr(graph, "query", recorded)
    result = run(read_project, "open-srs")
    assert (result.code, result.err) == (0, "")
    assert texts
    assert not any(where in text for text in texts)


NO_VALUE = [
    (
        "params",
        "# param: other x\nselect ?s where { ?id ?p ?other }",
        ["A11Y/NFR-01", "A11Y/FR-01"],
    ),
    ("sub", "SELECT ?s WHERE { { SELECT ?id ?s WHERE { ?id ?p ?s } } }", ["A11Y/NFR-01"]),
    ("filter", "ASK { ?x ?p ?o FILTER(?x = ?id) }", ["A11Y/NFR-01"]),
    ("minus", "SELECT ?s WHERE { ?s ?p ?o MINUS { ?id ?p ?o } }", ["A11Y/NFR-01"]),
    ("template", "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o FILTER(?s != ?id) }", ["A11Y/NFR-01"]),
]


@pytest.mark.parametrize(("name", "query", "args"), NO_VALUE, ids=[n[0] for n in NO_VALUE])
def test_parameter_without_value_is_command_and_its_call_ends_with_2(
    read_project, run, name, query, args
):
    # Whether pyoxigraph can set a value shows when the command is called
    write_command(read_project, f"{name}.rq", f"# description: x\n# param: id x\n{query}\n")
    assert run(read_project, "open-srs").err == ""
    result = run(read_project, name, *args)
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(
        f"understander cannot set the arguments in the query of {FOLDER}/{name}.rq: The SPARQL "
        "query does not contains variable ?"
    )
    assert result.err.endswith(
        "In a SELECT query the variable of each parameter stands in the SELECT line, in ASK and "
        "CONSTRUCT the WHERE clause binds it, in DESCRIBE it follows DESCRIBE.\n"
    )


def test_file_in_nfd_matches_text_in_nfc(project, run, monkeypatch, capsys):
    # The file is read in NFC, so a literal in NFD finds the title in NFC
    (project / "wiki" / "concepts" / "raw" / "conformance.md").write_text(
        "---\ntitle: Konformität mit WCAG 2.2\n---\n", encoding="utf-8"
    )
    run(project, "read")
    text = '# description: Prüfung\nASK { ?d u:title "Konformität mit WCAG 2.2" }\n'
    write_command(project, "nfd.rq", unicodedata.normalize("NFD", text))
    assert run(project, "nfd").out == "true\n"
    out, _err = help_text(monkeypatch, capsys, project, "--help")
    assert "Prüfung" in out


# Errors of the query and limits


def test_team_command_with_invalid_query_ends_with_2_and_names_file(read_project, run):
    # understander parses the query only when the command is called. The lines count in the
    # whole file, and the message of the parser always follows.
    text = "# description: x\n# param: id x\nSELECT ?id WHERE { ?id ?p ?o } LIMIT x\n"
    write_command(read_project, "broken.rq", text)
    result = run(read_project, "broken", "A11Y/NFR-01")
    with pytest.raises(SyntaxError) as error:
        ox.Store().query(text)
    assert (result.code, result.out, result.err) == (
        2,
        "",
        (
            f"The query in {FOLDER}/broken.rq contains an error at or before line 3, column 38.\n"
            f"Message of the SPARQL parser: {error.value}\n"
        ),
    )


def test_team_command_with_service_ends_with_2(read_project, run):
    write_command(
        read_project,
        "remote.rq",
        "# description: x\n# param: id x\n"
        "SELECT ?id WHERE { SERVICE <http://127.0.0.1:9/sparql> { ?id ?p ?o } }\n",
    )
    result = run(read_project, "remote", "A11Y/NFR-01")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "`understander remote` blocks SERVICE to keep queries local. If a prefix contains "
        "SERVICE, rename the prefix and its uses.\n"
    )


def test_team_command_over_max_rows_ends_with_2(read_project, run):
    write_command(read_project, "many.rq", f"# description: x\nSELECT ?i WHERE {{ {ROWS} }}\n")
    assert run(read_project, "many").code == 0
    result = run(read_project, "many", "--max-rows", "9999")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "The result has more than 9999 rows. `understander many` prints no result. Add LIMIT to "
        "the query or set another limit with --max-rows.\n"
    )


def test_team_command_longer_than_timeout_ends_with_2(read_project, run):
    write_command(read_project, "slow.rq", f"# description: x\n{SLOW}\n")
    start = time.monotonic()
    result = run(read_project, "slow", "--timeout", "1")
    assert time.monotonic() - start < 10
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith("The query did not finish within 1 second.")


def test_team_command_with_language_de_warns_in_german(german_project, run):
    write_command(german_project, "ask.rq", "# description: x\nASK {}\n")
    run(german_project, "read")
    result = run(german_project, "in-conflict", "A11Y/SR-01#ac-1")
    assert result.err == (
        f"Warnung: {FOLDER}/ask.rq steht nicht als Befehl zur Verfügung. ask ist ein "
        "Standardbefehl von understander.\n"
        "A11Y/SR-01#ac-1 ist ein Teil von A11Y/SR-01. `id` erwartet die Kennung eines Dokuments.\n"
    )
    write_command(
        german_project, "minus.rq", "# description: x\n# param: id x\nASK { MINUS { ?id ?p ?o } }\n"
    )
    result = run(german_project, "minus", "A11Y/SR-01")
    assert result.err.split(":", 1)[1].startswith(
        f" {FOLDER}/ask.rq steht nicht als Befehl zur Verfügung. ask ist ein Standardbefehl von "
        "understander.\nunderstander kann die Argumente nicht in die Abfrage von "
        f"{FOLDER}/minus.rq einsetzen: "
    )
    assert result.err.endswith(
        "In einer SELECT-Abfrage steht die Variable jedes Parameters in der SELECT-Zeile, in ASK "
        "und CONSTRUCT bindet sie der WHERE-Teil, in DESCRIBE folgt sie auf DESCRIBE.\n"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="chmod does not remove read access there")
def test_unreadable_file_is_warning(read_project, run):
    path = read_project / FOLDER / "locked.rq"
    path.write_text("# description: x\nASK {}\n", encoding="utf-8")
    path.chmod(0)
    try:
        result = run(read_project, "open-srs")
    finally:
        path.chmod(0o644)
    assert result.code == 0
    assert result.err.startswith(f"Warning: {FOLDER}/locked.rq is not available as a command. ")
    assert "It cannot be read: " in result.err
    assert "Permission denied" in result.err


def test_external_command_folder_is_skipped_before_listing(project, monkeypatch, capsys):
    folder = project / FOLDER
    outside = project.parent / "other-commands"
    folder.rename(outside)
    symlink(folder, outside)
    output, warning_text = help_text(monkeypatch, capsys, project, "--help")
    assert (
        warning_text
        == f"Warning: {FOLDER} leads outside the project folder. Its commands are skipped.\n"
    )
    assert "open-acs" not in output
