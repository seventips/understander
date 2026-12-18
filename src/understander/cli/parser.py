"""argparse classes and formatters for the help of understander."""

from __future__ import annotations

import argparse
import re
import textwrap
from typing import TYPE_CHECKING, Any

from understander import commands
from understander.core import EXIT_ERROR, add_global_options
from understander.i18n import _

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


class Parser(argparse.ArgumentParser):
    """The parser of understander, whose help lists the commands in groups.

    argparse lists subcommands as one list and writes all their names in braces into the usage
    line. format_help writes the groups of COMMAND_GROUPS and then the commands of the team
    instead, each command with its positional arguments as in its own help.
    """

    def __init__(self, team: list[str]) -> None:
        command = _("COMMAND")
        super().__init__(
            prog="understander",
            formatter_class=SpacesFormatter,
            description=_("Reads a team's Markdown documents, checks rules and answers questions."),
            epilog=_("Help on a command: `{prog} {command} --help`").format(
                prog="understander", command=command
            ),
        )
        add_global_options(self)
        # The parser of each command has the usual help
        self.commands = self.add_subparsers(
            dest="command", metavar=command, parser_class=CommandParser
        )
        # The handler of a command replaces this one
        self.set_defaults(handler=self.overview)
        self.team = team

    def overview(self, _project: Path, _args: argparse.Namespace) -> int:
        """Without a command the help, with exit code 2."""
        self.print_help()
        return EXIT_ERROR

    def format_help(self) -> str:
        formatter = self._get_formatter()
        formatter.add_usage(self.usage, self._actions, self._mutually_exclusive_groups)
        formatter.add_text(self.description)
        # The entries of the commands that add_parser makes for argparse's own list
        helps = {a.dest: a.help for a in self.commands._choices_actions}  # noqa: SLF001
        groups = [
            (_(title), commands.GROUP_NOTES.get(title), list(names))
            for title, names in commands.COMMAND_GROUPS
        ]
        groups.append((_("Commands of the team from .understander/commands/"), None, self.team))
        for title, note, names in groups:
            formatter.start_section(title)
            if note:
                formatter.add_text(_(note))
            if names:
                formatter.add_arguments(
                    [_listed(name, self.commands.choices[name], helps.get(name)) for name in names]
                )
            else:
                formatter.add_text(
                    _("A team adds commands as SPARQL files under .understander/commands/.")
                )
            formatter.end_section()
        formatter.start_section(self._optionals.title)
        formatter.add_arguments([a for a in self._actions if a.option_strings])
        formatter.end_section()
        formatter.add_text(self.epilog)
        return formatter.format_help()


class CommandParser(argparse.ArgumentParser):
    """The parser of a command. describe makes its description when its help shows, for a text
    that reads understander.yml, so that the other calls do not load it."""

    # The arguments of argparse pass through unchanged
    def __init__(
        self,
        *args: Any,  # noqa: ANN401
        describe: Callable[[], str] | None = None,
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        kwargs.setdefault("formatter_class", SpacesFormatter)
        super().__init__(*args, **kwargs)
        self.describe = describe

    def format_help(self) -> str:
        if self.describe is not None:
            self.description = self.describe()
        return super().format_help()


def _listed(name: str, parser: argparse.ArgumentParser, text: str | None) -> argparse.Action:
    """A command in the help of understander, with its positional arguments."""
    words = [name]
    # argparse offers the arguments of a parser only through this attribute
    for action in parser._actions:  # noqa: SLF001
        if action.option_strings or action.help == argparse.SUPPRESS:
            continue
        metavar = action.metavar if isinstance(action.metavar, str) else action.dest
        words.append(f"[{metavar}]" if action.nargs == "?" else metavar)
    return argparse.Action(option_strings=[], dest=name, metavar=" ".join(words), help=text)


class SpacesFormatter(argparse.HelpFormatter):
    """Wraps a help text only at spaces, so that a key or an option with a hyphen stays on one
    line; a word longer than the line stands whole."""

    def _split_lines(self, text: str, width: int) -> list[str]:
        return wrapped(" ".join(text.split()), width)

    def _fill_text(self, text: str, width: int, indent: str) -> str:
        return "\n".join(wrapped(" ".join(text.split()), width, indent, indent))


# A text in quotation marks or backticks, which the help keeps on one line so that it can be
# copied in one piece. A single quotation mark counts only where no letter or digit
# stands outside it, so that an apostrophe as in "project's" starts no such text.
QUOTED_RE = re.compile(r"`[^`]*`|\"[^\"]*\"|„[^“]*“|(?<!\w)'[^']*'(?!\w)")
# Takes the place of a space in such a text while textwrap wraps the lines; textwrap does not
# read it as a space, and no help text contains it
HELD_SPACE = "\x00"


def wrapped(text: str, width: int, first: str = "", further: str = "") -> list[str]:
    """The lines of the text, wrapped only at spaces outside quotation marks and backticks. The
    spaces inside stay ordinary spaces, so that a copied field name or call still works."""
    held = QUOTED_RE.sub(lambda m: m.group().replace(" ", HELD_SPACE), text)
    lines = textwrap.wrap(
        held,
        width,
        initial_indent=first,
        subsequent_indent=further,
        break_on_hyphens=False,
        break_long_words=False,
    )
    return [line.replace(HELD_SPACE, " ") for line in lines]


class LinesFormatter(SpacesFormatter):
    """Keeps the lines of a help text and wraps each line on its own. An indented line names a
    word and its meaning, and its continuation starts below the meaning."""

    def _split_lines(self, text: str, width: int) -> list[str]:
        lines = []
        for line in text.splitlines():
            term = TERM_RE.match(line)
            indent = " " * len(term.group()) if term else ""
            lines += wrapped(line, width, further=indent)
        return lines


# The indentation, the word and the spaces before its meaning in a line of LinesFormatter
TERM_RE = re.compile(r" +\S+ +")
