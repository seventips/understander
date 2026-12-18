"""understander check: list errors and warnings in the documents."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import agents
from understander.cli.output import EXIT_FINDINGS, EXIT_OK, print_json, say
from understander.cli.state import current_graph
from understander.core import check_findings, check_json, load_config
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    check = subparsers.add_parser(
        "check",
        help=_("list errors and warnings in the documents"),
        description=_(
            "List the errors in the documents: entries that understander cannot read and "
            "violations of the rules from understander.yml, together with the warnings that are "
            "switched on. Ends with exit code 1 if there are findings. `status` shows conflicts, "
            "replaced documents and cycles."
        ),
    )
    check.add_argument(
        "--json",
        action="store_true",
        help=_("print the findings as JSON"),
    )
    check.set_defaults(handler=run_check)


def run_check(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, index = current_graph(project, config)
    findings = check_findings(store, config, index)
    # Warnings follow the findings and leave the exit code as it is
    warnings = agents.warnings(project, config)
    if args.json:
        print_json(check_json(findings, warnings))
    else:
        if not findings:
            say(_("No findings."))
        for f in [*findings, *warnings]:
            say(f"{f.code} {f.file}:{f.line} {f.message}")
    return EXIT_FINDINGS if findings else EXIT_OK
