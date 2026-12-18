"""understander list, tags and search: find and count documents."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import reports, views
from understander.cli.options import add_filters
from understander.cli.output import (
    EXIT_OK,
    joined,
    output_table,
    print_json,
    say,
    say_hint,
    section,
)
from understander.cli.state import current_graph
from understander.core import (
    check_term,
    documents_view,
    filters_of,
    load_config,
    printable,
    search_hits,
)
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    """list, tags and search."""
    listing = subparsers.add_parser(
        "list",
        help=_("list the documents"),
        description=_("List the documents with ID, document type, title and owner, sorted by ID."),
    )
    add_filters(listing, "type", "namespace", "owner", "tag")
    listing.add_argument(
        "--group-by",
        choices=reports.GROUP_BY,
        help=_("split the list by document type, namespace, owner or tag"),
    )
    listing.add_argument("--json", action="store_true", help=_("print the result as JSON"))
    listing.set_defaults(handler=run_list)
    tags = subparsers.add_parser(
        "tags",
        help=_("list the tags with the number of their documents"),
        description=_(
            "List each tag of a document with the number of its documents, sorted by tag, and "
            "the number of documents without tag."
        ),
    )
    tags.add_argument("--json", action="store_true", help=_("print the result as JSON"))
    tags.set_defaults(handler=run_tags)
    search = subparsers.add_parser(
        "search",
        help=_("find the documents that contain a word"),
        description=_(
            "Find the documents with the word in their ID, title or text after the front "
            "matter, as a whole word and regardless of upper and lower case. Each line with the "
            "word follows with its number."
        ),
    )
    search.add_argument(
        "term",
        metavar=_("WORD"),
        help=_(
            "the word to find as a whole word, with * at the end also words that begin like this"
        ),
    )
    add_filters(search, "type", "namespace", "tag")
    search.add_argument("--json", action="store_true", help=_("print the result as JSON"))
    search.set_defaults(handler=run_search)


# list, tags, search and stats


def run_list(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, _index = current_graph(project, config)
    view = documents_view(store, config, filters_of(vars(args)))
    if args.json:
        print_json(reports.list_json(view.model, view.entries, args.group_by))
    else:
        say("\n".join(list_lines(view, args.group_by)))
    return EXIT_OK


def list_lines(view: reports.Selection, by: str | None) -> list[str]:
    """A table of the documents, or with by a heading and table for each group.

    Without an owner in any document shown, the column owner is left out, and with by the
    column the list is split by. All tables have the same columns. Each document
    stands with its name, sorted by name.
    """
    if not view.entries:
        return [_("No results.")]
    columns: list[str] = ["id", "type", "title", "owner"]
    if not any(e.info.owner for e in view.entries):
        columns.remove("owner")
    if by is not None and by in columns:
        columns.remove(by)
    names = {"id": _("id"), "type": _("type"), "title": _("title"), "owner": _("owner")}
    header = [names[c] for c in columns]

    def rows(entries: list[reports.Entry]) -> list[list[str]]:
        out = []
        for e in sorted(entries, key=lambda e: view.model.name(e.node)):
            values = {
                "id": view.model.name(e.node),
                "type": view.model.config.label(e.info.type) if e.info.type else "",
                "title": e.info.title,
                "owner": e.info.owner or "",
            }
            out.append([printable(values[c]) for c in columns])
        return out

    if by is None:
        return output_table(header, rows(view.entries))
    blocks = []
    for group in reports.grouped(view.model, view.entries, by):
        if group.value is None:
            value = _("(none)")
        else:
            value = view.model.config.label(group.value) if by == "type" else group.value
        title = f"{printable(value)} ({len(group.entries)})"
        blocks.append(section(title, output_table(header, rows(group.entries))))
    return joined(blocks)


def run_tags(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, _index = current_graph(project, config)
    entries = reports.documents(views.Model(store, config))
    if args.json:
        print_json(reports.tags_json(entries))
    else:
        counts, untagged = reports.tag_counts(entries)
        rows = [[printable(c.tag), str(c.documents)] for c in counts]
        rows.append([_("(none)"), str(untagged)])
        say("\n".join(output_table([_("tag"), _("documents")], rows)))
    return EXIT_OK


def run_search(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    check_term(args.term)
    store, index = current_graph(project, config)
    model = views.Model(store, config)
    hits = search_hits(project, index, model, args.term, filters_of(vars(args)))
    if args.json:
        print_json(reports.search_json(hits))
    else:
        say("\n".join(search_lines(model, hits)))
    if not hits:
        say_hint(reports.search_hint(args.term))
    return EXIT_OK


def search_lines(model: views.Model, hits: list[reports.Hit]) -> list[str]:
    """For each document its name and title, sorted by name, below each line with the word."""
    if not hits:
        return [_("No results.")]
    lines = []
    for hit in sorted(hits, key=lambda h: model.name(h.entry.node)):
        title = hit.entry.info.title
        name = model.name(hit.entry.node)
        lines.append(name if title == name else f'{name} "{title}"')
        lines.extend(f"  {m.line}: {m.text}" for m in hit.matches)
    return lines
