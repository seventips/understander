"""understander read: read the documents and save the state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander.cli.output import EXIT_OK, print_json, say
from understander.core import load_config, read_json, read_project
from understander.i18n import _, ngettext
from understander.project import CONFIG_FILE

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser
    from understander.config import Config


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    read = subparsers.add_parser(
        "read",
        help=_("read the documents and save the state for the other commands"),
        description=_(
            "Read all documents and save the state that the other commands answer from. Run it "
            "after each change to the documents or to understander.yml."
        ),
    )
    read.add_argument(
        "--json",
        action="store_true",
        help=_("print the result as JSON"),
    )
    read.set_defaults(handler=run_read)


def run_read(project: Path, args: argparse.Namespace) -> int:
    result = read_project(project)
    counts = result.counts
    # Findings from reading only, the rules are the task of check
    findings = len(result.findings)
    if args.json:
        print_json(read_json(result))
        return EXIT_OK
    # One call of ngettext per text, so that Babel finds both forms of each
    parts = [
        (ngettext("{n} document", "{n} documents", counts.documents), counts.documents),
        (ngettext("{n} section", "{n} sections", counts.sections), counts.sections),
        (ngettext("{n} block", "{n} blocks", counts.blocks), counts.blocks),
        (
            ngettext("{n} relationship", "{n} relationships", counts.relationships),
            counts.relationships,
        ),
        # A mention is a link without a field name, the triples are in --json
        (
            ngettext(
                "{n} link without a field name", "{n} links without a field name", counts.mentions
            ),
            counts.mentions,
        ),
    ]
    if counts.documents:
        say(", ".join(text.format(n=n) for text, n in parts))
    else:
        say(no_documents_message(load_config(project)))
    if findings:
        message = ngettext(
            "{n} finding while reading. `understander check` lists it with the violations of "
            "the rules.",
            "{n} findings while reading. `understander check` lists them with the violations of "
            "the rules.",
            findings,
        )
        say(message.format(n=findings))
    elif counts.documents:
        say(_("Check the documents with: `understander check`"))
    return EXIT_OK


def no_documents_message(config: Config) -> str:
    """Line of read without documents, with the folders it read. In the import mode the
    folders stand under paths."""
    paths = config.read_paths()
    imported = config.ontology_file is not None
    if not paths:
        if imported:
            message = _("No documents found. No document type has an entry under paths in {file}.")
        else:
            message = _("No documents found. No document type in {file} has the key path.")
        return message.format(file=CONFIG_FILE)
    if imported:
        message = _(
            "No documents found. understander reads the .md files in the folders under paths "
            "in {file}: {paths}"
        )
    else:
        message = _(
            "No documents found. understander reads the .md files in the folders under path in "
            "{file}: {paths}"
        )
    # The empty path is the project folder
    return message.format(file=CONFIG_FILE, paths=", ".join(p or "." for p in paths))
