"""The team commands from .understander/commands."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander.cli.commands.ask import answer, print_result
from understander.cli.options import add_limits
from understander.cli.output import EXIT_OK
from understander.cli.state import current_graph
from understander.core import (
    CommandError,
    load_config,
    printable,
    substitution_message,
    team_argument,
    team_syntax_message,
)
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander import commands, graph
    from understander.cli.parser import CommandParser


def add_parsers(
    subparsers: argparse._SubParsersAction[CommandParser], command: commands.TeamCommand
) -> None:
    """Subcommand for a team command. argparse formats help texts with %."""
    description = printable(command.description).replace("%", "%%")
    parser = subparsers.add_parser(command.name, help=description, description=description)
    for i, param in enumerate(command.params):
        parser.add_argument(
            f"param_{i}",
            metavar=param.name.upper(),
            help=printable(param.description).replace("%", "%%"),
        )
    parser.add_argument(
        "--json",
        action="store_true",
        help=_("print SELECT and ASK results as SPARQL 1.1 Query Results JSON"),
    )
    add_limits(parser)
    parser.set_defaults(handler=run_team, team=command)


def run_team(project: Path, args: argparse.Namespace) -> int:
    """A team command: its query with the arguments as values of the parameters."""
    command: commands.TeamCommand = args.team
    config = load_config(project)
    store, _index = current_graph(project, config)
    values = [getattr(args, f"param_{i}") for i in range(len(command.params))]
    substitutions: graph.Substitutions = {
        ox.Variable(p.name): team_argument(store, config, p, v)
        for p, v in zip(command.params, values, strict=True)
    }
    try:
        result = answer(store, config, command.query, args, substitutions)
    except SyntaxError as e:
        raise CommandError(team_syntax_message(command, e)) from None
    except RuntimeError as e:
        # pyoxigraph checks the substitutions before it evaluates the query
        raise CommandError(substitution_message(command, e)) from None
    print_result(config, result, args)
    return EXIT_OK
