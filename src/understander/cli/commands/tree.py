"""understander why and what-if: what a node goes back to and what it affects."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from understander import views
from understander.cli.options import depth, node_help
from understander.cli.output import EXIT_OK, print_json, say
from understander.cli.state import current_graph
from understander.config import ConfigError, OutsideError, load, reserved_keys
from understander.core import (
    AFFECTED_LEVELS,
    follow_of,
    load_config,
    no_step_sentence,
    quoted,
    tree_view,
)
from understander.i18n import _, all_of

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(
    subparsers: argparse._SubParsersAction[CommandParser], project: Path | None
) -> None:
    """why and what-if."""
    why = subparsers.add_parser(
        "why",
        help=_("show what a document, section or block goes back to"),
        describe=lambda: _(
            "Show what a document, section or block goes back to. `why` follows only the "
            "reserved relations {relations}, because understander evaluates the meaning of these "
            "alone. The meaning of a relation that is not reserved is a text for the reader. "
            "`understander explain --relations` shows the field name and meaning of each "
            "relation of the project. A reference that is missing in the documents is missing in "
            "the answer. `understander about` shows all relationships."
        ).format(relations=followed_help(project, to_source=False)),
    )
    what_if = subparsers.add_parser(
        "what-if",
        help=_("show what is affected if a document, section or block changes"),
        describe=lambda: _(
            "Show what is affected when a document, section or block changes. `what-if` follows "
            "only the reserved relations {relations}, because understander evaluates the meaning "
            "of these alone. The meaning of a relation that is not reserved is a text for the "
            "reader. The first level is affected directly, each further level only if the "
            "entry above it changes. `understander explain --relations` shows the field name and "
            "meaning of each relation of the project. A reference that is missing in the "
            "documents is missing in the answer. `understander about` shows all relationships."
        ).format(relations=followed_help(project, to_source=True)),
    )
    for command, handler in ((why, run_why), (what_if, run_what_if)):
        command.add_argument("id", metavar=_("ID"), help=node_help())
        command.add_argument(
            "--depth",
            type=depth,
            metavar="N",
            help=_("show at most N steps below the node (default: {n})").format(n=views.TREE_DEPTH),
        )
        command.add_argument(
            "--tag",
            action="append",
            default=[],
            metavar="TAG",
            help=_(
                "show only nodes whose document has this tag; repeat it or separate values with "
                "commas"
            ),
        )
        command.add_argument(
            "--json",
            action="store_true",
            help=_("print the tree as JSON"),
        )
        command.set_defaults(handler=handler)


def followed_help(project: Path | None, *, to_source: bool) -> str:
    """The relations of the help of what-if with to_source, otherwise why: each key, and the
    field name of each relation that the project has; only the keys without a readable
    understander.yml."""
    fields: dict[str, str] = {}
    if project is not None:
        with contextlib.suppress(OSError, ConfigError, OutsideError):
            fields = {key: r.field for key, r in load(project).relations.items()}
    keys = reserved_keys(to_source=to_source)
    return all_of([f"{k} ('{fields[k]}')" if k in fields else k for k in keys])


def run_why(project: Path, args: argparse.Namespace) -> int:
    return _run_tree(project, args, to_source=False)


def run_what_if(project: Path, args: argparse.Namespace) -> int:
    return _run_tree(project, args, to_source=True)


def _run_tree(project: Path, args: argparse.Namespace, *, to_source: bool) -> int:
    config = load_config(project)
    store, _index = current_graph(project, config)
    follow = follow_of(depth=args.depth, tags=args.tag, text=not args.json)
    model, tree, note = tree_view(store, config, args.id, follow, to_source=to_source)
    if note:
        say(note, error=True)
    if args.json:
        print_json(views.tree_json(model, tree))
        return EXIT_OK
    lines = views.tree_lines(model, tree)
    if not follow.tags and not views.has_steps(tree):
        lines.append(no_step_sentence(model, tree))
        lines += [_("All relationships:"), "  understander about " + quoted(model.name(tree.root))]
    elif not follow.tags and not tree.steps:
        # Below the name of the document; the trees of its parts follow, so the call of about
        # is left out
        lines.insert(1, no_step_sentence(model, tree))
    if to_source and views.has_levels(tree):
        lines += ["", _(AFFECTED_LEVELS)]
    say("\n".join(lines))
    return EXIT_OK
