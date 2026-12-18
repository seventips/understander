"""understander about: a document, section or block with all relationships."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import views
from understander.cli.options import depth, pattern_help, relation_help
from understander.cli.output import EXIT_OK, print_json, say
from understander.cli.state import current_graph
from understander.core import about_follow, about_view, load_config
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    about = subparsers.add_parser(
        "about",
        help=_("show a document, section or block with its details and all relationships"),
        description=_(
            "Show a document, section or block with its details and all relationships in both "
            "directions. Each line is a relationship as it stands in a document. With --depth, "
            "each direction follows the relationships over several steps, for each document also "
            "those of its sections and blocks, for a section or block only its own. A link without "
            "a field name is a mention and "
            'appears under "mentions" or "mentioned in". For a single section or block, `about` '
            "also shows its heading or its block type and text. With * at the end, each document "
            "whose ID starts with the text before it."
        ),
    )
    about.add_argument("id", metavar=_("ID"), help=pattern_help())
    about.add_argument(
        "--depth",
        type=depth,
        default=views.ABOUT_DEPTH,
        metavar="N",
        help=_(
            "follow the relationships over at most N steps in each direction (default: {n})"
        ).format(n=views.ABOUT_DEPTH),
    )
    about.add_argument(
        "--relation",
        action="append",
        default=[],
        metavar=_("RELATION"),
        help=relation_help(),
    )
    about.add_argument(
        "--tag",
        action="append",
        default=[],
        metavar="TAG",
        help=_("only nodes whose document has this tag; repeat it or separate values with commas"),
    )
    about.add_argument(
        "--json",
        action="store_true",
        help=_("print the result as JSON"),
    )
    about.set_defaults(handler=run_about)


def run_about(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, _index = current_graph(project, config)
    follow = about_follow(config, args.depth, args.relation, args.tag, text=not args.json)
    model, view = about_view(store, config, args.id, follow)
    if args.json:
        if isinstance(view, list):
            print_json([views.about_json(model, v) for v in view])
        else:
            print_json(views.about_json(model, view))
    elif isinstance(view, list):
        blocks = ["\n".join(views.about_lines(model, v)) for v in view]
        say("\n\n".join(blocks) if blocks else _("No results."))
    else:
        say("\n".join(views.about_lines(model, view)))
    return EXIT_OK
