"""understander visualize: draw the graph as Mermaid or DOT."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from understander import views, visualize
from understander.cli.options import depth, document_help, relation_help
from understander.cli.output import EXIT_OK, say
from understander.cli.state import current_graph
from understander.core import View, escaped, json_text, load_config, make_picture, split_values
from understander.i18n import _

if TYPE_CHECKING:
    import argparse

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    """visualize with its views and output formats."""
    parser = subparsers.add_parser(
        "visualize",
        help=_("draw the graph or a section of it as Mermaid or DOT"),
        description=_(
            "Draw all documents with their relationships, the neighbourhood of a document like "
            "`about`, or with --why and --what-if the origin or impact of a document, section or "
            "block, as Mermaid, Mermaid in Markdown or DOT."
        ),
    )
    view = parser.add_mutually_exclusive_group()
    view.add_argument(
        "id",
        nargs="?",
        metavar=_("ID"),
        help=_("{document}; draws its neighbourhood like `about`").format(document=document_help()),
    )
    view.add_argument(
        "--why",
        metavar=_("ID"),
        help=_("draw what a document, section or block goes back to, like `why`"),
    )
    view.add_argument(
        "--what-if",
        metavar=_("ID"),
        help=_("draw what is affected if a document, section or block changes, like `what-if`"),
    )
    parser.add_argument(
        "--with-bindings",
        action="store_true",
        help=_("with --what-if: also draw what each of these documents goes back to, like `why`"),
    )
    parser.add_argument(
        "--namespace",
        action="append",
        default=[],
        metavar="NAMESPACE",
        help=_(
            "without ID: only documents whose ID starts with NAMESPACE/; repeat it or separate "
            "values with commas"
        ),
    )
    parser.add_argument(
        "--type",
        action="append",
        default=[],
        metavar=_("TYPE"),
        help=_(
            "without ID: only documents of this document type; repeat it or separate values with "
            "commas"
        ),
    )
    parser.add_argument(
        "--tag",
        action="append",
        default=[],
        metavar="TAG",
        help=_(
            "without ID: only documents with this tag; with ID, --why and --what-if: only nodes "
            "whose document has this tag; repeat it or separate values with commas"
        ),
    )
    parser.add_argument(
        "--depth",
        type=depth,
        metavar="N",
        help=_(
            "show at most N steps: below the node with --why and --what-if (default: {n}), in "
            "each direction with ID (default: {m})"
        ).format(n=views.TREE_DEPTH, m=views.ABOUT_DEPTH),
    )
    parser.add_argument(
        "--relation",
        action="append",
        default=[],
        metavar=_("RELATION"),
        help=_("with ID: {relation}").format(relation=relation_help()),
    )
    parser.add_argument(
        "--format",
        choices=["mermaid", "markdown", "dot"],
        default="mermaid",
        metavar="FORMAT",
        help=_(
            "mermaid for Mermaid, markdown for Mermaid in a Markdown code block, dot for Graphviz "
            "(default: mermaid)"
        ),
    )
    parser.add_argument(
        "--no-edge-labels",
        action="store_true",
        help=_("draw the edges without field names"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        metavar=_("FILE"),
        help=_("write to this file instead of stdout"),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help=_("print documents, sections, blocks and edges as JSON"),
    )
    parser.set_defaults(handler=run_visualize)


def run_visualize(project: Path, args: argparse.Namespace) -> int:
    """The graph or a section of it as Mermaid, Mermaid in Markdown, DOT or JSON."""
    config = load_config(project)
    store, _index = current_graph(project, config)
    model = views.Model(store, config)
    details = visualize.Details(store, model)
    picture, note = make_picture(store, config, model, details, view_of(args))
    if note:
        say(note, error=True)
    if args.json:
        text = escaped(json_text(visualize.picture_json(model, picture))) + "\n"
    else:
        draw = {
            "mermaid": visualize.to_mermaid,
            "markdown": visualize.to_markdown,
            "dot": visualize.to_dot,
        }[args.format]
        text = draw(model, details, picture, edge_labels=not args.no_edge_labels)
    if args.output:
        args.output.write_text(text, encoding="utf-8", newline="\n")
    else:
        say(text, end="")
    return EXIT_OK


def view_of(args: argparse.Namespace) -> View:
    return View(
        args.id,
        args.why,
        args.what_if,
        split_values(args.namespace),
        split_values(args.type),
        split_values(args.tag),
        args.with_bindings,
        args.depth,
        split_values(args.relation),
    )
