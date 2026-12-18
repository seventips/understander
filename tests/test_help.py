"""The help of understander: the commands in groups and the names of their arguments."""

import re
import shutil
from collections import Counter

import pytest

from tests.conftest import TESTSUITE
from understander import commands
from understander.cli import main

HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"
# The groups of the standard commands, each command with its positional arguments
GROUPS = [
    ("Set up the project:", ["join", "explain [KEY]", "create-folders", "teach-agents"]),
    ("Read and check documents:", ["read", "check"]),
    ("Find and count documents:", ["list", "search WORD", "tags", "stats"]),
    ("Show connections:", ["about ID", "path FROM TO", "visualize [ID]"]),
    ("Answer domain questions:", ["why ID", "what-if ID", "status"]),
    ("Your own queries:", ["ask [QUERY]"]),
]
TEAM = "Commands of the team from .understander/commands/:"
NO_TEAM = "A team adds commands as SPARQL files under .understander/commands/."


def help_text(monkeypatch, capsys, folder, *args: str) -> str:
    """Output of a call with --help, which argparse ends with SystemExit."""
    monkeypatch.chdir(folder)
    monkeypatch.setenv("COLUMNS", "100")
    with pytest.raises(SystemExit) as info:
        main(list(args))
    assert info.value.code == 0
    return capsys.readouterr().out


def sections(text: str) -> list[tuple[str, list[str]]]:
    """Each heading of the help with the command or option at the start of each of its entries.
    The note below a heading, which an empty line separates from the entries, is left out."""
    result: list[tuple[str, list[str]]] = []
    blocks = text.split("\n\n")
    for i, block in enumerate(blocks):
        lines = block.splitlines()
        if lines and re.fullmatch(r"\S.*:", lines[0]):
            result.append((lines[0], []))
            lines = lines[1:]
            if lines and blocks[i + 1 :] and blocks[i + 1].startswith("  "):
                continue
        elif not (result and block.startswith("  ")):
            continue
        result[-1][1].extend(
            re.split(r"\s{2,}", line.strip())[0] for line in lines if re.match(r"  \S", line)
        )
    return result


def notes(text: str) -> dict[str, str]:
    """The note below each heading of a group, in one line."""
    found = {}
    blocks = text.split("\n\n")
    for i, block in enumerate(blocks[:-1]):
        heading, _, rest = block.partition("\n")
        if re.fullmatch(r"\S.*:", heading) and rest and blocks[i + 1].startswith("  "):
            found[heading] = " ".join(rest.split())
    return found


def test_help_lists_standard_commands_in_groups_with_positional_arguments(
    project, monkeypatch, capsys
):
    found = sections(help_text(monkeypatch, capsys, project, "--help"))
    assert found[: len(GROUPS)] == GROUPS
    assert [heading for heading, _ in found[len(GROUPS) :]] == [TEAM, "options:"]


def test_help_explains_where_the_meaning_of_connections_and_answers_comes_from(
    project, monkeypatch, capsys
):
    assert notes(help_text(monkeypatch, capsys, project, "--help")) == {
        "Show connections:": (
            "Each relationship as it stands in the documents. What it means is up to the reader."
        ),
        "Answer domain questions:": (
            "Answers from the meaning of the reserved relations. `understander explain "
            "--relations` shows which of them the project uses."
        ),
    }


def test_each_standard_command_stands_in_exactly_one_group(tmp_path, monkeypatch, capsys):
    names = Counter(name for _, group in commands.COMMAND_GROUPS for name in group)
    assert set(names) == commands.STANDARD_COMMANDS
    assert set(names.values()) == {1}
    # argparse names each command of the parser after an unknown one
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        main(["no-such-command"])
    choices = re.search(r"choose from (.*)\)", capsys.readouterr().err)
    assert choices is not None
    assert set(re.findall(r"[a-z][a-z-]*", choices.group(1))) == commands.STANDARD_COMMANDS


def test_help_names_command_in_usage_line_and_points_to_help_of_command(
    project, monkeypatch, capsys
):
    lines = help_text(monkeypatch, capsys, project, "--help").splitlines()
    assert lines[0] == "usage: understander [-h] [--version] [--config FILE] COMMAND ..."
    assert lines[-1] == "Help on a command: `understander COMMAND --help`"
    assert "{" not in "\n".join(lines)


def test_help_with_language_de_has_german_groups_and_usage_line(
    german_project, monkeypatch, capsys
):
    text = help_text(monkeypatch, capsys, german_project, "--help")
    lines = text.splitlines()
    assert lines[0] == "Aufruf: understander [-h] [--version] [--config DATEI] BEFEHL ..."
    assert lines[-1] == "Hilfe zu einem Befehl: `understander BEFEHL --help`"
    assert [heading for heading, _ in sections(text)] == [
        "Projekt einrichten:",
        "Dokumente lesen und prüfen:",
        "Dokumente finden und zählen:",
        "Verbindungen zeigen:",
        "Fachliche Fragen beantworten:",
        "Eigene Abfragen:",
        "Befehle des Teams aus .understander/commands/:",
        "Optionen:",
    ]
    assert "  explain [SCHLÜSSEL]" in text
    assert "  ask [ABFRAGE]" in text


def test_help_lists_team_commands_sorted_with_parameters_in_capitals(project, monkeypatch, capsys):
    found = dict(sections(help_text(monkeypatch, capsys, project, "--help")))
    assert found[TEAM] == [
        "in-conflict ID",
        "open-acs",
        "open-replaced",
        "open-srs",
        "release-gaps TAG",
    ]


def test_help_in_household_lists_team_command_with_parameter_in_capitals(monkeypatch, capsys):
    text = help_text(monkeypatch, capsys, HOUSEHOLD, "--help")
    found = dict(sections(text))
    assert found["Commands of the team from .understander/commands/:"] == [
        "after-replaced-instruction",
        "logs-for INSTRUCTION",
        "open-observations",
    ]
    assert NO_TEAM not in text
    text = help_text(monkeypatch, capsys, HOUSEHOLD, "logs-for", "--help")
    assert " ".join(text.split("\n\n")[0].split()).endswith(" INSTRUCTION")
    assert "\n  INSTRUCTION  " in text


@pytest.mark.parametrize("config", [True, False], ids=["without-commands", "without-config"])
def test_help_without_team_commands_says_how_a_team_adds_them(
    project, tmp_path, monkeypatch, capsys, config
):
    folder = project
    if config:
        shutil.rmtree(project / ".understander" / "commands")
    else:
        folder = tmp_path / "empty"
        folder.mkdir()
    text = help_text(monkeypatch, capsys, folder, "--help")
    assert f"\n{TEAM}\n  {NO_TEAM}\n\noptions:\n" in text


def test_help_of_a_command_has_no_groups(project, monkeypatch, capsys):
    text = help_text(monkeypatch, capsys, project, "why", "--help")
    assert text.startswith("usage: understander why ")
    assert "Set up the project:" not in text
    assert "Help on a command" not in text


ASK_NAMES = {"project": ("[QUERY]", "--file FILE"), "german_project": ("[ABFRAGE]", "--file DATEI")}


@pytest.mark.parametrize("fixture", ASK_NAMES)
def test_help_of_ask_names_query_and_file_in_capitals(request, monkeypatch, capsys, fixture):
    query, file = ASK_NAMES[fixture]
    text = help_text(monkeypatch, capsys, request.getfixturevalue(fixture), "ask", "--help")
    usage = " ".join(text.split("\n\n")[0].split())
    # Python 3.15 writes the two as (--file FILE | QUERY), earlier versions as [--file FILE] [QUERY]
    assert file in usage
    assert usage.split()[-1].strip("[]()") == query.strip("[]")


# The help in the household with the groups of commands and the description of each command
HOUSEHOLD_HELP = """\
usage: understander [-h] [--version] [--config FILE] COMMAND ...

Reads a team's Markdown documents, checks rules and answers questions.

Set up the project:
  join                  set up the project: understander.yml as a scaffold
  explain [KEY]         explain the configuration or one of its entries
  create-folders        create the folder of each document type that is missing
  teach-agents          write the skill and instructions for AI agents

Read and check documents:
  read                  read the documents and save the state for the other commands
  check                 list errors and warnings in the documents

Find and count documents:
  list                  list the documents
  search WORD           find the documents that contain a word
  tags                  list the tags with the number of their documents
  stats                 count documents, blocks and relationships

Show connections:
  Each relationship as it stands in the documents. What it means is up to the reader.

  about ID              show a document, section or block with its details and all
                        relationships
  path FROM TO          list the paths between two documents, sections or blocks
  visualize [ID]        draw the graph or a section of it as Mermaid or DOT

Answer domain questions:
  Answers from the meaning of the reserved relations. `understander explain --relations`
  shows which of them the project uses.

  why ID                show what a document, section or block goes back to
  what-if ID            show what is affected if a document, section or block changes
  status                show conflicts, replaced documents and cycles

Your own queries:
  ask [QUERY]           run a SPARQL query on the graph

Commands of the team from .understander/commands/:
  after-replaced-instruction
                        Maintenance logs that were carried out per a replaced instruction, with
                        the instruction that replaces it
  logs-for INSTRUCTION  Maintenance logs for an instruction with their observations
  open-observations     Observations from maintenance logs that no decision and no instruction
                        refers to yet

options:
  -h, --help            show this help message and exit
  --version, -V         print the version and exit
  --config, -c FILE     path to understander.yml, whose folder is the project folder (default:
                        understander.yml in the current folder)

Help on a command: `understander COMMAND --help`
"""


def test_help_in_household_shows_commands_in_groups(monkeypatch, capsys):
    monkeypatch.chdir(HOUSEHOLD)
    monkeypatch.setenv("COLUMNS", "97")
    with pytest.raises(SystemExit) as info:
        main(["--help"])
    assert info.value.code == 0
    # argparse before Python 3.13 writes an option with a short form as --config FILE, -c FILE
    head, _, tail = capsys.readouterr().out.partition("\noptions:\n")
    expected_head, _, expected_tail = HOUSEHOLD_HELP.partition("\noptions:\n")
    assert head == expected_head
    assert tail.endswith(expected_tail.rpartition("\n\n")[2])
