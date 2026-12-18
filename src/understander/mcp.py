"""understander-mcp: the commands of understander as tools of an MCP server over stdio.

Each tool returns what the command prints with --json.
Each tool besides read and explain runs in a child process, which the server ends after the
time limit, on a cancellation from the client and when it shuts down. For ask_sparql
and the team commands the server holds the graph of the last read in memory, reads graph.ttl again
when its modification time, its size or its checksum in the index changes, and passes it to the
child. For the other tools the child reads understander.yml, the index and graph.ttl itself.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import subprocess
import sys
import threading
import time
import unicodedata
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from importlib import metadata
from typing import TYPE_CHECKING, Any

import anyio
import mcp_types as types
import pyoxigraph as ox
from mcp.server import Server
from mcp.server.stdio import stdio_server

from understander import (
    cache,
    commands,
    core,
    graph,
    i18n,
    query_process,
    status,
    tools,
    views,
)
from understander.agents import DOCUMENT_TEXT
from understander.config import Config, OutsideError, reserved_keys
from understander.i18n import _, ngettext
from understander.project import config_option, language, project_folder

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from pathlib import Path

    from anyio.abc import ByteReceiveStream, Process, TaskGroup
    from mcp.server.context import ServerRequestContext

logger = logging.getLogger(__name__)

NAME = "understander"
ASK = "ask_sparql"
# Query processes that run at the same time. A further call waits, so that a fast query does not
# wait behind a slow one until its time limit.
PROCESSES = 2
QUERY_COMMAND = [sys.executable, "-I", "-m", "understander.query_process"]
# The first line of the output of a query process, before the text of the result
OUTCOME_LIMIT = 64 * 1024
STDERR_LIMIT = 64 * 1024
NANOSECONDS = 1_000_000_000


@dataclass(frozen=True)
class Arg:
    """Argument of a tool: kind is string, integer, boolean or strings, a list of texts."""

    name: str
    kind: str
    description: str
    required: bool = False
    minimum: int = 0
    default: int | None = None


@dataclass(frozen=True)
class Spec:
    description: str
    args: tuple[Arg, ...]


# Descriptions for agents stay English in every language of the project
# The description of an argument that names a document, or also a section or block
DOCUMENT_ARG = "ID of a document as `list` shows it, or the name of its file as in a link"
NODE_ARG = (
    DOCUMENT_ARG
    + "; for a section or block # and its ID after it, for a block also #^ as in a link"
)
ID_OF_NODE = Arg(
    "id",
    "string",
    NODE_ARG + ".",
    required=True,
)
TIMEOUT = Arg(
    "timeout",
    "integer",
    f"End the query after this many seconds (default: {graph.TIMEOUT}).",
    minimum=1,
    default=graph.TIMEOUT,
)
MAX_ROWS = Arg(
    "max_rows",
    "integer",
    f"Return at most this many rows or triples, 0 for no limit (default: {graph.MAX_ROWS}).",
    default=graph.MAX_ROWS,
)
WITHOUT_VIEW = "Without id, why and what_if:"
# Filters of list and search: a document has one of the values of a filter
TYPES = Arg("type", "strings", "Only documents of one of these document types.")
NAMESPACES = Arg("namespace", "strings", "Only documents whose ID starts with one of these and /.")
OWNERS = Arg("owner", "strings", "Only documents of one of these owners.")
TAGS = Arg("tag", "strings", "Only documents with one of these tags.")
# Options of why and what-if
DEPTH = Arg(
    "depth",
    "integer",
    f"Show at most this many steps below the node (default: {views.TREE_DEPTH}).",
    minimum=1,
    default=views.TREE_DEPTH,
)
NODE_TAGS = Arg("tag", "strings", "Show only nodes whose document has one of these tags.")
RELATIONS = Arg(
    "relation",
    "strings",
    "Only relationships of one of these relations, each by the field name as it stands in the "
    "documents or by the key from understander.yml.",
)


def _all_of_english(items: list[str]) -> str:
    """The items separated by commas, before the last one "and", in English like all texts for
    agents."""
    return f"{', '.join(items[:-1])} and {items[-1]}" if len(items) > 1 else "".join(items)


# The descriptions of why and what-if
WHY_FOLLOWS = _all_of_english(reserved_keys(to_source=False))
WHAT_IF_FOLLOWS = _all_of_english(reserved_keys(to_source=True))
ONLY_WRITTEN = (
    "For a document, the trees of its sections and blocks follow in parts. Only written "
    "references count: no steps and no parts means that no reference with these relations is "
    "written. followed lists the relations with their field names. about shows all "
    "relationships. A step with cut_off stands at the depth limit and has further steps."
)
STANDARD = {
    "read": Spec(
        "Read all documents of the project and write the graph. Run it after documents or "
        "understander.yml changed. Returns the counts of documents, sections, blocks, "
        "relationships, mentions and triples and the number of findings from reading.",
        (),
    ),
    "check": Spec(
        "List the findings from reading and the violations of the rules of the relations, "
        "each with code, file, line and message.",
        (),
    ),
    "list": Spec(
        "List the documents with ID, title, document type, owner, tags and file, sorted "
        "by ID. Different filters apply together. With group_by a list of groups, each "
        "with its value, null for the documents without it, and its documents.",
        (
            TYPES,
            NAMESPACES,
            OWNERS,
            TAGS,
            Arg("group_by", "string", "Split the list by type, namespace, owner or tag."),
        ),
    ),
    "tags": Spec(
        "List each tag of a document with the number of its documents, sorted by tag, and the "
        "number of documents without tag.",
        (),
    ),
    "search": Spec(
        "Find the documents with a word in their ID, title or text after the front "
        "matter, as a whole word and in any case. Returns each document with the number and "
        "text of each line with the word.",
        (Arg("term", "string", "The word to find.", required=True), TYPES, NAMESPACES, TAGS),
    ),
    "about": Spec(
        "Show a document, section or block with its details and all relationships in both "
        "directions, each as it stands in a document, for every relation. With depth, each "
        "direction follows the relationships over at most that many steps, as a tree, for each "
        "document also those of its sections and blocks, for a section or block only its own. "
        "mentions lists the links without a "
        "field name that start at it, mentioned_in those that point to it. For a section, "
        "heading is its heading; for a block, block_type_label and text are its block type and "
        "text. With * at the end of id, each document whose ID starts with the text before it. "
        "You judge what a relationship means.",
        (
            Arg(
                "id",
                "string",
                NODE_ARG + "; or the start of IDs followed by *.",
                required=True,
            ),
            Arg(
                "depth",
                "integer",
                "Follow the relationships over at most this many steps in each direction "
                f"(default: {views.ABOUT_DEPTH}).",
                minimum=1,
                default=views.ABOUT_DEPTH,
            ),
            RELATIONS,
            NODE_TAGS,
        ),
    ),
    "why": Spec(
        "Show as a tree what a document or part goes back to, over the reserved relations "
        f"{WHY_FOLLOWS} only. {ONLY_WRITTEN}",
        (ID_OF_NODE, DEPTH, NODE_TAGS),
    ),
    "what-if": Spec(
        "Show as a tree which documents and parts are affected if a document or part changes, "
        f"over the reserved relations {WHAT_IF_FOLLOWS} only. The first level is affected "
        f"directly, each further level only if the entry above it changes. {ONLY_WRITTEN}",
        (ID_OF_NODE, DEPTH, NODE_TAGS),
    ),
    "path": Spec(
        "List the paths between two documents or parts over the relationships of each relation, "
        "without a node twice: first those that lead from 'from' like what-if, without one those "
        "that lead from 'from' like why. Each path is a list of steps with source, relation and "
        "target in writing direction, sorted by length and text, at most "
        f"{views.MAX_PATHS}. Without a path, a note gives the id and depth with which about shows "
        "the other end, because about also follows the relationships of sections and blocks; if "
        "no tree of about reaches it, the note gives the id with which about shows all "
        "relationships.",
        (
            Arg(
                "from",
                "string",
                NODE_ARG + ".",
                required=True,
            ),
            Arg(
                "to",
                "string",
                NODE_ARG + ".",
                required=True,
            ),
            Arg(
                "depth",
                "integer",
                f"At most this many relationships on a path (default: {views.PATH_DEPTH}).",
                minimum=1,
                default=views.PATH_DEPTH,
            ),
            Arg("tag", "strings", "Only paths whose documents all have one of these tags."),
        ),
    ),
    "status": Spec(
        "Show the conflicts with their state, the replaced documents with their successors and "
        "the cycles that follow from the reserved relations, as a summary and for each topic of "
        "show as a list. With tag only what concerns a document with one of the tags.",
        (
            Arg(
                "show",
                "strings",
                f"Topics to list after the summary, of: {', '.join(status.TOPICS)}.",
            ),
            Arg("tag", "strings", "Only what concerns a document with one of these tags."),
        ),
    ),
    "stats": Spec(
        "Count the documents by document type, namespace, owner and tag, the blocks by block "
        "type and the relationships by relation, with the time of the last `read`. With tag only "
        "the documents with the tag, their blocks and the relationships between them.",
        (TAGS,),
    ),
    ASK: Spec(
        "Run a SPARQL query on the graph of the last `read`: SELECT, ASK, CONSTRUCT or DESCRIBE. "
        "The prefixes u:, o: and rdfs: are declared, and BASE is iri.base from understander.yml, "
        "so <TEAM/ID> names the document with that id. SELECT and ASK return SPARQL 1.1 Query "
        "Results JSON, CONSTRUCT and DESCRIBE return Turtle.",
        (Arg("query", "string", "The SPARQL query.", required=True), TIMEOUT, MAX_ROWS),
    ),
    "visualize": Spec(
        "Return documents, parts and edges as JSON: all documents with their relationships, "
        "the neighbourhood of a document like about with id, or the origin or impact of a "
        "document or part with why or what_if. what_if with with_bindings adds what each "
        "affected document goes back to. cut_off names the documents where a tree stops at the "
        "depth limit with a step to a document outside the result.",
        (
            Arg(
                "id",
                "string",
                DOCUMENT_ARG + ", for its neighbourhood like `about`.",
            ),
            Arg(
                "why",
                "string",
                NODE_ARG + ", for what it goes back to.",
            ),
            Arg(
                "what_if",
                "string",
                NODE_ARG + ", for what is affected if it changes.",
            ),
            Arg(
                "with_bindings",
                "boolean",
                "With what_if: also the documents that each affected document goes back to, "
                "like why.",
            ),
            Arg(
                "namespace",
                "strings",
                f"{WITHOUT_VIEW} only documents whose ID starts with one of these and /.",
            ),
            Arg("type", "strings", f"{WITHOUT_VIEW} only documents of these types."),
            Arg(
                "tag",
                "strings",
                f"{WITHOUT_VIEW} only documents with one of these tags. With id, why and "
                "what_if: only nodes whose document has one of them.",
            ),
            # Without a default in the schema: depth without a view is an error
            Arg(
                "depth",
                "integer",
                "With why and what_if: the depth like in why (default: "
                f"{views.TREE_DEPTH}). With id: the depth in each direction like in about "
                f"(default: {views.ABOUT_DEPTH}).",
                minimum=1,
            ),
            Arg(
                "relation",
                "strings",
                "With id: only relationships of one of these relations, by field name or key.",
            ),
        ),
    ),
    "explain": Spec(
        "Explain the current understander.yml with the team commands, as JSON: document types, "
        "block types, relations with whether why and what_if follow them and their allowed "
        "combinations, the reserved block types and relations that the project does not use, the "
        "wording that fits each reserved block type, owners, namespaces, tags, team commands and "
        "the syntax that understander reads. reserved is true for an entry whose key and meaning "
        "understander sets, the same in every project. Use it to answer questions about the "
        "configuration. With key a list of the entries with this key, with types, relations, "
        "registry or syntax only the chosen sections.",
        (
            Arg(
                "key",
                "string",
                "Key of a document type, block type or relation, also of a reserved one that the "
                "project does not list, the label of a document type or block type, or the field "
                "name of a relation. Not together with types, relations, registry or syntax.",
            ),
            Arg("types", "boolean", "Only the document types and block types."),
            Arg("relations", "boolean", "Only the relations."),
            Arg("registry", "boolean", "Only the owners, namespaces and tags."),
            Arg("syntax", "boolean", "Only the syntax that understander reads."),
        ),
    ),
}


class Tools:
    """The tools of one project and the query processes that run for them."""

    def __init__(self, project: Path, team: list[commands.TeamCommand]) -> None:
        self.project = project
        self.team = {command.name: command for command in team}
        self.specs = {**STANDARD, **{c.name: team_spec(c) for c in team}}
        self.limiter = anyio.CapacityLimiter(PROCESSES)
        self.processes: set[Process] = set()
        self.task_group: TaskGroup | None = None
        self._lock = threading.Lock()
        # Two reads at the same time could leave graph.ttl of one and the index of the other
        self._read_lock = threading.Lock()
        self._loaded: tuple[tuple[int, int, str], ox.Store, bytes] | None = None

    def server(self) -> Server[None]:
        async def list_tools(
            _ctx: ServerRequestContext[None, Any], _params: types.PaginatedRequestParams | None
        ) -> types.ListToolsResult:
            return types.ListToolsResult(tools=self.tools())

        async def call_tool(
            _ctx: ServerRequestContext[None, Any], params: types.CallToolRequestParams
        ) -> types.CallToolResult:
            return await self.call(params.name, params.arguments)

        return Server(
            NAME,
            version=metadata.version("understander"),
            lifespan=self.lifespan,
            on_list_tools=list_tools,
            on_call_tool=call_tool,
        )

    @asynccontextmanager
    async def lifespan(self, _server: Server[None]) -> AsyncGenerator[None]:
        """Task group for ending query processes, which ends all of them at shutdown."""
        async with anyio.create_task_group() as task_group:
            self.task_group = task_group
            try:
                yield None
            finally:
                for process in list(self.processes):
                    _kill(process)

    def tools(self) -> list[types.Tool]:
        return [
            types.Tool(
                name=name,
                description=f"{spec.description}\n\n{DOCUMENT_TEXT}",
                input_schema=schema(spec.args),
            )
            for name, spec in self.specs.items()
        ]

    async def call(self, name: str, arguments: dict[str, Any] | None) -> types.CallToolResult:
        """Result of a tool, or an error result with the message of the command."""
        received = time.monotonic_ns()
        i18n.activate(language(self.project))
        try:
            values = parse_arguments(name, self._spec(name).args, arguments)
            if name == ASK or name in self.team:
                texts = await self._query(name, values, received)
            elif name in tools.GRAPH_TOOLS:
                texts = await self._tool(name, values, received)
            else:
                texts = await anyio.to_thread.run_sync(self._run, name, values)
        except (core.CommandError, OutsideError) as e:
            return _result([str(e)], error=True)
        except OSError as e:
            # File errors of the system, such as a file locked by another program
            return _result([f"understander: {e}"], error=True)
        except Exception as e:
            # An error result instead of an error of the protocol, with the traceback in the log
            logger.exception("tool %s failed", name)
            return _result([_("understander-mcp failed: {error}").format(error=e)], error=True)
        return _result(texts, error=False)

    def _spec(self, name: str) -> Spec:
        spec = self.specs.get(name)
        if spec is None:
            raise core.CommandError(_("understander-mcp has no tool {name}.").format(name=name))
        return spec

    def _run(self, name: str, values: dict[str, Any]) -> list[str]:
        """read and explain, in the server."""
        if name == "read":
            with self._read_lock:
                return [_json(core.read_json(core.read_project(self.project)), name)]
        config = core.load_config(self.project)
        sections = core.Sections.of(
            types=bool(values["types"]),
            relations=bool(values["relations"]),
            registry=bool(values["registry"]),
            syntax=bool(values["syntax"]),
        )
        team = list(self.team.values())
        return [_json(core.explain_data(config, team, values["key"], sections), name)]

    def _current(self, config: Config) -> tuple[ox.Store, bytes, cache.Index, list[str]]:
        """Graph of the last read and the warning if documents changed since then."""
        try:
            index = cache.load_index(self.project)
            changed = cache.changed_files(self.project, config, index)
            store, data = self._graph(index)
        except cache.StaleError as e:
            raise core.CommandError(str(e)) from None
        return (
            store,
            data,
            index,
            [core.printable(core.changed_warning(changed))] if changed else [],
        )

    def _graph(self, index: cache.Index) -> tuple[ox.Store, bytes]:
        """The held graph, read again after a change of modification time, size or checksum."""
        status = (self.project / cache.LOCAL_DIR / cache.GRAPH_FILE).stat()
        key = (status.st_mtime_ns, status.st_size, index.graph_sha256)
        with self._lock:
            if self._loaded is None or self._loaded[0] != key:
                store, data = cache.read_graph(self.project, index)
                self._loaded = (key, store, data)
            return self._loaded[1], self._loaded[2]

    async def _query(self, name: str, values: dict[str, Any], received: int) -> list[str]:
        """ask_sparql or a team command in a child process, within the time limit.

        The limit counts from the arrival of the call and covers waiting, start, loading, query
        and output.
        """
        command = self.team.get(name)
        seconds, max_rows = _limits(command, values)
        deadline = received + seconds * NANOSECONDS
        outcome: dict | None = None
        texts: list[str] = []
        warnings: list[str] = []
        with anyio.move_on_after((deadline - time.monotonic_ns()) / NANOSECONDS):
            # After the time limit the thread finishes in the background, its result is dropped
            warnings, job, data = await anyio.to_thread.run_sync(
                self._job, command, values, max_rows, abandon_on_cancel=True
            )
            outcome, texts = await self._run_process(
                query_process.request(job, len(data), deadline), data
            )
        if outcome is None:
            raise core.CommandError(core.timeout_message(seconds))
        if outcome["error"] is not None:
            message = _query_message(outcome, command, max_rows)
            raise core.CommandError(message)
        return [*warnings, *texts]

    async def _tool(self, name: str, values: dict[str, Any], received: int) -> list[str]:
        """A tool that answers from the graph, in a query process within the time limit of a
        query, which counts from the arrival of the call."""
        deadline = received + graph.TIMEOUT * NANOSECONDS
        job = {
            "project": str(self.project),
            "tool": name,
            "values": values,
            "max_bytes": graph.MAX_OUTPUT_BYTES,
        }
        outcome: dict | None = None
        texts: list[str] = []
        with anyio.move_on_after((deadline - time.monotonic_ns()) / NANOSECONDS):
            outcome, texts = await self._run_process(query_process.request(job, 0, deadline), b"")
        if outcome is None:
            raise core.CommandError(tool_timeout_message(name, graph.TIMEOUT))
        if outcome["error"] == "failed":
            message = _("understander-mcp failed: {error}")
            raise core.CommandError(message.format(error=outcome["detail"]))
        if outcome["error"] is not None:
            raise core.CommandError(outcome["detail"])
        return texts

    def _job(
        self, command: commands.TeamCommand | None, values: dict[str, Any], max_rows: int
    ) -> tuple[list[str], dict, bytes]:
        """Warnings, job and graph.ttl for the query process."""
        if command is None:
            core.check_sparql(values["query"])
        config = core.load_config(self.project)
        store, data, _index, warnings = self._current(config)
        substitutions = {}
        if command is not None:
            for param in command.params:
                term = core.team_argument(store, config, param, values[param.name])
                kind = "iri" if isinstance(term, ox.NamedNode) else "text"
                substitutions[param.name] = {kind: term.value}
        job = {
            "iri": {"base": config.base, "vocabulary": config.vocabulary},
            "query": values["query"] if command is None else command.query,
            "substitutions": substitutions,
            "max_rows": max_rows,
            "max_bytes": graph.MAX_OUTPUT_BYTES,
        }
        return warnings, job, data

    async def _run_process(self, request: bytes, data: bytes) -> tuple[dict, list[str]]:
        """Outcome and texts of a query process.

        The server owns the process from its start. If the call ends before the process, the
        server ends the process and waits for it in its task group, and only then frees the
        place for the next process.
        """
        token = object()
        await self.limiter.acquire_on_behalf_of(token)
        process: Process | None = None
        finished = False
        try:
            process = await self._start()
            self.processes.add(process)
            output, errors, code = await _exchange(process, request, data)
            finished = True
        finally:
            if process is None:
                self.limiter.release_on_behalf_of(token)
            elif finished:
                with anyio.CancelScope(shield=True):
                    await self._close(process, token)
            else:
                _kill(process)
                if self.task_group is not None:
                    self.task_group.start_soon(self._close, process, token)
        return read_output(output, errors, code)

    # A shielded scope suppresses no exception, ty assumes that CancelScope may do so
    async def _start(self) -> Process:  # ty: ignore[invalid-implicit-return]
        """Start a query process, shielded, so that one that starts during a cancellation is
        ended as well."""
        with anyio.CancelScope(shield=True):
            return await anyio.open_process(
                QUERY_COMMAND, cwd=self.project, creationflags=_CREATION_FLAGS
            )

    async def _close(self, process: Process, token: object) -> None:
        """Wait for the end of a process, close its pipes and free its place."""
        with anyio.CancelScope(shield=True):
            await process.aclose()
        self.processes.discard(process)
        self.limiter.release_on_behalf_of(token)

    async def serve(self) -> None:
        server = self.server()
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())


# Under Windows a child process of a program without console would open a window
_CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


async def _exchange(process: Process, request: bytes, data: bytes) -> tuple[bytes, bytes, int]:
    """Write the request and the graph, read the output, and wait for the end of the process.

    The standard input stays open until the process has ended. Output beyond the
    limit ends the process.
    """
    stdin, stdout, stderr = process.stdin, process.stdout, process.stderr
    if stdin is None or stdout is None or stderr is None:
        # anyio.open_process opens all three as pipes by default
        message = "query process without pipes"
        raise RuntimeError(message)
    output = bytearray()
    errors = bytearray()

    async def send() -> None:
        try:
            await stdin.send(request)
            await stdin.send(data)
        except (anyio.BrokenResourceError, anyio.ClosedResourceError):
            # The process ended before it read everything. Its exit code tells why.
            pass

    async def receive(stream: ByteReceiveStream, buffer: bytearray, limit: int) -> None:
        async for chunk in stream:
            if len(buffer) + len(chunk) > limit:
                _kill(process)
                return
            buffer.extend(chunk)

    async with anyio.create_task_group() as task_group:
        task_group.start_soon(send)
        task_group.start_soon(receive, stdout, output, graph.MAX_OUTPUT_BYTES + OUTCOME_LIMIT)
        task_group.start_soon(receive, stderr, errors, STDERR_LIMIT)
    return bytes(output), bytes(errors), await process.wait()


def read_output(output: bytes, errors: bytes, code: int) -> tuple[dict, list[str]]:
    """Outcome and texts from the output of a query process that ended with code."""
    head, newline, body = output.partition(b"\n")
    try:
        outcome = json.loads(head) if newline else None
    except ValueError:
        outcome = None
    parts = _parts(outcome, body)
    if code == 0 and isinstance(outcome, dict) and parts is not None:
        if outcome["error"] == "failed" and errors:
            logger.error("query process: %s", errors.decode("utf-8", "replace"))
        return outcome, parts
    if errors:
        logger.warning("query process: %s", errors.decode("utf-8", "replace"))
    message = _("The query process ended with exit code {code} and without a complete result.")
    raise core.CommandError(message.format(code=code))


def _parts(outcome: object, body: bytes) -> list[str] | None:
    """The texts in body by the lengths under parts of the outcome, or None if the output is
    incomplete. Without parts, body is one text."""
    if not isinstance(outcome, dict) or outcome.get("bytes") != len(body):
        return None
    lengths = outcome.get("parts", [len(body)])
    if not isinstance(lengths, list) or sum(lengths) != len(body):
        return None
    texts = []
    start = 0
    for length in lengths:
        texts.append(body[start : start + length].decode("utf-8"))
        start += length
    return texts


def tool_timeout_message(name: str, seconds: int) -> str:
    """Message of a tool besides ask_sparql and the team commands after the time limit."""
    message = ngettext(
        "{command} did not finish within {n} second, the limit of understander-mcp. "
        "`understander {command}` prints the result in the project folder with the same "
        "arguments and --json.",
        "{command} did not finish within {n} seconds, the limit of understander-mcp. "
        "`understander {command}` prints the result in the project folder with the same "
        "arguments and --json.",
        seconds,
    )
    return message.format(command=name, n=seconds)


def _query_message(outcome: dict, command: commands.TeamCommand | None, max_rows: int) -> str:
    """Message of the command for the error that a query process names. ask_sparql names an
    invalid query like ask --verbose, because an agent corrects its query with the message of
    the parser."""
    error = outcome["error"]
    detail = outcome.get("detail", "")
    name = "ask" if command is None else command.name
    if error == "syntax":
        if command is None:
            return core.ask_syntax_message(detail, verbose=True)
        return core.team_syntax_message(command, detail)
    if error == "substitution" and command is not None:
        return core.substitution_message(command, detail)
    if error == "service":
        return core.service_message(name)
    if error == "too-many":
        return core.too_many_message(graph.TooManyError(triples=outcome["triples"]), max_rows, name)
    message = _(
        "The result is larger than {n} bytes, the limit of understander-mcp. Query fewer "
        "columns or shorter values, or add LIMIT to the query if it has too many matches."
    )
    return message.format(n=graph.MAX_OUTPUT_BYTES)


def _kill(process: Process) -> None:
    """End a process. Under Windows, TerminateProcess only starts the end."""
    if process.returncode is None:
        # OSError if the process ended in the meantime
        with suppress(OSError):
            process.kill()


def _limits(command: commands.TeamCommand | None, values: dict[str, Any]) -> tuple[int, int]:
    """Time limit and limit for rows of a call.

    A parameter of a team command named like a limit takes the place of its argument, and the
    limit keeps its default.
    """
    names = {param.name for param in command.params} if command is not None else set()
    seconds = graph.TIMEOUT if TIMEOUT.name in names else values[TIMEOUT.name]
    max_rows = graph.MAX_ROWS if MAX_ROWS.name in names else values[MAX_ROWS.name]
    return seconds, max_rows


def _json(data: object, name: str) -> str:
    """Output of the command with --json, within the limit for the size of a result."""
    return tools.output(data, name, graph.MAX_OUTPUT_BYTES)


def _result(texts: list[str], *, error: bool) -> types.CallToolResult:
    if sum(len(text.encode("utf-8")) for text in texts) > graph.MAX_OUTPUT_BYTES:
        message = _("The tool response exceeds the limit of {n} bytes.")
        texts = [message.format(n=graph.MAX_OUTPUT_BYTES)]
        error = True
    content = [types.TextContent(type="text", text=text) for text in texts]
    return types.CallToolResult(content=content, is_error=error)


def team_spec(command: commands.TeamCommand) -> Spec:
    """Tool of a team command. A parameter named like a limit takes the place of the limit."""
    params = tuple(
        Arg(
            p.name,
            "string",
            ("A text. " if p.text else DOCUMENT_ARG + ". ") + p.description,
            required=True,
        )
        for p in command.params
    )
    names = {p.name for p in params}
    limits = tuple(a for a in (TIMEOUT, MAX_ROWS) if a.name not in names)
    return Spec(command.description, params + limits)


def schema(args: tuple[Arg, ...]) -> dict[str, Any]:
    """JSON Schema of the arguments of a tool."""
    properties: dict[str, Any] = {}
    for arg in args:
        prop: dict[str, Any] = (
            {"type": "array", "items": {"type": "string"}}
            if arg.kind == "strings"
            else {"type": arg.kind}
        )
        prop["description"] = arg.description
        if arg.kind == "integer":
            prop["minimum"] = arg.minimum
        if arg.default is not None:
            prop["default"] = arg.default
        properties[arg.name] = prop
    result: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    required = [arg.name for arg in args if arg.required]
    if required:
        result["required"] = required
    return result


def parse_arguments(
    tool: str, args: tuple[Arg, ...], arguments: dict[str, Any] | None
) -> dict[str, Any]:
    """Values of the arguments, texts in NFC like the text of the documents."""
    given = arguments or {}
    known = {arg.name for arg in args}
    for name in given:
        if name not in known:
            message = _("{tool} has no argument {name}.")
            raise core.CommandError(message.format(tool=tool, name=name))
    values: dict[str, Any] = {}
    for arg in args:
        if arg.name in given:
            values[arg.name] = _value(tool, arg, given[arg.name])
        elif arg.required:
            message = _("{tool} needs the argument {name}.")
            raise core.CommandError(message.format(tool=tool, name=arg.name))
        else:
            values[arg.name] = arg.default
    views_given = [n for n in ("id", "why", "what_if") if values.get(n) is not None]
    if tool == "visualize" and len(views_given) > 1:
        raise core.CommandError(_("`visualize` takes at most one of id, why and what_if."))
    return values


def _value(tool: str, arg: Arg, value: object) -> object:
    if arg.kind == "string" and isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if arg.kind == "strings" and isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(unicodedata.normalize("NFC", v) for v in value)
    if (
        arg.kind == "integer"
        and isinstance(value, int)
        and not isinstance(value, bool)
        and value >= arg.minimum
    ):
        return value
    if arg.kind == "boolean" and isinstance(value, bool):
        return value
    if arg.kind == "string":
        message = _("The argument {name} of {tool} must be a text.")
    elif arg.kind == "strings":
        message = _("The argument {name} of {tool} must be a list of texts.")
    elif arg.kind == "boolean":
        message = _("The argument {name} of {tool} must be true or false.")
    else:
        message = _("The argument {name} of {tool} must be a whole number of {minimum} or more.")
    raise core.CommandError(message.format(name=arg.name, tool=tool, minimum=arg.minimum))


def main(argv: list[str] | None = None) -> int:
    """Serve the project over stdio until the client ends the connection.

    The project folder is the current folder, or the folder of the file that --config names.
    """
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    given = sys.argv[1:] if argv is None else argv
    arguments = [unicodedata.normalize("NFC", a) for a in given]
    project = project_folder(arguments)
    i18n.activate(language(project))
    parser = argparse.ArgumentParser(
        prog="understander-mcp",
        description=_("Serve the commands of understander as tools of an MCP server over stdio."),
    )
    core.add_global_options(parser)
    parser.parse_args(arguments)
    message = core.config_name_message(config_option(arguments))
    if message:
        sys.stderr.write(core.printable(message) + "\n")
        return core.EXIT_ERROR
    team, warnings = commands.load(project)
    for warning in warnings:
        sys.stderr.write(core.printable(warning) + "\n")
    with suppress(KeyboardInterrupt):
        anyio.run(Tools(project, team).serve)
    return 0
