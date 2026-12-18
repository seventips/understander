"""understander stats: count documents, blocks and relationships."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING

from understander import reports, views
from understander.cli.options import add_filters
from understander.cli.output import EXIT_OK, joined, print_json, say, table_block
from understander.cli.state import current_graph
from understander.core import filters_of, load_config
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser
    from understander.config import Config


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    stats = subparsers.add_parser(
        "stats",
        help=_("count documents, blocks and relationships"),
        description=_(
            "Count the documents by document type, namespace, owner and tag, the blocks by block "
            "type and the relationships by relation. With --tag only the documents with the tag, "
            "their blocks and the relationships between them."
        ),
    )
    add_filters(stats, "tag")
    stats.add_argument("--json", action="store_true", help=_("print the result as JSON"))
    stats.set_defaults(handler=run_stats)


def run_stats(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, index = current_graph(project, config)
    model = views.Model(store, config)
    numbers = reports.stats(model, filters_of(vars(args)).tags, index.read_at)
    if args.json:
        print_json(asdict(numbers))
    else:
        say("\n".join(stats_lines(config, numbers)))
    return EXIT_OK


def local_time(utc: str) -> str:
    """A time in UTC as ISO 8601, in local time with its offset to UTC."""
    return datetime.fromisoformat(utc).astimezone().isoformat(timespec="seconds")


def stats_lines(config: Config, numbers: reports.Stats) -> list[str]:
    """The counts, a table for each group and the time of the last read."""

    def counts(values: dict[str, int], *, label: bool = False) -> list[list[str]]:
        return [[config.label(k) if label else k, str(n)] for k, n in values.items()]

    tags = [*counts(numbers.by_tag), [_("(none)"), str(numbers.untagged)]]
    relations = [[k, config.relations[k].field, str(n)] for k, n in numbers.by_relation.items()]
    documents = _("documents")
    return joined(
        [
            [
                _("documents: {n}").format(n=numbers.documents),
                _("blocks: {n}").format(n=numbers.blocks),
                _("relationships: {n}").format(n=numbers.relationships),
            ],
            table_block(
                _("Documents by type"), [_("type"), documents], counts(numbers.by_type, label=True)
            ),
            table_block(
                _("Documents by namespace"),
                [_("namespace"), documents],
                counts(numbers.by_namespace),
            ),
            table_block(_("Documents by owner"), [_("owner"), documents], counts(numbers.by_owner)),
            table_block(_("Documents by tag"), [_("tag"), documents], tags),
            table_block(
                _("Blocks by block type"),
                [_("block type"), _("blocks")],
                counts(numbers.by_block_type, label=True),
            ),
            table_block(
                _("Relationships by relation"),
                [_("relation"), _("field"), _("relationships")],
                relations,
            ),
            [_("read at: {time}").format(time=local_time(numbers.read_at))],
        ]
    )
