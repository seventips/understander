"""understander path: the paths between two documents, sections or blocks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import views
from understander.cli.options import depth, node_help
from understander.cli.output import EXIT_OK, print_json, say, say_hint
from understander.cli.state import current_graph
from understander.core import (
    PathHint,
    load_config,
    path_view,
    quoted,
    split_values,
    too_many_paths_message,
)
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    path = subparsers.add_parser(
        "path",
        help=_("list the paths between two documents, sections or blocks"),
        description=_(
            "List the paths between two documents, sections or blocks over the references of all "
            "relations. First `path` looks for the paths on which a change to FROM reaches TO, as "
            "with `what-if`. Without one, `path` looks for the paths on which FROM goes back to "
            "TO, as with `why`. Each reference stands as it is written in the document, the "
            "shortest paths first. A path does not switch between a document and its sections and "
            "blocks, because a reference in the front matter starts at the document and a "
            "reference in the text at the smallest block with an ID that contains it. Without a "
            "path, `path` names a call of `about`, "
            "because `about` also follows the relationships of sections and blocks."
        ),
    )
    path.add_argument("start", metavar=_("FROM"), help=node_help())
    path.add_argument("end", metavar=_("TO"), help=node_help())
    path.add_argument(
        "--depth",
        type=depth,
        default=views.PATH_DEPTH,
        metavar="N",
        help=_("at most N relationships on a path (default: {n})").format(n=views.PATH_DEPTH),
    )
    path.add_argument(
        "--tag",
        action="append",
        default=[],
        metavar="TAG",
        help=_(
            "only paths whose documents all have this tag; repeat it or separate values with commas"
        ),
    )
    path.add_argument("--json", action="store_true", help=_("print the paths as JSON"))
    path.set_defaults(handler=run_path)


def run_path(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, _index = current_graph(project, config)
    model, found, more, hint = path_view(
        store, config, (args.start, args.end), depth=args.depth, tags=args.tag
    )
    tags = split_values(args.tag)
    if more:
        say(too_many_paths_message(), error=True)
    if args.json:
        print_json([views.path_json(model, p) for p in found])
    elif not found:
        say(_("No results."))
    else:
        # Each node by its name, sorted by length and text
        lines = sorted((len(p.steps), views.path_text(model, p, model.name)) for p in found)
        say("\n".join(text for _length, text in lines))
    say_hint(None if hint is None else path_hint_text(model, hint, tags))
    return EXIT_OK


def path_hint_text(model: views.Model, hint: PathHint, tags: tuple[str, ...]) -> str:
    """The hint of path without a path: the call of about that shows the other end, with
    --depth from depth 2 on and the tags of path, or the call that shows all relationships of
    the start."""
    call = "  understander about " + quoted(model.name(hint.start))
    if hint.reached is None:
        return _("All relationships:") + "\n" + call
    if hint.depth > 1:
        call += f" --depth {hint.depth}"
    if tags:
        call += " --tag " + quoted(",".join(tags))
    message = _(
        "`about` also follows the relationships of sections and blocks and shows {reached} with "
        "depth {n}:"
    )
    return message.format(reached=model.name(hint.reached), n=hint.depth) + "\n" + call
