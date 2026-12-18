"""The tools of understander-mcp that answer from the graph of the last read.

Each tool returns what the command prints with --json, after the warnings and notes of the
command. The module needs neither the package mcp nor anyio, so that a query process can import
it.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from understander import agents, cache, core, reports, status, views, visualize
from understander.i18n import _

if TYPE_CHECKING:
    from pathlib import Path

    import pyoxigraph as ox

    from understander.config import Config

# The tools of this module, by the name of the tool
GRAPH_TOOLS = (
    "check",
    "about",
    "list",
    "tags",
    "search",
    "stats",
    "why",
    "what-if",
    "status",
    "path",
    "visualize",
)
# The note of path without a path: the arguments of the tool about that show the other end,
# English like the descriptions, because it names arguments of a tool
PATH_HINT = (
    'about with id "{start}" and depth {n} shows {reached}, because about also follows the '
    "relationships of sections and blocks."
)
# The note of path when no tree of about reaches the other end
ALL_HINT = 'about with id "{start}" shows all relationships.'


def current(project: Path, config: Config) -> tuple[ox.Store, cache.Index, list[str]]:
    """Graph and index of the last read and the warning if documents changed since then."""
    try:
        index = cache.load_index(project)
        changed = cache.changed_files(project, config, index)
        store, _data = cache.read_graph(project, index)
    except cache.StaleError as e:
        raise core.CommandError(str(e)) from None
    return store, index, [core.printable(core.changed_warning(changed))] if changed else []


def run(
    project: Path,
    name: str,
    values: dict[str, Any],
    graph: tuple[ox.Store, Config, cache.Index, list[str]],
    max_bytes: int,
) -> list[str]:
    """Warnings, notes and the output of the tool name with --json, on graph: the store, the
    configuration, the index and the warnings of the last read."""
    store, config, index, warnings = graph
    warnings = list(warnings)
    if name == "check":
        findings = core.check_findings(store, config, index)
        data: object = core.check_json(findings, agents.warnings(project, config))
    elif name == "about":
        follow = core.about_follow(config, values["depth"], values["relation"], values["tag"])
        model, view = core.about_view(store, config, values["id"], follow)
        if isinstance(view, list):
            data = [views.about_json(model, v) for v in view]
        else:
            data = views.about_json(model, view)
    elif name in {"list", "tags", "search", "stats"}:
        data = _documents(project, name, values, (store, config, index))
        # The hint of search without results, as a text before the result
        hint = reports.search_hint(values["term"]) if name == "search" and not data else None
        warnings += [hint] if hint else []
    elif name in {"why", "what-if"}:
        data = _tree(name, values, store, config, warnings)
    elif name == "status":
        model, report, topics = core.status_view(
            store, config, values["show"] or (), values["tag"] or ()
        )
        data = status.status_json(model, report, topics)
    elif name == "path":
        data = _path(values, store, config, warnings)
    else:
        model = views.Model(store, config)
        details = visualize.Details(store, model)
        view = core.View(
            values["id"],
            values["why"],
            values["what_if"],
            core.split_values(values["namespace"] or ()),
            core.split_values(values["type"] or ()),
            core.split_values(values["tag"] or ()),
            bool(values["with_bindings"]),
            values["depth"],
            core.split_values(values["relation"] or ()),
        )
        picture, note = core.make_picture(store, config, model, details, view)
        warnings += [note] if note else []
        data = visualize.picture_json(model, picture)
    return [*warnings, output(data, name, max_bytes)]


def _path(values: dict[str, Any], store: ox.Store, config: Config, warnings: list[str]) -> object:
    """path; the note on the limit and the note on about go to the warnings."""
    model, found, more, hint = core.path_view(
        store,
        config,
        (values["from"], values["to"]),
        depth=values["depth"],
        tags=values["tag"] or (),
    )
    warnings += [core.too_many_paths_message()] if more else []
    if hint is not None:
        start = model.name(hint.start)
        warnings.append(
            ALL_HINT.format(start=start)
            if hint.reached is None
            else PATH_HINT.format(start=start, n=hint.depth, reached=model.name(hint.reached))
        )
    return [views.path_json(model, p) for p in found]


def _tree(
    name: str, values: dict[str, Any], store: ox.Store, config: Config, warnings: list[str]
) -> object:
    """why and what-if; the note and the sentences of the text output, without the call of
    about, go to the warnings."""
    follow = core.follow_of(depth=values["depth"], tags=values["tag"] or ())
    model, tree, note = core.tree_view(
        store, config, values["id"], follow, to_source=name == "what-if"
    )
    warnings += [note] if note else []
    # Without a step at all, and for a document without a step of its own
    if not follow.tags and not tree.steps:
        warnings.append(core.no_step_sentence(model, tree))
    if tree.to_source and views.has_levels(tree):
        warnings.append(_(core.AFFECTED_LEVELS))
    return views.tree_json(model, tree)


def _documents(
    project: Path, name: str, values: dict[str, Any], graph: tuple[ox.Store, Config, cache.Index]
) -> object:
    """list, tags, search and stats with the filters of the arguments."""
    store, config, index = graph
    model = views.Model(store, config)
    if name == "tags":
        return reports.tags_json(reports.documents(model))
    if name == "stats":
        tags = core.split_values(values["tag"] or ())
        return asdict(reports.stats(model, tags, index.read_at))
    filters = core.filters_of(values)
    if name == "search":
        core.check_term(values["term"])
        return reports.search_json(core.search_hits(project, index, model, values["term"], filters))
    by = values["group_by"]
    if by is not None and by not in reports.GROUP_BY:
        message = _("The argument {name} of {tool} must be one of: {values}.")
        raise core.CommandError(
            message.format(name="group_by", tool=name, values=", ".join(reports.GROUP_BY))
        )
    entries = core.documents_view(store, config, filters, model).entries
    return reports.list_json(model, entries, by)


def output(data: object, name: str, max_bytes: int) -> str:
    """Output of the command with --json, within the limit for the size of a result. The writing
    of the JSON stops at the limit, because escaping only makes the text longer."""
    try:
        text = core.printable(core.escaped(core.json_text(data, max_bytes))) + "\n"
    except core.TooLargeError:
        text = None
    if text is None or len(text.encode("utf-8")) > max_bytes:
        message = _(
            "The result is larger than {n} bytes, the limit of understander-mcp. "
            "`understander {command}` prints it in the project folder with the same arguments "
            "and --json."
        )
        raise core.CommandError(message.format(n=max_bytes, command=name))
    return text
