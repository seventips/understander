"""understander ask: run a SPARQL query on the graph."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander import graph
from understander.cli.options import add_limits
from understander.cli.output import EXIT_OK, markdown_table, say, stdout_is_terminal, text_table
from understander.cli.state import current_graph
from understander.config import Config, check_inside
from understander.core import (
    CommandError,
    ask_syntax_message,
    check_sparql,
    load_config,
    printable,
    result_as_json,
    service_message,
    timeout_message,
    too_many_message,
)
from understander.i18n import _, ngettext

if TYPE_CHECKING:
    import argparse

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    ask = subparsers.add_parser(
        "ask",
        help=_("run a SPARQL query on the graph"),
        description=_(
            "Run a SPARQL query on the state of the last `read`. The prefixes u:, o: and "
            "rdfs: are declared, and BASE is iri.base from understander.yml, so <TEAM/ID> names "
            "the document with that id."
        ),
    )
    source = ask.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "query",
        nargs="?",
        metavar=_("QUERY"),
        help=_("the query"),
    )
    source.add_argument(
        "--file",
        type=Path,
        metavar=_("FILE"),
        help=_("read the query from this file"),
    )
    ask.add_argument(
        "--json",
        action="store_true",
        help=_("print SELECT and ASK results as SPARQL 1.1 Query Results JSON"),
    )
    ask.add_argument(
        "--verbose",
        action="store_true",
        help=_("show the message of the SPARQL parser for an invalid query"),
    )
    add_limits(ask)
    ask.set_defaults(handler=run_ask)


def run_ask(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    text = args.query if args.file is None else _query_file(project, args.file)
    check_sparql(text)
    store, _index = current_graph(project, config)
    try:
        result = answer(store, config, text, args)
    except SyntaxError as e:
        raise CommandError(ask_syntax_message(e, verbose=args.verbose)) from None
    print_result(config, result, args)
    return EXIT_OK


def answer(
    store: ox.Store,
    config: Config,
    text: str,
    args: argparse.Namespace,
    substitutions: graph.Substitutions | None = None,
) -> ox.QueryBoolean | graph.Solutions | list[ox.Triple]:
    """Result of the query within the limits of args. SyntaxError reaches the caller."""
    command = args.command
    try:
        return graph.answer(
            store,
            config,
            text,
            timeout=args.timeout,
            max_rows=args.max_rows,
            max_bytes=args.max_output_bytes,
            substitutions=substitutions,
        )
    except graph.ServiceError:
        raise CommandError(service_message(command)) from None
    except graph.TimeLimitError:
        raise CommandError(timeout_message(args.timeout)) from None
    except graph.TooManyError as e:
        raise CommandError(too_many_message(e, args.max_rows, command)) from None
    except graph.TooLargeError:
        raise CommandError(too_large_message(args.max_output_bytes, command)) from None


def too_large_message(limit: int, command: str) -> str:
    """Message for a result over the limit of --max-output-bytes."""
    message = ngettext(
        "The result is larger than {n} byte. `understander {command}` prints no result. Query "
        "fewer columns or shorter values, add LIMIT to the query if it has too many matches, or "
        "set another limit with --max-output-bytes.",
        "The result is larger than {n} bytes. `understander {command}` prints no result. Query "
        "fewer columns or shorter values, add LIMIT to the query if it has too many matches, or "
        "set another limit with --max-output-bytes.",
        limit,
    )
    return message.format(n=limit, command=command)


def print_result(
    config: Config,
    result: ox.QueryBoolean | graph.Solutions | list[ox.Triple],
    args: argparse.Namespace,
) -> None:
    """Output of ask and the team commands within --max-output-bytes."""
    text = result_text(config, result, as_json=args.json)
    limit = args.max_output_bytes
    if limit and len(text.encode("utf-8")) > limit:
        raise CommandError(too_large_message(limit, args.command))
    say(text, end="")


def result_text(
    config: Config, result: ox.QueryBoolean | graph.Solutions | list[ox.Triple], *, as_json: bool
) -> str:
    """Text of a query result as ask prints it, with the line break at the end."""
    if isinstance(result, list) or as_json:
        return result_as_json(config, result)
    if isinstance(result, ox.QueryBoolean):
        return ("true" if result else "false") + "\n"
    # Before the table, so that the escapes count for the width of the columns
    rows = [
        [printable(graph.short(row[name], config)) for name in result.variables]
        for row in result.rows
    ]
    table = text_table if stdout_is_terminal() else markdown_table
    return ("\n".join(table(result.variables, rows)) if rows else _("No results.")) + "\n"


def _query_file(project: Path, path: Path) -> str:
    """The query in the file, relative to the current folder like a path in the shell."""
    check_inside(project, Path.cwd() / path, str(path))
    try:
        return unicodedata.normalize("NFC", (Path.cwd() / path).read_bytes().decode("utf-8-sig"))
    except FileNotFoundError:
        message = _("The query file {file} does not exist.").format(file=path)
        raise CommandError(message) from None
    except UnicodeDecodeError:
        message = _("The query file {file} is not saved as UTF-8.").format(file=path)
        raise CommandError(message) from None
