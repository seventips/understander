"""understander ask."""

import json
from pathlib import Path

import pyoxigraph as ox
import pytest

from understander import commands, core
from understander.cli.commands import ask
from understander.cli.output import display_width, markdown_table, text_table

LOCAL = Path(".understander/local")
DERIVES = "SELECT ?fr WHERE { ?fr o:derives-from <A11Y/SR-01> } ORDER BY ?fr"


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def test_ask_select_to_file_or_pipe_prints_markdown_table(read_project, run):
    result = run(read_project, "ask", DERIVES)
    assert result.code == 0
    lines = result.out.splitlines()
    assert lines[:2] == ["| fr |", "|---|"]
    assert "| A11Y/FR-01 |" in lines[2:]


def test_ask_select_in_terminal_prints_aligned_columns(read_project, run, monkeypatch):
    monkeypatch.setattr(ask, "stdout_is_terminal", lambda: True)
    result = run(read_project, "ask", DERIVES)
    assert result.code == 0
    lines = result.out.splitlines()
    assert lines[:3] == ["fr", "-" * len("A11Y/NFR-01"), "A11Y/FR-01"]
    assert "A11Y/NFR-01" in lines


def test_ask_select_without_rows_prints_no_results(read_project, run):
    result = run(read_project, "ask", "SELECT ?x WHERE { ?x o:derives-from <A11Y/NONE> }")
    assert result.code == 0
    assert result.out == "No results.\n"


def test_ask_select_with_json_prints_sparql_results_json(read_project, run):
    result = run(read_project, "ask", DERIVES, "--json")
    data = json.loads(result.out)
    assert data["head"] == {"vars": ["fr"]}
    [first, *_] = data["results"]["bindings"]
    assert first["fr"] == {"type": "uri", "value": "https://example.org/simulation/A11Y/FR-01"}


@pytest.mark.parametrize("order", ["ASC(?fr)", "DESC(?fr)"])
def test_ask_select_with_order_by_keeps_order_of_query(read_project, run, order):
    query = f"SELECT ?fr WHERE {{ ?fr o:derives-from <A11Y/SR-01> }} ORDER BY {order}"
    for args in (("--json",), ()):
        result = run(read_project, "ask", query, *args)
        if args:
            bindings = json.loads(result.out)["results"]["bindings"]
            values = [row["fr"]["value"].rsplit("/", 2)[-2:] for row in bindings]
            values = ["/".join(value) for value in values]
        else:
            values = [line.strip("| ") for line in result.out.splitlines()[2:]]
        assert len(values) > 1
        assert values == sorted(values, reverse=order.startswith("DESC"))


@pytest.mark.parametrize(("json_flag", "expected"), [((), "true\n"), (("--json",), None)])
def test_ask_ask_query_prints_boolean(read_project, run, json_flag, expected):
    result = run(read_project, "ask", "ASK { ?fr o:derives-from <A11Y/SR-01> }", *json_flag)
    assert result.code == 0
    if expected:
        assert result.out == expected
    else:
        assert json.loads(result.out) == {"head": {}, "boolean": True}


def test_ask_construct_prints_turtle_with_prefixes(read_project, run):
    query = (
        "CONSTRUCT { ?fr o:derives-from <A11Y/SR-01> } WHERE { ?fr o:derives-from <A11Y/SR-01> }"
    )
    result = run(read_project, "ask", query)
    assert result.code == 0
    for prefix in ("u", "o", "rdfs", "xsd"):
        assert f"@prefix {prefix}: <" in result.out
    assert "o:derives-from" in result.out
    # The Turtle of pyoxigraph ends with a line break, ask adds none
    assert result.out.endswith(" .\n")
    assert not result.out.endswith("\n\n")


def test_ask_construct_without_triples_prints_nothing(read_project, run):
    result = run(read_project, "ask", "CONSTRUCT WHERE { ?s o:none ?o }")
    assert (result.code, result.out) == (0, "")


@pytest.mark.parametrize(
    "update",
    [
        "INSERT DATA { <A11Y/X> o:derives-from <A11Y/SR-01> }",
        "DELETE WHERE { ?s ?p ?o }",
        "LOAD <https://example.org/data.ttl>",
        # After blank space and comment lines, in any case, also when the parser fails
        "\n  # remove all\n\tclear all",
        "WITH <x> DELETE { ?s ?p ?o } WHERE { ?s ?p",
    ],
)
def test_ask_update_ends_with_2_and_keeps_graph(read_project, run, update):
    graph = (read_project / LOCAL / "graph.ttl").read_bytes()
    result = run(read_project, "ask", update)
    # Only the sentence about updates, also with --verbose
    assert (result.code, result.err) == (2, UPDATE_MESSAGE + "\n")
    assert run(read_project, "ask", "--verbose", update).err == result.err
    assert (read_project / LOCAL / "graph.ttl").read_bytes() == graph


# The position of the error, the message of the parser with --verbose


UPDATE_MESSAGE = (
    "`understander ask` runs SELECT, ASK, CONSTRUCT and DESCRIBE queries. Updates such as "
    "INSERT and DELETE are not allowed."
)
VERBOSE_HINT = "With --verbose, `ask` shows the message of the SPARQL parser."


def parser_error(query: str) -> str:
    with pytest.raises(SyntaxError) as error:
        ox.Store().query(query)
    return str(error.value)


@pytest.mark.parametrize(
    ("query", "line", "column"),
    [
        ("SELECT ?s WHERE { ?s ?p }", 1, 26),
        ("# all documents\nPREFIX x: <https://example.org/>\nSELECT ?s WHERE {", 3, 18),
        # A word of an update inside the query is no start of an update
        ("SELECT ?s WHERE { ?s ?p ?o } DELETE", 1, 36),
        # The column counts characters, an umlaut like any other letter
        ("SELECT ?ä WHERE { ?ä ?p ?o } LIMIT x", 1, 36),
        # A text that ends with its first word goes to the parser
        ("SELECT", 1, 7),
        # Only space, tab and line breaks at the end are blank space of SPARQL
        ("ASK {}\x0b", 1, 8),
    ],
)
def test_ask_invalid_query_names_line_and_column(read_project, run, query, line, column):
    result = run(read_project, "ask", query)
    position = f"The query contains an error at or before line {line}, column {column}."
    assert (result.code, result.out, result.err) == (2, "", f"{position} {VERBOSE_HINT}\n")
    verbose = run(read_project, "ask", "--verbose", query)
    parser = f"Message of the SPARQL parser: {parser_error(query)}"
    assert (verbose.code, verbose.err) == (2, f"{position}\n{parser}\n")


@pytest.mark.parametrize(
    ("content", "position"),
    [
        (b"SELECT ?s WHERE { ?s ?p }", "line 1, column 26"),
        (b"# all\r\nSELECT ?s WHERE { ?s ?p ?o } x", "line 2, column 31"),
        # The parser reads the query without the blank space at its end
        (b"# description: Bad\nSELECT WHERE\n", "line 2, column 13"),
        (b"# description: Bad\r\nSELECT WHERE\r\n", "line 2, column 13"),
        (b"SELECT WHERE \t\r\n\n", "line 1, column 13"),
    ],
)
@pytest.mark.parametrize("prefix", [b"", b"\xef\xbb\xbf"], ids=["utf-8", "bom"])
def test_ask_file_with_invalid_query_names_position_in_file(
    read_project, run, prefix, content, position
):
    # The position counts in the file, without the BOM
    (read_project / "query.rq").write_bytes(prefix + content)
    result = run(read_project, "ask", "--file", "query.rq")
    message = f"The query contains an error at or before {position}. {VERBOSE_HINT}\n"
    assert (result.code, result.err) == (2, message)


@pytest.mark.parametrize(
    "arguments",
    [[""], ["  # only a comment\n"], ["--file", "query.rq"], ["--verbose", "--file", "query.rq"]],
)
@pytest.mark.parametrize("content", [b"", b"\xef\xbb\xbf# only a comment\r\n\r\n"])
def test_ask_empty_query_ends_with_2_before_parser(read_project, run, arguments, content):
    (read_project / "query.rq").write_bytes(content)
    result = run(read_project, "ask", *arguments)
    assert (result.code, result.out, result.err) == (2, "", "The query is empty.\n")


@pytest.mark.parametrize(
    ("error", "verbose", "message"),
    [
        (
            "error at 12:3: expected x",
            False,
            f"The query contains an error at or before line 12, column 3. {VERBOSE_HINT}",
        ),
        # Another start of the message of the parser gives the message without position
        ("the parser says error at 1:2", False, f"The query contains an error. {VERBOSE_HINT}"),
        (
            "the parser says error at 1:2",
            True,
            (
                "The query contains an error.\n"
                "Message of the SPARQL parser: the parser says error at 1:2"
            ),
        ),
    ],
)
def test_ask_syntax_message_names_position_from_start_of_error(error, verbose, message):
    assert core.ask_syntax_message(error, verbose=verbose) == message


@pytest.mark.parametrize(
    ("error", "first"),
    [
        (
            "error at 3:12: expected x",
            "The query in TEAM/x.rq contains an error at or before line 3, column 12.",
        ),
        ("expected x at error at 3:12", "The query in TEAM/x.rq contains an error."),
    ],
)
def test_team_syntax_message_always_has_message_of_parser(error, first):
    command = commands.TeamCommand(name="x", description="", params=(), query="", file="TEAM/x.rq")
    message = core.team_syntax_message(command, error)
    assert message == f"{first}\nMessage of the SPARQL parser: {error}"


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("DROP ALL", UPDATE_MESSAGE),
        ("# nothing\n", "The query is empty."),
        (
            "SELECT ?s WHERE { ?s ?p }",
            "The query contains an error at or before line 1, column 26.\n"
            "Message of the SPARQL parser: " + parser_error("SELECT ?s WHERE { ?s ?p }"),
        ),
        (
            "SELECT ?s\r\nWHERE {\r\n",
            "The query contains an error at or before line 2, column 8.\n"
            "Message of the SPARQL parser: " + parser_error("SELECT ?s\r\nWHERE {"),
        ),
    ],
)
def test_ask_sparql_tool_names_error_like_ask_verbose(read_project, run, query, message):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    result = call(read_project, "ask_sparql", {"query": query})
    assert (result.is_error, texts(result)) == (True, [message])
    assert run(read_project, "ask", "--verbose", query).err == message + "\n"


@pytest.mark.parametrize("suffix", [b"\r\n", b" # comment\n\t\n"], ids=["crlf", "comment"])
@pytest.mark.parametrize("prefix", [b"", b"\xef\xbb\xbf"], ids=["utf-8", "bom"])
def test_ask_file_reads_query_from_file(read_project, run, prefix, suffix):
    (read_project / "query.rq").write_bytes(prefix + DERIVES.encode("utf-8") + suffix)
    result = run(read_project, "ask", "--file", "query.rq")
    assert result.code == 0
    assert "| A11Y/FR-01 |" in result.out


def test_ask_file_missing_ends_with_2(read_project, run):
    result = run(read_project, "ask", "--file", "missing.rq")
    assert result.code == 2
    assert "missing.rq does not exist" in result.err


def test_ask_file_not_in_utf8_ends_with_2(read_project, run):
    (read_project / "query.rq").write_bytes("# Größe\nASK { ?s ?p ?o }".encode("latin-1"))
    result = run(read_project, "ask", "--file", "query.rq")
    assert result.code == 2
    assert "query.rq is not saved as UTF-8" in result.err


@pytest.mark.parametrize("args", [(), ("ASK { ?s ?p ?o }", "--file", "query.rq")])
def test_ask_without_or_with_two_queries_ends_with_2(read_project, run, args):
    with pytest.raises(SystemExit) as info:
        run(read_project, "ask", *args)
    assert info.value.code == 2


def test_ask_without_graph_ends_with_2(project, run):
    result = run(project, "ask", DERIVES)
    assert result.code == 2
    assert "Run `understander read` first" in result.err


def test_ask_table_shows_prefixed_names_and_unbound_value_as_empty_cell(read_project, run):
    query = "SELECT ?p ?u ?none WHERE { VALUES (?p ?u ?none) { (o:derives-from u:title UNDEF) } }"
    assert run(read_project, "ask", query).out.splitlines()[2] == "| o:derives-from | u:title |  |"


# SPARQL 1.2: a triple term, nested in a second one as object, with the literal
# Größe "✓" \ x
TRIPLE_TERM = (
    "SELECT ?t WHERE { BIND(TRIPLE(<A11Y/FR-01>, u:title, TRIPLE(<A11Y/FR-01>, o:derives-from, "
    r"""'Größe "✓" \\ x')) AS ?t) }"""
)


def test_ask_table_shows_triple_term_with_short_forms(read_project, run, monkeypatch):
    # A literal in a triple term stands in quotes, with a backslash before " and \
    expected = r'<<( A11Y/FR-01 u:title <<( A11Y/FR-01 o:derives-from "Größe \"✓\" \\ x" )>> )>>'
    result = run(read_project, "ask", TRIPLE_TERM)
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines()[2] == f"| {expected} |"
    monkeypatch.setattr(ask, "stdout_is_terminal", lambda: True)
    assert run(read_project, "ask", TRIPLE_TERM).out.splitlines()[2] == expected


def test_ask_json_shows_triple_term_as_in_sparql_1_2(read_project, run):
    def iri(local: str) -> dict:
        return {"type": "uri", "value": "https://example.org/simulation/" + local}

    title = {"type": "uri", "value": "https://example.org/understander#title"}
    inner = {"subject": iri("A11Y/FR-01"), "predicate": iri("onto#derives-from")}
    inner["object"] = {"type": "literal", "value": 'Größe "✓" \\ x'}
    outer = {"subject": iri("A11Y/FR-01"), "predicate": title}
    outer["object"] = {"type": "triple", "value": inner}
    result = run(read_project, "ask", TRIPLE_TERM, "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out)["results"]["bindings"] == [
        {"t": {"type": "triple", "value": outer}}
    ]


def test_ask_with_unicode_literal_prints_it(read_project, run):
    result = run(read_project, "ask", 'SELECT ?x WHERE { BIND ("Größe ✓" AS ?x) }')
    assert result.out.splitlines()[2] == "| Größe ✓ |"


def test_markdown_table_with_pipe_and_line_break_escapes_cells():
    lines = markdown_table(["a", "b"], [["x|y", "1\n2"], ["", "z"]])
    assert lines == ["| a | b |", "|---|---|", "| x\\|y | 1<br>2 |", "|  | z |"]


def test_text_table_with_values_of_different_length_aligns_columns():
    lines = text_table(["id", "title"], [["A11Y/FR-01", "Größe"], ["X", "ab"]])
    assert lines == [
        "id          title",
        "----------  -----",
        "A11Y/FR-01  Größe",
        "X           ab",
    ]


def test_text_table_with_pipe_line_break_and_unbound_value_keeps_one_line_per_row():
    lines = text_table(["a", "b"], [["x|y", "1\n2"], ["", "z"]])
    assert lines == ["a    b", "---  ---", "x|y  1 2", "     z"]


def test_text_table_with_wide_and_combining_characters_aligns_by_terminal_columns():
    # "u" with a combining diaeresis, as macOS stores ü in file names
    lines = text_table(["a", "b"], [["日本", "x"], ["u\u0308ber", "y"]])
    assert lines == ["a     b", "----  -", "日本  x", "u\u0308ber  y"]


@pytest.mark.parametrize(
    ("text", "width"),
    [
        ("", 0),
        ("Größe", 5),
        ("u\u0308", 1),
        ("日本", 4),
        ("a\u200bb", 2),
        ("✓", 1),
        # An enclosing mark (category Me) and a fullwidth letter (East Asian width F)
        ("a" + chr(0x20DD), 1),
        (chr(0xFF21), 2),
    ],
)
def test_display_width_of_text_counts_terminal_columns(text, width):
    assert display_width(text) == width


# A backslash, so that the escapes below stay escapes in this file
BACKSLASH = chr(92)
SERVICE_MESSAGE = (
    "`understander ask` blocks SERVICE to keep queries local. If a prefix contains "
    "SERVICE, rename the prefix and its uses.\n"
)
ENDPOINT = "<http://127.0.0.1:9/sparql>"


@pytest.mark.parametrize(
    "keyword",
    [
        "SERVICE",
        "service",
        "SeRvIcE SILENT",
        BACKSLASH + "u0053ERVICE",
        "SER" + BACKSLASH + "u0056ICE",
        "SERV" + BACKSLASH + "u0049CE",
        BACKSLASH + "U00000053ERVICE",
    ],
)
def test_ask_with_service_ends_with_2_before_running(read_project, run, keyword):
    query = f"SELECT * WHERE {{ {keyword} {ENDPOINT} {{ ?s ?p ?o }} }}"
    result = run(read_project, "ask", query)
    assert (result.code, result.out, result.err) == (2, "", SERVICE_MESSAGE)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * WHERE { SERVICE:ep { ?s ?p ?o } }",
        "SELECT * WHERE { SERVICEo:ep { ?s ?p ?o } }",
        # Within the string the escape is a quote as content, replaced it would end the string
        f'SELECT * WHERE {{ BIND("x{BACKSLASH}u0022#" AS ?v) SERVICE {ENDPOINT} {{ ?s ?p ?o }} }}',
    ],
)
def test_ask_with_service_before_colon_or_after_escaped_quote_ends_with_2(read_project, run, query):
    result = run(read_project, "ask", query)
    assert (result.code, result.out, result.err) == (2, "", SERVICE_MESSAGE)


# pyoxigraph reads < after a value, a comment or a ) as a comparison and SERVICE after it
@pytest.mark.parametrize("comparison", ["?s<?o", "?s #\n<?o", "(?s)<?o"])
def test_ask_file_with_service_after_comparison_ends_with_2(read_project, run, comparison):
    path = read_project / "query.rq"
    path.write_text(
        f"SELECT * WHERE {{ ?s ?p ?o FILTER({comparison})SERVICE#>\n SILENT {ENDPOINT} {{}} }}",
        encoding="utf-8",
    )
    result = run(read_project, "ask", "--file", str(path))
    assert (result.code, result.err) == (2, SERVICE_MESSAGE)


@pytest.mark.parametrize(
    "query",
    [
        "ASK { ?s ?p ?o } # SERVICE <http://127.0.0.1:9/sparql> { }",
        'ASK { ?s u:title ?t FILTER(CONTAINS(?t, "Service")) }',
        "ASK { ?s ?p <http://example.org/service#a> }",
        "ASK { ?s <http://example.org/service> ?o }",
        "ASK { ?service ?p $Service }",
        "ASK { ?s o:service ?o }",
        "# SERVICE\nASK { ?s ?p ?o }",
        f'ASK {{ ?s u:title "{BACKSLASH}u0041" }}',
    ],
)
def test_ask_with_service_in_comment_string_iri_variable_or_name_runs(read_project, run, query):
    result = run(read_project, "ask", query)
    assert result.code == 0
    assert result.out in {"true\n", "false\n"}


def test_ask_json_keeps_characters_and_indents_by_two(read_project, run):
    text = "Grüße 日本"
    result = run(read_project, "ask", "--json", f'SELECT ?t WHERE {{ BIND("{text}" AS ?t) }}')
    bindings = [{"t": {"type": "literal", "value": text}}]
    data = {"head": {"vars": ["t"]}, "results": {"bindings": bindings}}
    assert result.out == json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def test_local_prefix_with_service_gets_rename_hint(read_project, run):
    query = "PREFIX services: <https://example.org/catalogue/> ASK { ?item a services:Item }"
    result = run(read_project, "ask", query)
    assert (result.code, result.err) == (2, SERVICE_MESSAGE)
    assert run(read_project, "ask", query.replace("services:", "catalogue:")).code == 0
