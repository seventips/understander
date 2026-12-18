"""Arguments and options that several commands share, with their help texts and types."""

from __future__ import annotations

import argparse

from understander import graph
from understander.i18n import _


def pattern_help() -> str:
    return _("{node}; or the start of IDs followed by *").format(node=node_help())


def node_help() -> str:
    return _(
        "ID of a document as `understander list` shows it, or the name of its file as in a "
        "link; for a section or block # and its ID after it, for a block also #^ as in a link"
    )


def document_help() -> str:
    return _(
        "ID of a document as `understander list` shows it, or the name of its file as in a link"
    )


def add_filters(parser: argparse.ArgumentParser, *options: str) -> None:
    """Filters that take several values, repeated or separated by commas."""
    helps = {
        "type": (_("TYPE"), _("only documents of this document type")),
        "namespace": ("NAMESPACE", _("only documents whose ID starts with NAMESPACE/")),
        "owner": ("OWNER", _("only documents of this owner")),
        "tag": ("TAG", _("only documents with this tag")),
    }
    for option in options:
        metavar, text = helps[option]
        parser.add_argument(
            f"--{option}",
            action="append",
            default=[],
            metavar=metavar,
            help=_("{filter}; repeat it or separate values with commas").format(filter=text),
        )


def relation_help() -> str:
    return _(
        "only relationships of this relation; give the field name as it stands in the "
        "documents or the key from understander.yml; repeat it or separate values with commas"
    )


def depth(value: str) -> int:
    """Value of --depth: a whole number of 1 or more."""
    number = int(value) if value.isdecimal() else 0
    if number < 1:
        message = _("'{value}' is not a whole number of 1 or more")
        raise argparse.ArgumentTypeError(message.format(value=value))
    return number


def add_limits(parser: argparse.ArgumentParser) -> None:
    """--timeout and --max-rows of ask and the team commands."""
    parser.add_argument(
        "--timeout",
        type=_limit,
        default=graph.TIMEOUT,
        metavar=_("SECONDS"),
        help=_("end the query after this many seconds, 0 for no limit (default: {n})").format(
            n=graph.TIMEOUT
        ),
    )
    parser.add_argument(
        "--max-rows",
        type=_limit,
        default=graph.MAX_ROWS,
        metavar="N",
        help=_("print at most this many rows or triples, 0 for no limit (default: {n})").format(
            n=graph.MAX_ROWS
        ),
    )
    parser.add_argument(
        "--max-output-bytes",
        type=_limit,
        default=graph.MAX_OUTPUT_BYTES,
        metavar="N",
        help=_("print at most this many bytes, 0 for no limit (default: {n})").format(
            n=graph.MAX_OUTPUT_BYTES
        ),
    )


def _limit(value: str) -> int:
    """Value of --timeout, --max-rows or --max-output-bytes: a whole number of 0 or more."""
    number = int(value) if value.isdecimal() else -1
    if number < 0:
        message = _("'{value}' is not a whole number of 0 or more")
        raise argparse.ArgumentTypeError(message.format(value=value))
    return number
