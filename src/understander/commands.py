"""Team commands: each file *.rq under .understander/commands/ and in the folder under
import.commands.

A file holds a SPARQL query with header lines. understander checks the text of each file when it
starts and reports a broken file with its name; the other commands stay available.
Whether the engine can set a value for each parameter shows when the command is called: the check
runs no query, so that a slow query holds up no other call.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander.i18n import N_, _
from understander.project import imported_commands, inside_project

if TYPE_CHECKING:
    from pathlib import Path

COMMANDS_DIR = ".understander/commands"
SUFFIX = ".rq"
# Lowercase letters a to z, digits and hyphens, starting with a letter, a hyphen only between two
# letters or digits
NAME_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
# The commands of understander, also those of later versions
STANDARD_COMMANDS = frozenset(
    {
        "join",
        "create-folders",
        "teach-agents",
        "explain",
        "read",
        "check",
        "about",
        "list",
        "tags",
        "search",
        "why",
        "what-if",
        "path",
        "status",
        "stats",
        "ask",
        "visualize",
    }
)
# The groups of the standard commands in the help of understander and in SKILL.md, in this
# order
CONNECTIONS = N_("Show connections")
DOMAIN_QUESTIONS = N_("Answer domain questions")
COMMAND_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (N_("Set up the project"), ("join", "explain", "create-folders", "teach-agents")),
    (N_("Read and check documents"), ("read", "check")),
    (N_("Find and count documents"), ("list", "search", "tags", "stats")),
    (CONNECTIONS, ("about", "path", "visualize")),
    (DOMAIN_QUESTIONS, ("why", "what-if", "status")),
    (N_("Your own queries"), ("ask",)),
)
# The sentence under the heading of a group in the help of understander
GROUP_NOTES = {
    CONNECTIONS: N_(
        "Each relationship as it stands in the documents. What it means is up to the reader."
    ),
    DOMAIN_QUESTIONS: N_(
        "Answers from the meaning of the reserved relations. `understander explain --relations` "
        "shows which of them the project uses."
    ),
}


@dataclass(frozen=True)
class Param:
    """Argument of a team command. text: the value is a text, otherwise the short form of a
    document."""

    name: str
    text: bool
    description: str


@dataclass(frozen=True)
class TeamCommand:
    name: str
    description: str
    params: tuple[Param, ...]
    query: str
    # Path relative to the project folder, for messages
    file: str


def load(project: Path) -> tuple[list[TeamCommand], list[str]]:
    """Team commands of the project sorted by name, and a warning for each broken file.

    An imported and an own file with the same name give a warning with both paths, and the
    command is not available.
    """
    own, warnings = _load_folder(project, COMMANDS_DIR, missing_ok=True)
    folder = imported_commands(project)
    if folder is None:
        return own, warnings
    imported, more = _load_folder(project, folder, missing_ok=False)
    warnings += more
    by_name = {c.name: c for c in imported}
    commands = []
    for command in own:
        other = by_name.pop(command.name, None)
        if other is None:
            commands.append(command)
        else:
            message = _(
                "Warning: {file} and {other} give the same command {name}. It is not available."
            )
            warnings.append(message.format(file=other.file, other=command.file, name=command.name))
    commands += by_name.values()
    return sorted(commands, key=lambda c: c.name), warnings


def _load_folder(
    project: Path, folder: str, *, missing_ok: bool
) -> tuple[list[TeamCommand], list[str]]:
    """Team commands of one folder relative to the project folder, sorted by name."""
    if not inside_project(project, project / folder):
        message = _("Warning: {folder} leads outside the project folder. Its commands are skipped.")
        return [], [message.format(folder=folder)]
    try:
        with os.scandir(project / folder) as found:
            entries = sorted(e.name for e in found if e.name.endswith(SUFFIX))
    except OSError as e:
        # The own folder is optional, a missing imported folder shows that the import is missing
        if missing_ok and isinstance(e, FileNotFoundError):
            return [], []
        message = _("Warning: {folder} cannot be read: {error}")
        return [], [message.format(folder=folder, error=e)]
    commands, warnings = [], []
    for entry in entries:
        path = project / folder / entry
        if path.is_dir():
            continue
        file = unicodedata.normalize("NFC", f"{folder}/{entry}" if folder else entry)
        command, problem = _read(project, path, file)
        if command:
            commands.append(command)
        else:
            warnings.append(_warning(file, problem))
    return commands, warnings


def _warning(file: str, problem: str) -> str:
    return _("Warning: {file} is not available as a command. {problem}").format(
        file=file, problem=problem
    )


def _read(project: Path, path: Path, file: str) -> tuple[TeamCommand | None, str]:
    """The command of the file, or None and the problem of the file."""
    if not inside_project(project, path):
        message = _("It leads to {path}, outside the project folder.")
        return None, message.format(path=os.path.realpath(path))
    name = unicodedata.normalize("NFC", path.name.removesuffix(SUFFIX))
    problem = _name_problem(name)
    if problem:
        return None, problem
    try:
        text = unicodedata.normalize("NFC", path.read_bytes().decode("utf-8-sig"))
    except UnicodeDecodeError:
        return None, _("The file is not saved as UTF-8.")
    except OSError as e:
        return None, _("It cannot be read: {error}").format(error=e)
    description, params = _header(text)
    problem = _header_problem(description, params)
    if problem:
        return None, problem
    return TeamCommand(name, description, tuple(params), text, file), ""


def _name_problem(name: str) -> str:
    """Why the name of a file gives no command, or an empty text."""
    if not NAME_RE.fullmatch(name):
        return _(
            "The name of a command consists of lowercase letters a to z, digits and hyphens "
            "and starts with a letter."
        )
    if name in STANDARD_COMMANDS:
        return _("{name} is a standard command of understander.").format(name=name)
    return ""


def _header_problem(description: str, params: list[Param]) -> str:
    """Why the header lines give no command, or an empty text."""
    if not description:
        return _("The line # description: is missing.")
    names = [p.name for p in params]
    return next(filter(None, (_param_problem(name, names) for name in names)), "")


def _param_problem(name: str, names: list[str]) -> str:
    """Why the name of a parameter is invalid, or an empty text."""
    if not name:
        return _("A line # param: has no name.")
    try:
        ox.Variable(name)
    except ValueError:
        message = _("The parameter name {name} is no valid name of a SPARQL variable, such as id.")
        return message.format(name=name)
    if names.count(name) > 1:
        return _("The parameter {name} has more than one line # param:.").format(name=name)
    return ""


def _header(text: str) -> tuple[str, list[Param]]:
    """Description and parameters from the lines # description: and # param:.

    Header lines are the comment lines before the first line of the query. Empty
    lines may stand between them.
    """
    description = ""
    params = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("#"):
            break
        key, _colon, value = stripped[1:].partition(":")
        key, value = key.strip(), value.strip()
        if key == "description" and not description:
            description = value
        elif key == "param":
            name, rest = [*value.split(None, 1), "", ""][:2]
            text_kind = rest.startswith("(text)")
            if text_kind:
                rest = rest.removeprefix("(text)").strip()
            params.append(Param(name, text_kind, rest))
    return description, params
