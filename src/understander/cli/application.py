"""Run understander: parse the arguments, run the command and turn errors into exit codes."""

from __future__ import annotations

import io
import sys
import unicodedata
from typing import TYPE_CHECKING

from understander import commands, i18n
from understander.cli.commands import (
    about,
    ask,
    check,
    create_folders,
    documents,
    explain,
    join,
    path,
    read,
    stats,
    status,
    teach_agents,
    team_commands,
    tree,
    visualize,
)
from understander.cli.output import say
from understander.cli.parser import Parser
from understander.config import OutsideError
from understander.core import EXIT_ERROR, CommandError, SuggestionError, config_name_message, quoted
from understander.i18n import _
from understander.project import config_option, language, project_folder

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable
    from pathlib import Path

# Convention of the shells for an interruption with Ctrl+C: 128 + signal 2
EXIT_INTERRUPTED = 130


def call_with(arguments: list[str], value: str) -> Callable[[str], str]:
    """The call of understander with the arguments, another value in place of value."""

    def call(new: str) -> str:
        words = list(arguments)
        for i, word in enumerate(words):
            if word == value:
                words[i] = new
                break
            # An option with its value after =, such as --why=ID
            if word.startswith("--") and word.endswith("=" + value):
                words[i] = word[: -len(value)] + new
                break
        return " ".join(["understander", *map(quoted, words)])

    return call


def main(argv: list[str] | None = None) -> int:
    """Run understander with the command line arguments."""
    _utf8_output()
    # Arguments are processed in NFC, like the text of the documents
    arguments = [unicodedata.normalize("NFC", a) for a in (sys.argv[1:] if argv is None else argv)]
    project = project_folder(arguments)
    # Before the parser, so that its help texts and errors are in the language of the project
    i18n.activate(language(project))
    message = config_name_message(config_option(arguments))
    if message:
        say(message, error=True)
        return EXIT_ERROR
    team, warnings = commands.load(project)
    for warning in warnings:
        say(warning, error=True)
    parser = _parser(team, project)
    args = parser.parse_args(arguments)
    handler: Callable[[Path, argparse.Namespace], int] = args.handler
    try:
        return handler(project, args)
    except SuggestionError as e:
        say(e.suggestion.text(call_with(arguments, e.suggestion.value)), error=True)
        return EXIT_ERROR
    except (CommandError, OutsideError) as e:
        say(str(e), error=True)
        return EXIT_ERROR
    except OSError as e:
        # File errors of the system, such as a file locked by another program
        say(f"understander: {e}", error=True)
        return EXIT_ERROR
    except KeyboardInterrupt:
        say(_("Interrupted."), error=True)
        return EXIT_INTERRUPTED


def _parser(
    team: list[commands.TeamCommand], project: Path | None = None
) -> argparse.ArgumentParser:
    parser = Parser([c.name for c in team])
    subparsers = parser.commands
    join.add_parsers(subparsers)
    create_folders.add_parsers(subparsers)
    teach_agents.add_parsers(subparsers)
    explain.add_parsers(subparsers, team)
    read.add_parsers(subparsers)
    check.add_parsers(subparsers)
    documents.add_parsers(subparsers)
    about.add_parsers(subparsers)
    tree.add_parsers(subparsers, project)
    path.add_parsers(subparsers)
    status.add_parsers(subparsers)
    stats.add_parsers(subparsers)
    ask.add_parsers(subparsers)
    visualize.add_parsers(subparsers)
    for command in team:
        team_commands.add_parsers(subparsers, command)
    return parser


def _utf8_output() -> None:
    """Write UTF-8 to stdout and stderr, also when the output is redirected to a file."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
