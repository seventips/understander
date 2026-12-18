"""understander-mcp with the client of the package mcp in the same process."""

import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from contextlib import asynccontextmanager
from importlib import metadata

import anyio
import pytest
from mcp import Client

from tests.conftest import HOUSEHOLD
from tests.test_ask import TRIPLE_TERM
from tests.test_views import CONFIG as NOTES_CONFIG
from understander import cache, commands, core, graph, mcp, query_process, tools
from understander.agents import DOCUMENT_TEXT

# Runs some minutes on the graph of the demo project
SLOW = "SELECT (COUNT(*) AS ?n) WHERE { ?a ?b ?c . ?d ?e ?f . ?g ?h ?i . ?j ?k ?l }"
STANDARD = [
    "read",
    "check",
    "list",
    "tags",
    "search",
    "about",
    "why",
    "what-if",
    "path",
    "status",
    "stats",
    "ask_sparql",
    "visualize",
    "explain",
]
# what-if gives the sentence on the levels before the result
LEVELS = "From the second level on, an entry is affected if the entry above it changes."
TIMEOUT_1 = (
    "The query did not finish within 1 second. Simplify it or set another limit with --timeout."
)


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def tools_of(project) -> mcp.Tools:
    team, _warnings = commands.load(project)
    return mcp.Tools(project, team)


def calls(project, *requests: tuple[str, dict]) -> list:
    """Results of the calls in one session, one after the other."""

    async def go() -> list:
        async with Client(tools_of(project).server()) as client:
            return [await client.call_tool(name, arguments) for name, arguments in requests]

    return anyio.run(go)


def call(project, name: str, arguments: dict | None = None):
    return calls(project, (name, arguments or {}))[0]


def texts(result) -> list[str]:
    return [content.text for content in result.content]


# The tools are the standard commands and the team commands with their parameters


def test_tools_are_standard_commands_and_team_commands(demo_project):
    async def go():
        async with Client(tools_of(demo_project).server()) as client:
            return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in anyio.run(go)}
    team = ["in-conflict", "open-acs", "open-replaced", "open-srs", "release-gaps"]
    assert list(tools) == STANDARD + team
    assert all(tool.description.endswith(f"\n\n{DOCUMENT_TEXT}") for tool in tools.values())
    gaps = tools["release-gaps"]
    assert gaps.description.startswith("Documents with the tag")
    assert gaps.input_schema["required"] == ["tag"]
    assert list(gaps.input_schema["properties"]) == ["tag", "timeout", "max_rows"]
    assert gaps.input_schema["properties"]["tag"]["description"] == (
        "A text. Tag of the release, for example release-1"
    )
    conflict = tools["in-conflict"].input_schema["properties"]["id"]["description"]
    assert conflict.startswith(
        "ID of a document as `list` shows it, or the name of its file as in a link. "
        "ID of a document"
    )


def test_server_names_itself_with_version_of_package(demo_project):
    async def go():
        async with Client(tools_of(demo_project).server()) as client:
            return client.server_info

    info = anyio.run(go)
    assert info is not None
    assert (info.name, info.version) == ("understander", metadata.version("understander"))


def test_serve_runs_server_on_standard_streams(demo_project, monkeypatch):
    streams = (object(), object())
    runs = []

    @asynccontextmanager
    async def stdio_server():
        yield streams

    async def run(_server, read_stream, write_stream, options):
        runs.append((read_stream, write_stream, options.server_name))

    monkeypatch.setattr(mcp, "stdio_server", stdio_server)
    monkeypatch.setattr(mcp.Server, "run", run)
    anyio.run(tools_of(demo_project).serve)
    assert runs == [(*streams, "understander")]


def test_team_parameter_named_like_limit_takes_its_place():
    params = (commands.Param("timeout", text=True, description=""),)
    command = commands.TeamCommand("x", "X", params, "ASK {}", "x.rq")
    assert [arg.name for arg in mcp.team_spec(command).args] == ["timeout", "max_rows"]


def test_team_parameters_named_like_limits_are_parameters_with_default_limits(read_project):
    query = "# description: Echo\n# param: timeout (text)\n# param: max_rows (text)\n"
    query += "SELECT ?timeout ?max_rows WHERE {}\n"
    (read_project / ".understander" / "commands" / "echo.rq").write_text(query, encoding="utf-8")
    # An empty text, so that the call stays small if the text is taken as the time limit
    result = call(read_project, "echo", {"timeout": "", "max_rows": "x"})
    assert result.is_error is False
    row = json.loads(texts(result)[0])["results"]["bindings"][0]
    assert (row["timeout"]["value"], row["max_rows"]["value"]) == ("", "x")


def test_time_limit_covers_preparation_of_query(read_project, monkeypatch):
    def slow_job(*_args):
        time.sleep(10)

    monkeypatch.setattr(mcp.Tools, "_job", slow_job)
    start = time.monotonic()
    result = call(read_project, "ask_sparql", {"query": "ASK {}", "timeout": 1})
    assert time.monotonic() - start < 5
    assert texts(result) == [
        "The query did not finish within 1 second. Simplify it or set another limit with --timeout."
    ]


def test_schema_has_types_limits_defaults_and_required():
    assert mcp.schema(mcp.STANDARD["ask_sparql"].args) == {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The SPARQL query."},
            "timeout": {
                "type": "integer",
                "description": "End the query after this many seconds (default: 60).",
                "minimum": 1,
                "default": 60,
            },
            "max_rows": {
                "type": "integer",
                "description": (
                    "Return at most this many rows or triples, 0 for no limit (default: 10000)."
                ),
                "minimum": 0,
                "default": 10000,
            },
        },
        "additionalProperties": False,
        "required": ["query"],
    }
    assert mcp.schema(mcp.STANDARD["visualize"].args)["properties"]["type"] == {
        "type": "array",
        "items": {"type": "string"},
        "description": "Without id, why and what_if: only documents of these types.",
    }
    assert "required" not in mcp.schema(())


# Each tool answers like the command with --json


@pytest.mark.parametrize(
    ("tool", "arguments", "command"),
    [
        ("check", {}, ["check"]),
        ("about", {"id": "A11Y/BR-02"}, ["about", "A11Y/BR-02"]),
        ("why", {"id": "A11Y/NFR-01"}, ["why", "A11Y/NFR-01"]),
        ("what-if", {"id": "A11Y/BR-02"}, ["what-if", "A11Y/BR-02"]),
        ("visualize", {}, ["visualize"]),
        ("visualize", {"id": "A11Y/BR-02"}, ["visualize", "A11Y/BR-02"]),
        ("visualize", {"why": "A11Y/NFR-01"}, ["visualize", "--why", "A11Y/NFR-01"]),
        (
            "visualize",
            {"what_if": "A11Y/SR-01", "with_bindings": True},
            ["visualize", "--what-if", "A11Y/SR-01", "--with-bindings"],
        ),
        (
            "visualize",
            {"type": ["business-requirement"]},
            ["visualize", "--type", "business-requirement"],
        ),
        ("ask_sparql", {"query": "SELECT ?t WHERE { ?d u:title ?t }"}, ["ask"]),
        ("ask_sparql", {"query": "ASK { ?s ?p ?o }"}, ["ask"]),
        ("open-acs", {}, ["open-acs"]),
        ("release-gaps", {"tag": "release-1"}, ["release-gaps", "release-1"]),
        ("in-conflict", {"id": "A11Y/NFR-01"}, ["in-conflict", "A11Y/NFR-01"]),
    ],
)
def test_tool_answers_like_command_with_json(read_project, run, tool, arguments, command):
    if tool == "ask_sparql":
        command = [*command, arguments["query"]]
    result = call(read_project, tool, arguments)
    assert result.is_error is False
    levels = [LEVELS] if tool == "what-if" else []
    assert texts(result) == [*levels, run(read_project, *command, "--json").out]


def test_about_with_id_after_front_matter_answers_with_document(tmp_path, run):
    # An ID after the front matter names the document, in the server as in each command
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    note = root / "notes" / "Tip from the plumber.md"
    text = note.read_text(encoding="utf-8")
    note.write_text(text.replace("---\n\n# ", "---\n\n^step-7\n\n# ", 1), encoding="utf-8")
    run(root, "read")
    result = call(root, "about", {"id": "Tip from the plumber#^step-7"})
    assert result.is_error is False
    assert json.loads(texts(result)[0])["id"] == "doc/notes/Tip from the plumber"


def test_read_and_explain_answer_like_command(project, run):
    result = call(project, "read")
    assert texts(result) == [run(project, "read", "--json").out]
    assert texts(call(project, "explain")) == [run(project, "explain", "--json").out]


def test_explain_with_label_answers_like_command(project, run):
    # A label of a document type, without regard to case
    result = texts(call(project, "explain", {"key": "functional requirement"}))
    assert result == [run(project, "explain", "functional requirement", "--json").out]
    assert [entry["key"] for entry in json.loads(result[0])] == ["functional-requirement"]


# ask_sparql gives CONSTRUCT as Turtle and an error result for INSERT


def test_ask_sparql_construct_gives_turtle_with_prefixes(read_project, run):
    query = "CONSTRUCT WHERE { <A11Y/BR-02> u:title ?t }"
    text = texts(call(read_project, "ask_sparql", {"query": query}))[0]
    assert "@prefix u: <" in text
    assert text == run(read_project, "ask", query).out


def test_ask_sparql_with_triple_term_gives_json_of_ask(read_project, run):
    # The query process answers as ask --json does, without a traceback
    result = call(read_project, "ask_sparql", {"query": TRIPLE_TERM})
    assert result.is_error is False
    assert texts(result) == [run(read_project, "ask", TRIPLE_TERM, "--json").out]


def test_ask_sparql_insert_gives_error_result(read_project, run):
    query = "INSERT DATA { <a> <b> <c> }"
    result = call(read_project, "ask_sparql", {"query": query})
    assert result.is_error is True
    assert texts(result) == [run(read_project, "ask", query).err.rstrip("\n")]


# The server gives the state of the last read without a restart


def test_after_change_and_read_server_gives_new_state_without_restart(read_project):
    path = read_project / "discovery" / "needs"
    document = next(p for p in sorted(path.rglob("*.md")))

    def title_query() -> tuple[str, dict]:
        return ("ask_sparql", {"query": "SELECT ?t WHERE { ?d u:title ?t } ORDER BY ?t"})

    async def go():
        async with Client(tools_of(read_project).server()) as client:
            before = await client.call_tool(*title_query())
            text = document.read_text(encoding="utf-8")
            title = next(line for line in text.splitlines() if line.startswith("title: "))
            document.write_text(text.replace(title, "title: New title"), encoding="utf-8")
            await client.call_tool("read", {})
            after = await client.call_tool(*title_query())
            return before, after

    before, after = anyio.run(go)
    assert "New title" not in texts(before)[0]
    assert "New title" in texts(after)[0]


def test_server_holds_graph_between_calls(read_project, monkeypatch):
    # graph.ttl is parsed again only after it changed
    loaded = []
    read_graph = cache.read_graph

    def counted(project, index):
        loaded.append(index.graph_sha256)
        return read_graph(project, index)

    monkeypatch.setattr(cache, "read_graph", counted)
    query = ("ask_sparql", {"query": "ASK { ?s ?p ?o }"})
    results = calls(read_project, query, query)
    assert [r.is_error for r in results] == [False, False]
    assert len(loaded) == 1


def test_two_reads_at_same_time_run_one_after_other(read_project, monkeypatch):
    # Both could leave graph.ttl of one read and the index of the other
    received: list[str] = []
    both_called = threading.Event()
    inside: list[object] = []
    most: list[int] = []
    parse_arguments = mcp.parse_arguments
    read_project_files = core.read_project

    def counted_call(name, args, arguments):
        received.append(name)
        if len(received) == 2:
            both_called.set()
        return parse_arguments(name, args, arguments)

    def held_read(project):
        # The first read waits until the second call has reached the server
        inside.append(project)
        most.append(len(inside))
        both_called.wait(60)
        try:
            return read_project_files(project)
        finally:
            inside.pop()

    monkeypatch.setattr(mcp, "parse_arguments", counted_call)
    monkeypatch.setattr(core, "read_project", held_read)

    async def go():
        reads = []
        async with Client(tools_of(read_project).server()) as client:

            async def one_read():
                reads.append(await client.call_tool("read", {}))

            async with anyio.create_task_group() as group:
                group.start_soon(one_read)
                group.start_soon(one_read)
            after = await client.call_tool("ask_sparql", {"query": "ASK { ?s ?p ?o }"})
        return reads, after

    reads, after = anyio.run(go)
    assert [r.is_error for r in reads] == [False, False]
    assert max(most) == 1
    # graph.ttl and the index come from the same read
    assert not after.is_error


@pytest.mark.parametrize(
    ("tool", "arguments", "command"),
    [
        ("about", {"id": "A11Y/BR-02"}, ["about", "A11Y/BR-02"]),
        ("why", {"id": "A11Y/NFR-01"}, ["why", "A11Y/NFR-01"]),
        ("what-if", {"id": "A11Y/BR-02"}, ["what-if", "A11Y/BR-02"]),
        (
            "path",
            {"from": "A11Y/NFR-01", "to": "A11Y/BR-02"},
            ["path", "A11Y/NFR-01", "A11Y/BR-02"],
        ),
        ("visualize", {"why": "A11Y/NFR-01"}, ["visualize", "--why", "A11Y/NFR-01"]),
        ("list", {}, ["list"]),
        ("stats", {}, ["stats"]),
    ],
)
def test_changed_document_without_read_gives_warning_before_result(
    read_project, run, tool, arguments, command
):
    document = next(sorted((read_project / "discovery").rglob("*.md")).__iter__())
    document.write_text(document.read_text(encoding="utf-8") + "\nmore\n", encoding="utf-8")
    result = call(read_project, tool, arguments)
    cli_result = run(read_project, *command, "--json")
    levels = [LEVELS] if tool == "what-if" else []
    assert texts(result) == [cli_result.err.rstrip("\n"), *levels, cli_result.out]


# After a change of understander.yml, each tool except read and explain asks for read


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("check", {}),
        ("about", {"id": "A11Y/BR-02"}),
        ("why", {"id": "A11Y/BR-02"}),
        ("what-if", {"id": "A11Y/BR-02"}),
        ("visualize", {}),
        ("ask_sparql", {"query": "ASK {}"}),
        ("open-acs", {}),
    ],
)
def test_after_change_of_configuration_tool_asks_for_read(read_project, run, tool, arguments):
    path = read_project / "understander.yml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    result = call(read_project, tool, arguments)
    assert result.is_error is True
    assert texts(result) == [run(read_project, "check").err.rstrip("\n")]
    assert "understander read" in texts(result)[0]


def test_after_change_of_configuration_read_and_explain_answer(read_project):
    path = read_project / "understander.yml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    assert call(read_project, "explain").is_error is False
    assert call(read_project, "read").is_error is False
    assert call(read_project, "check").is_error is False


# The server answers in the language of the project


def test_messages_in_language_of_project(german_project, run):
    run(german_project, "read")
    result = call(german_project, "about", {"id": "A11Y/XX-99"})
    assert texts(result) == [run(german_project, "about", "A11Y/XX-99").err.rstrip("\n")]
    assert "Kein Dokument hat die Kennung oder den Namen" in texts(result)[0]


# A project set up with join, through the MCP server


def test_document_after_example_of_scaffold_is_found_through_server(tmp_path, run):
    run(tmp_path, "join")
    notes = tmp_path / "notes" / "TEAM"
    notes.mkdir(parents=True)
    (notes / "N-01.md").write_text("---\nid: TEAM/N-01\n---\n\nA point. ^pt-1\n", encoding="utf-8")
    (notes / "N-02.md").write_text(
        '---\nid: TEAM/N-02\nrefers to:\n  - "[[TEAM/N-01]]"\n---\n\nAnother point.\n',
        encoding="utf-8",
    )
    query = "SELECT ?t WHERE { <TEAM/N-02> o:refers-to ?t }"
    read, check, answer = calls(
        tmp_path, ("read", {}), ("check", {}), ("ask_sparql", {"query": query})
    )
    assert json.loads(texts(read)[0])["documents"] == 2
    assert json.loads(texts(check)[0]) == []
    bindings = json.loads(texts(answer)[0])["results"]["bindings"]
    assert [b["t"]["value"] for b in bindings] == ["https://example.org/project/TEAM/N-01"]


# Errors and arguments


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("nope", {}, "understander-mcp has no tool nope."),
        ("about", {}, "about needs the argument id."),
        ("about", {"id": "x", "x": 1}, "about has no argument x."),
        ("about", {"id": 1}, "The argument id of about must be a text."),
        ("visualize", {"type": "need"}, "The argument type of visualize must be a list of texts."),
        (
            "visualize",
            {"what_if": "A11Y/SR-01", "with_bindings": "yes"},
            "The argument with_bindings of visualize must be true or false.",
        ),
        ("visualize", {"with_bindings": True}, "--with-bindings applies only to --what-if."),
        (
            "ask_sparql",
            {"query": "ASK {}", "timeout": 0},
            "The argument timeout of ask_sparql must be a whole number of 1 or more.",
        ),
        (
            "ask_sparql",
            {"query": "ASK {}", "max_rows": True},
            "The argument max_rows of ask_sparql must be a whole number of 0 or more.",
        ),
        (
            "visualize",
            {"id": "A11Y/BR-02", "why": "A11Y/BR-02"},
            "`visualize` takes at most one of id, why and what_if.",
        ),
        (
            "visualize",
            {"id": "A11Y/BR-02", "what_if": "A11Y/BR-02"},
            "`visualize` takes at most one of id, why and what_if.",
        ),
    ],
)
def test_invalid_arguments_give_error_result(read_project, tool, arguments, message):
    result = call(read_project, tool, arguments)
    assert (result.is_error, texts(result)) == (True, [message])


def test_texts_of_arguments_are_normalized_to_nfc():
    args = mcp.STANDARD["visualize"].args
    nfd = unicodedata.normalize("NFD", "Ä")
    values = mcp.parse_arguments("visualize", args, {"id": nfd, "type": [nfd]})
    assert (values["id"], values["type"]) == ("Ä", ("Ä",))


@pytest.mark.parametrize(
    ("tool", "arguments", "command"),
    [
        ("ask_sparql", {"query": "SELECT ?s WHERE { ?s ?p ?o }", "max_rows": 1}, ["ask"]),
        ("ask_sparql", {"query": "CONSTRUCT WHERE { ?s ?p ?o }", "max_rows": 1}, ["ask"]),
        ("ask_sparql", {"query": "SELECT * WHERE { SERVICE <https://e.org/> {} }"}, ["ask"]),
        ("in-conflict", {"id": "A11Y/XX-99"}, ["in-conflict", "A11Y/XX-99"]),
        ("open-acs", {"max_rows": 1}, ["open-acs", "--max-rows", "1"]),
    ],
    ids=["too-many", "too-many-triples", "service", "unknown-id", "team-too-many"],
)
def test_query_errors_give_message_of_command(read_project, run, tool, arguments, command):
    if tool == "ask_sparql":
        command = [*command, "--max-rows", str(arguments.get("max_rows", 10000))]
        command.append(arguments["query"])
    result = call(read_project, tool, arguments)
    assert (result.is_error, texts(result)) == (True, [run(read_project, *command).err.strip()])


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            # The lines count in the whole file, without the blank space at its end
            "# description: Bad\n# a comment\nSELECT WHERE\n",
            (
                "The query in .understander/commands/bad.rq contains an error at or before line 3,"
                " column 13.\nMessage of the SPARQL parser: error at 3:13"
            ),
        ),
        (
            "# description: Bad\n# param: x (text)\nSELECT ?s WHERE { ?s ?p ?o }\n",
            "understander cannot set the arguments in the query of .understander/commands/bad.rq",
        ),
    ],
    ids=["syntax", "substitution"],
)
def test_team_command_with_bad_query_gives_message_of_command(read_project, run, text, message):
    (read_project / ".understander" / "commands" / "bad.rq").write_text(text, encoding="utf-8")
    arguments = {"x": "a"} if "param" in text else {}
    result = call(read_project, "bad", arguments)
    assert result.is_error is True
    assert texts(result)[0].startswith(message)
    assert texts(result) == [run(read_project, "bad", *arguments.values()).err.strip()]


def test_query_result_over_size_limit_gives_error_result(read_project, monkeypatch):
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", 200)
    result = call(read_project, "ask_sparql", {"query": "SELECT ?d WHERE { ?d u:title ?t }"})
    assert (result.is_error, texts(result)) == (
        True,
        [
            (
                "The result is larger than 200 bytes, the limit of understander-mcp. Query fewer "
                "columns or shorter values, or add LIMIT to the query if it has too many matches."
            )
        ],
    )


def test_result_of_exactly_size_limit_gives_result(project, run, monkeypatch):
    size = len(run(project, "explain", "--json").out.encode("utf-8"))
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", size)
    assert call(project, "explain").is_error is False


@pytest.mark.parametrize(
    ("tool", "arguments", "option"),
    [("about", {"id": "A11Y/BR-02"}, " and --json"), ("explain", {}, " and --json")],
)
def test_result_of_other_tool_over_size_limit_gives_error_result(
    read_project, monkeypatch, tool, arguments, option
):
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", 200)
    result = call(read_project, tool, arguments)
    assert (result.is_error, texts(result)) == (
        True,
        [
            (
                "The result is larger than 200 bytes, the limit of understander-mcp. "
                f"`understander {tool}` prints it in the project folder with the same "
                f"arguments{option}."
            )
        ],
    )


def test_json_over_max_bytes_stops_before_the_rest_is_written():
    class Unwritten:
        """json.dumps raises TypeError for it, so writing it would show"""

    with pytest.raises(core.TooLargeError):
        core.json_text(["x" * 20, Unwritten()], max_bytes=10)


@pytest.mark.parametrize(("extra", "fits"), [(0, True), (-1, False)])
def test_json_of_max_bytes_counts_bytes_of_utf8(extra, fits):
    data = {"name": "Heizkörper ä"}
    text = core.json_text(data)
    limit = len(text.encode("utf-8")) + extra
    if fits:
        assert core.json_text(data, limit) == text
    else:
        with pytest.raises(core.TooLargeError):
            core.json_text(data, limit)


def tool_job(project, name: str, arguments: dict) -> dict:
    """Job of the query process for a tool besides the queries, as the server writes it."""
    values = mcp.parse_arguments(name, mcp.STANDARD[name].args, arguments)
    return {
        "project": str(project),
        "tool": name,
        "values": json.loads(json.dumps(values)),
        "max_bytes": graph.MAX_OUTPUT_BYTES,
    }


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (ValueError("boom"), {"error": "failed", "detail": "boom"}),
        (PermissionError("locked"), {"error": "command", "detail": "understander: locked"}),
    ],
    ids=["unexpected", "file"],
)
def test_error_of_tool_in_query_process_gives_outcome(read_project, monkeypatch, error, outcome):
    def fail(*_args):
        raise error

    monkeypatch.setattr(core, "about_view", fail)
    job = tool_job(read_project, "about", {"id": "A11Y/BR-02"})
    assert query_process.run_tool(job) == (outcome, [])


@pytest.mark.child_process
def test_failed_tool_gives_error_result_and_logs_traceback(read_project, monkeypatch, caplog):
    head = '{"error": "failed", "detail": "boom", "bytes": 0, "parts": []}'
    script = (
        f"import sys; sys.stdout.write({head!r} + '\\n'); "
        "sys.stderr.write('Traceback: ValueError: boom')"
    )
    monkeypatch.setattr(mcp, "QUERY_COMMAND", [sys.executable, "-c", script])
    result = call(read_project, "about", {"id": "A11Y/BR-02"})
    assert (result.is_error, texts(result)) == (True, ["understander-mcp failed: boom"])
    assert "query process: Traceback: ValueError: boom" in caplog.text


@pytest.mark.child_process
def test_tool_after_time_limit_gives_message_with_command(read_project, monkeypatch):
    monkeypatch.setattr(graph, "TIMEOUT", 1)
    script = "import time; time.sleep(30)"
    monkeypatch.setattr(mcp, "QUERY_COMMAND", [sys.executable, "-c", script])
    result = call(read_project, "about", {"id": "A11Y/BR-02"})
    assert (result.is_error, texts(result)) == (
        True,
        [
            (
                "about did not finish within 1 second, the limit of understander-mcp. "
                "`understander about` prints the result in the project folder with the same "
                "arguments and --json."
            )
        ],
    )


@pytest.mark.parametrize(
    ("output", "code"),
    [(b"", 1), (b'{"error": null, "bytes": 5}\nabc', 0), (b"no json\n", 0)],
    ids=["nothing", "cut", "not-json"],
)
def test_incomplete_output_of_query_process_gives_message(output, code):
    # Under Windows the child writes its errors in the code page of the system, not in UTF-8
    with pytest.raises(core.CommandError) as info:
        mcp.read_output(output, b"Traceback J\xfcrgen", code)
    assert str(info.value) == (
        f"The query process ended with exit code {code} and without a complete result."
    )


@pytest.fixture
def low_recursion_limit():
    """Recursion limit of 250. With the default limit of 1000, the JSON of a deeper chain has
    18 MB and so more bytes than the limit for the size of a result."""
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(250)
    yield
    sys.setrecursionlimit(limit)


@pytest.mark.usefixtures("low_recursion_limit")
def test_tree_deeper_than_recursion_limit_gives_result(tmp_path, run):
    depth = sys.getrecursionlimit() + 100
    (tmp_path / "understander.yml").write_text(NOTES_CONFIG, encoding="utf-8")
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "n0.md").write_text("# N0\n", encoding="utf-8")
    for i in range(1, depth + 1):
        text = f'---\nneeds: "[[notes/n{i - 1}]]"\n---\n# N{i}\n'
        (notes / f"n{i}.md").write_text(text, encoding="utf-8")
    run(tmp_path, "read")
    why, what_if = calls(
        tmp_path,
        ("why", {"id": f"doc/notes/n{depth}", "depth": depth}),
        ("what-if", {"id": "doc/notes/n0", "depth": depth}),
    )
    assert (why.is_error, what_if.is_error) == (False, False)
    assert texts(what_if)[0] == LEVELS
    assert texts(what_if)[1].count('"see_above": false') == depth


def test_tree_tools_without_depth_show_20_steps_and_note_where_cut_off(tmp_path, run):
    (tmp_path / "understander.yml").write_text(NOTES_CONFIG, encoding="utf-8")
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "n0.md").write_text("# N0\n", encoding="utf-8")
    for i in range(1, 22):
        text = f'---\nneeds: "[[notes/n{i - 1}]]"\n---\n# N{i}\n'
        (notes / f"n{i}.md").write_text(text, encoding="utf-8")
    run(tmp_path, "read")
    why, picture, without_view = calls(
        tmp_path,
        ("why", {"id": "doc/notes/n21"}),
        ("visualize", {"why": "doc/notes/n21"}),
        ("visualize", {"depth": 3}),
    )
    steps, found = json.loads(texts(why)[0])["steps"], []
    while steps:
        found.append((steps[0]["target"], steps[0]["cut_off"]))
        steps = steps[0]["steps"]
    assert len(found) == 20
    assert found[-1] == ("doc/notes/n1", True)
    assert json.loads(texts(picture)[0])["cut_off"] == ["doc/notes/n1"]
    assert without_view.is_error


def test_depth_of_why_and_what_if_has_default_20_and_of_visualize_only_in_description():
    for name, default in (("why", 20), ("what-if", 20), ("about", 1)):
        depth = mcp.schema(mcp.STANDARD[name].args)["properties"]["depth"]
        assert (depth["default"], depth["minimum"]) == (default, 1)
    # visualize has the depth of why and what-if or of about
    depth = mcp.schema(mcp.STANDARD["visualize"].args)["properties"]["depth"]
    assert "default" not in depth
    assert "(default: 20)" in depth["description"]
    assert depth["description"].endswith("(default: 1).")


# Query processes


async def until(condition: Callable[[], bool], what: str) -> None:
    """Wait until the condition holds. The 60 seconds are only an emergency stop, so that the
    test fails instead of hanging."""
    with anyio.move_on_after(60):
        while not condition():  # noqa: ASYNC110 - the server sets no event, the test polls
            await anyio.sleep(0.01)
        return
    pytest.fail(f"no {what} after 60 seconds")


async def all_ended(tools: mcp.Tools) -> None:
    """Wait until the server has no query process."""
    await until(lambda: not tools.processes, "end of the query processes")


@pytest.mark.child_process
def test_query_after_time_limit_gives_error_and_ends_process(read_project):
    tools = tools_of(read_project)

    async def go():
        async with tools.lifespan(tools.server()):
            start = time.monotonic()
            result = await tools.call("ask_sparql", {"query": SLOW, "timeout": 1})
            elapsed = time.monotonic() - start
            await all_ended(tools)
            return result, elapsed

    result, elapsed = anyio.run(go)
    assert texts(result) == [
        "The query did not finish within 1 second. Simplify it or set another limit with --timeout."
    ]
    assert elapsed < 10
    assert tools.limiter.borrowed_tokens == 0


@pytest.mark.child_process
@pytest.mark.parametrize("during", ["start", "query"], ids=["during-start", "during-query"])
def test_cancel_ends_process_and_next_call_answers(read_project, monkeypatch, during):
    tools = tools_of(read_project)
    started = []
    starting = []
    # The event that lets held_start go on, created in the event loop
    go_on: list[anyio.Event] = []
    open_process = anyio.open_process

    async def held_start(*args, **kwargs):
        # The server starts a process in a shielded scope: a cancellation waits for the start
        starting.append(True)
        await go_on[0].wait()
        process = await open_process(*args, **kwargs)
        started.append(process)
        return process

    monkeypatch.setattr(anyio, "open_process", held_start)

    async def go():
        go_on.append(anyio.Event())
        if during == "query":
            go_on[0].set()
        async with tools.lifespan(tools.server()):
            async with anyio.create_task_group() as group:
                group.start_soon(tools.call, "ask_sparql", {"query": SLOW})
                if during == "start":
                    await until(lambda: bool(starting), "start of a query process")
                else:
                    await until(lambda: bool(tools.processes), "query process")
                group.cancel_scope.cancel()
                go_on[0].set()
            result = await tools.call("ask_sparql", {"query": "ASK { ?s ?p ?o }"})
            await all_ended(tools)
            return result

    result = anyio.run(go)
    assert result.is_error is False
    assert len(started) == 2
    assert started[0].returncode not in {None, 0}
    assert tools.limiter.borrowed_tokens == 0


@pytest.mark.child_process
def test_third_call_waits_and_answers_within_its_time_limit(read_project):
    tools = tools_of(read_project)
    results: dict[int, tuple] = {}

    async def one(index: int, query: str, seconds: int) -> None:
        start = time.monotonic()
        result = await tools.call("ask_sparql", {"query": query, "timeout": seconds})
        results[index] = (result, time.monotonic() - start)

    async def go():
        async with tools.lifespan(tools.server()), anyio.create_task_group() as task_group:
            task_group.start_soon(one, 0, SLOW, 10)
            task_group.start_soon(one, 1, SLOW, 10)
            await until(lambda: len(tools.processes) == mcp.PROCESSES, "two query processes")
            task_group.start_soon(one, 2, "ASK { ?s ?p ?o }", 1)
            await until(lambda: tools.limiter.statistics().tasks_waiting == 1, "waiting call")
            return len(tools.processes)

    assert anyio.run(go) == mcp.PROCESSES
    result, elapsed = results[2]
    assert texts(result) == [
        "The query did not finish within 1 second. Simplify it or set another limit with --timeout."
    ]
    assert elapsed < 5


@pytest.mark.child_process
def test_server_after_time_limit_ends_process_and_frees_its_place(read_project):
    tools = tools_of(read_project)

    async def go():
        async with Client(tools.server()) as client:
            return await client.call_tool("ask_sparql", {"query": SLOW, "timeout": 1})

    result = anyio.run(go)
    assert texts(result) == [TIMEOUT_1]
    assert (tools.processes, tools.limiter.borrowed_tokens) == (set(), 0)


@pytest.mark.child_process
def test_query_process_that_cannot_start_gives_error_and_frees_place(read_project, monkeypatch):
    async def fail(*_args, **_kwargs):
        message = "no python"
        raise OSError(message)

    monkeypatch.setattr(anyio, "open_process", fail)
    tools = tools_of(read_project)

    async def go():
        async with tools.lifespan(tools.server()):
            return await tools.call("ask_sparql", {"query": "ASK {}"})

    result = anyio.run(go)
    assert (result.is_error, texts(result)) == (True, ["understander: no python"])
    assert tools.limiter.borrowed_tokens == 0


@pytest.mark.child_process
def test_query_process_starts_without_console_window(read_project, monkeypatch):
    flags = []
    open_process = anyio.open_process

    async def recorded(*args, **kwargs):
        flags.append(kwargs.get("creationflags"))
        return await open_process(*args, **kwargs)

    monkeypatch.setattr(anyio, "open_process", recorded)
    assert call(read_project, "ask_sparql", {"query": "ASK {}"}).is_error is False
    assert flags == [getattr(subprocess, "CREATE_NO_WINDOW", 0)]


@pytest.mark.child_process
def test_each_tool_besides_read_and_explain_runs_in_query_process(read_project, monkeypatch):
    started = []
    open_process = anyio.open_process

    async def recorded(*args, **kwargs):
        started.append(args[0])
        return await open_process(*args, **kwargs)

    monkeypatch.setattr(anyio, "open_process", recorded)
    assert set(mcp.STANDARD) - set(tools.GRAPH_TOOLS) == {"ask_sparql", "read", "explain"}
    results = calls(read_project, ("read", {}), ("explain", {}), ("about", {"id": "A11Y/BR-02"}))
    assert [result.is_error for result in results] == [False, False, False]
    assert started == [mcp.QUERY_COMMAND]


@pytest.mark.child_process
def test_failed_query_process_gives_exit_code_and_logs_its_errors(
    read_project, monkeypatch, caplog
):
    script = "import sys; sys.stderr.buffer.write(b'boom'); sys.exit(1)"
    monkeypatch.setattr(mcp, "QUERY_COMMAND", [sys.executable, "-c", script])
    result = call(read_project, "ask_sparql", {"query": "ASK {}"})
    assert (result.is_error, texts(result)) == (
        True,
        ["The query process ended with exit code 1 and without a complete result."],
    )
    assert "query process: boom" in caplog.text


@pytest.mark.child_process
@pytest.mark.parametrize(
    ("error", "logged"),
    [
        ("ValueError('boom')", "ValueError: boom"),
        ("KeyboardInterrupt()", "KeyboardInterrupt"),
        ("SystemExit(0)", "SystemExit: 0"),
    ],
    ids=["error", "interrupt", "exit"],
)
def test_unexpected_error_in_query_process_ends_it_with_1_and_logs_traceback(
    read_project, monkeypatch, caplog, error, logged
):
    script = (
        "from understander import query_process\n"
        "def fail(job, data):\n"
        f"    raise {error}\n"
        "query_process.respond = fail\n"
        "query_process.main()\n"
    )
    monkeypatch.setattr(mcp, "QUERY_COMMAND", [sys.executable, "-c", script])
    result = call(read_project, "ask_sparql", {"query": "ASK {}"})
    assert (result.is_error, texts(result)) == (
        True,
        ["The query process ended with exit code 1 and without a complete result."],
    )
    assert logged in caplog.text


@pytest.mark.child_process
@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_query_process_over_output_limit_is_ended_and_gives_message(
    read_project, monkeypatch, stream
):
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", 100)
    monkeypatch.setattr(mcp, "OUTCOME_LIMIT", 10)
    monkeypatch.setattr(mcp, "STDERR_LIMIT", 10)
    # Without the end through the server, the call would end with the message of its time limit
    script = (
        f"import sys, time; sys.{stream}.buffer.write(b'x' * 200); sys.{stream}.flush(); "
        "time.sleep(60)"
    )
    monkeypatch.setattr(mcp, "QUERY_COMMAND", [sys.executable, "-c", script])
    result = call(read_project, "ask_sparql", {"query": "ASK {}", "timeout": 20})
    assert result.is_error
    assert re.fullmatch(
        r"The query process ended with exit code -?[1-9]\d* and without a complete result\.",
        texts(result)[0],
    )


def test_main_reports_invalid_team_commands_and_serves(project, monkeypatch):
    (project / ".understander" / "commands" / "Bäd.rq").write_text("ASK {}\n", encoding="utf-8")
    served = []

    async def serve(self):
        served.append(self.project)

    monkeypatch.setattr(mcp.Tools, "serve", serve)
    monkeypatch.chdir(project)
    # Under Windows the standard error of a server as child of a client is a pipe in the code
    # page of the system, the client reads UTF-8
    stderr = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stderr", stderr)
    assert mcp.main([]) == 0
    assert served == [project]
    stderr.flush()
    assert "Bäd.rq".encode() in stderr.buffer.getvalue()


def test_main_after_keyboard_interrupt_ends_with_0(project, monkeypatch):
    async def serve(_self):
        raise KeyboardInterrupt

    monkeypatch.setattr(mcp.Tools, "serve", serve)
    monkeypatch.chdir(project)
    assert mcp.main([]) == 0


def test_changed_document_without_read_gives_warning_before_result_of_query(read_project, run):
    document = next(sorted((read_project / "discovery").rglob("*.md")).__iter__())
    document.write_text(document.read_text(encoding="utf-8") + "\nmore\n", encoding="utf-8")
    result = call(read_project, "ask_sparql", {"query": "ASK { ?s ?p ?o }"})
    warning = run(read_project, "ask", "ASK { ?s ?p ?o }").err.rstrip("\n")
    assert (result.is_error, texts(result)[0]) == (False, warning)


def test_unexpected_error_in_read_gives_error_result_and_logs_traceback(
    read_project, monkeypatch, caplog
):
    def fail(_project):
        message = "boom"
        raise RuntimeError(message)

    monkeypatch.setattr(core, "read_project", fail)
    result = call(read_project, "read")
    assert (result.is_error, texts(result)) == (True, ["understander-mcp failed: boom"])
    assert "tool read failed" in caplog.text
    assert "RuntimeError: boom" in caplog.text


def test_message_after_time_limit_of_several_seconds_names_them_in_plural():
    assert mcp.tool_timeout_message("about", 30) == (
        "about did not finish within 30 seconds, the limit of understander-mcp. "
        "`understander about` prints the result in the project folder with the same arguments "
        "and --json."
    )


@pytest.mark.child_process
def test_output_of_query_process_within_limit_and_outcome_gives_result(read_project, monkeypatch):
    # The limit of the output is the limit of the result and the room for the outcome line
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", 1000)
    monkeypatch.setattr(mcp, "OUTCOME_LIMIT", 900)
    head = '{"error": null, "bytes": 500, "parts": [500]}'
    script = f"import sys; sys.stdout.write({head!r} + '\\n' + 'x' * 500)"
    monkeypatch.setattr(mcp, "QUERY_COMMAND", [sys.executable, "-c", script])
    result = call(read_project, "about", {"id": "A11Y/BR-02"})
    assert (result.is_error, texts(result)) == (False, ["x" * 500])


@pytest.mark.parametrize(
    ("head", "logged"),
    [
        (
            '{"error": "failed", "detail": "boom", "bytes": 0, "parts": []}',
            ["query process: Traceback J\ufffdrgen"],
        ),
        ('{"error": null, "bytes": 0, "parts": []}', []),
    ],
    ids=["failed", "answered"],
)
def test_errors_of_query_process_go_to_log_only_after_failure_and_replace_bytes_not_in_utf8(
    head, logged, caplog
):
    # Under Windows the child writes its errors in the code page of the system, not in UTF-8
    outcome, _parts = mcp.read_output(head.encode("ascii") + b"\n", b"Traceback J\xfcrgen", 0)
    assert outcome["error"] == json.loads(head)["error"]
    assert [r.getMessage() for r in caplog.records] == logged


def test_descriptions_of_why_and_what_if_join_reserved_relations_with_commas_and_and(
    demo_project,
):
    async def go():
        async with Client(tools_of(demo_project).server()) as client:
            return (await client.list_tools()).tools

    tools = {tool.name: tool.description for tool in anyio.run(go)}
    assert "relations derives-from, resolves and quotes only." in tools["why"]
    assert (
        "relations derives-from, resolves, constrained-by, informed-by, conflicts-with, quotes, "
        "supports and opposes only."
    ) in tools["what-if"]


@pytest.mark.parametrize("difference", [0, -1])
def test_query_response_budget_includes_changed_file_warning(read_project, monkeypatch, difference):
    (read_project / "discovery/features/A11Y/Änderung.md").write_text("# Change", encoding="utf-8")
    arguments = {"query": "ASK {}"}
    parts = texts(call(read_project, "ask_sparql", arguments))
    assert len(parts) == 2
    limit = sum(len(part.encode("utf-8")) for part in parts) + difference
    monkeypatch.setattr(graph, "MAX_OUTPUT_BYTES", limit)
    result = call(read_project, "ask_sparql", arguments)
    if difference == 0:
        assert not result.is_error
        assert texts(result) == parts
    else:
        assert result.is_error
        assert texts(result) == [f"The tool response exceeds the limit of {limit} bytes."]
