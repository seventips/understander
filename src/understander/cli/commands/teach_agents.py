"""understander teach-agents: write the skill and instructions for AI agents."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import agents
from understander.cli.output import EXIT_OK, say
from understander.core import CommandError, load_config
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    teach = subparsers.add_parser(
        "teach-agents",
        help=_("write the skill and instructions for AI agents"),
        description=_(
            "Write the skill .agents/skills/understander/SKILL.md and a block in AGENTS.md that "
            "help AI agents read the documents with understander."
        ),
    )
    teach.add_argument(
        "--claude-code",
        action="store_true",
        help=_("also write for Claude Code: CLAUDE.md and .claude/skills/understander"),
    )
    teach.set_defaults(handler=run_teach_agents)


def run_teach_agents(project: Path, args: argparse.Namespace) -> int:
    # The texts hold no value from understander.yml; loading it checks that this is a project
    load_config(project)
    try:
        report = agents.teach(project, claude_code=args.claude_code)
    except agents.AgentsError as e:
        raise CommandError(str(e)) from None
    for line in report:
        say(line)
    return EXIT_OK
