"""list, tags, search and stats: questions of the base about the documents.

Nodes are IRIs, as in views.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander import views
from understander.config import RDF_TYPE, u
from understander.extract import iri_escape
from understander.i18n import _

if TYPE_CHECKING:
    from collections.abc import Mapping

    from understander.config import Config
    from understander.extract import Line


class UnknownTypeError(Exception):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


@dataclass(frozen=True)
class Filters:
    """Values of --type, --namespace, --owner and --tag: one of the values of each option."""

    types: tuple[str, ...] = ()
    namespaces: tuple[str, ...] = ()
    owners: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    """A document with its metadata and namespace, None for a document without id."""

    node: str
    id: str
    info: views.Info
    namespace: str | None


def documents(model: views.Model) -> list[Entry]:
    """All documents of the graph, sorted by short form."""
    entries = []
    for node in model.document:
        if not model.is_document(node):
            continue
        info = views.info(model, node)
        short = model.short(node)
        # A document without id has doc/ with its path as identifier. The namespace
        # is the part of the id before the last /.
        without_id = node == model.config.base + iri_escape("doc/" + info.file.removesuffix(".md"))
        namespace = None if without_id else short.rpartition("/")[0] or None
        entries.append(Entry(node, short, info, namespace))
    return sorted(entries, key=lambda e: e.id)


def check_types(config: Config, filters: Filters) -> None:
    """Raises UnknownTypeError for a value of --type that is no document type."""
    for key in filters.types:
        if key not in config.document_types:
            raise UnknownTypeError(key)


@dataclass(frozen=True)
class Selection:
    model: views.Model
    entries: list[Entry]


def selected(model: views.Model, filters: Filters) -> list[Entry]:
    """The documents that the filters choose, sorted by short form."""
    check_types(model.config, filters)
    return [e for e in documents(model) if chosen(e, filters)]


def chosen(entry: Entry, filters: Filters) -> bool:
    """Each option with values holds one of them; --namespace compares the short form."""
    return (
        (not filters.types or entry.info.type in filters.types)
        and (
            not filters.namespaces or any(entry.id.startswith(n + "/") for n in filters.namespaces)
        )
        and (not filters.owners or entry.info.owner in filters.owners)
        and (not filters.tags or any(t in filters.tags for t in entry.info.tags))
    )


def entry_json(model: views.Model, entry: Entry) -> dict:
    info = entry.info
    return {
        "id": entry.id,
        "title": info.title,
        "type": info.type,
        "type_label": model.config.label(info.type) if info.type else None,
        "owner": info.owner,
        "tags": info.tags,
        "file": info.file,
    }


# list answers B-01

GROUP_BY = ("type", "namespace", "owner", "tag")


@dataclass(frozen=True)
class Group:
    """Documents with the same value of --group-by; value None for the group (none)."""

    value: str | None
    entries: list[Entry]


def grouped(model: views.Model, entries: list[Entry], by: str) -> list[Group]:
    """Groups sorted by value, a type by its label; the group without the value last.

    A document with several tags stands in the group of each of its tags.
    """
    values: dict[str | None, list[Entry]] = {}
    for entry in entries:
        for value in group_values(entry, by):
            values.setdefault(value, []).append(entry)

    def order(value: str | None) -> tuple[bool, str, str]:
        if value is None:
            return (True, "", "")
        return (False, model.config.label(value) if by == "type" else value, value)

    return [Group(value, values[value]) for value in sorted(values, key=order)]


def group_values(entry: Entry, by: str) -> list[str | None]:
    if by == "type":
        return [entry.info.type]
    if by == "namespace":
        return [entry.namespace]
    if by == "owner":
        return [entry.info.owner]
    return list(entry.info.tags) or [None]


def list_json(model: views.Model, entries: list[Entry], by: str | None) -> list[dict]:
    if by is None:
        return [entry_json(model, e) for e in entries]
    return [
        {"group": g.value, "documents": [entry_json(model, e) for e in g.entries]}
        for g in grouped(model, entries, by)
    ]


# tags answers B-02


@dataclass(frozen=True)
class TagCount:
    tag: str
    documents: int


def tag_counts(entries: list[Entry]) -> tuple[list[TagCount], int]:
    """Each tag in use with the number of its documents, sorted by tag, and the documents
    without tag."""
    counts = Counter(t for e in entries for t in e.info.tags)
    untagged = sum(1 for e in entries if not e.info.tags)
    return [TagCount(t, counts[t]) for t in sorted(counts)], untagged


def tags_json(entries: list[Entry]) -> dict:
    counts, untagged = tag_counts(entries)
    return {
        "tags": [{"tag": c.tag, "documents": c.documents} for c in counts],
        "untagged": untagged,
    }


# search answers B-03


@dataclass(frozen=True)
class Match:
    line: int
    text: str


@dataclass(frozen=True)
class Hit:
    entry: Entry
    matches: list[Match]


def word_pattern(term: str) -> re.Pattern[str]:
    """The term as a whole word, compared after casefold, like word_regex of specsgraph.

    A boundary stands only at an end of the term that is a letter, digit or _, and a hyphen
    counts as a boundary: ATS finds ATS-Modul and recruiting-ats, not Mandatsannahme. A term
    like NS/ brings its own delimiter at the end. A * at the end drops the boundary there, so
    entkalk* finds entkalken and entkalkt.
    """
    prefix = term.endswith("*")
    folded = term.removesuffix("*").casefold()

    def boundary(char: str) -> str:
        return r"\b" if char.isalnum() or char == "_" else ""

    end = "" if prefix else boundary(folded[-1:])
    return re.compile(boundary(folded[:1]) + re.escape(folded) + end)


def search_hint(term: str) -> str | None:
    """The hint of search without results, if a boundary stands at the end of the term."""
    if not (term[-1:].isalnum() or term.endswith("_")):
        return None
    message = _(
        '`search` finds whole words. `understander search "{word}*"` finds words that begin '
        "like this."
    )
    return message.format(word=term)


def search(
    model: views.Model, term: str, filters: Filters, lines: Mapping[str, list[Line]]
) -> list[Hit]:
    """Documents with the term in short form, title or text after the front matter.

    lines holds the lines after the front matter by file, from the index of the last read.
    The index may preselect them; the word rule decides.
    """
    pattern = word_pattern(term)
    entries = selected(model, filters)
    hits = []
    for entry in entries:
        matches = [
            Match(number, line.strip())
            for number, line in lines.get(entry.info.file, [])
            if pattern.search(line.casefold())
        ]
        named = any(pattern.search(text.casefold()) for text in (entry.id, entry.info.title))
        if matches or named:
            hits.append(Hit(entry, matches))
    return hits


def search_json(hits: list[Hit]) -> list[dict]:
    return [
        {
            "id": h.entry.id,
            "title": h.entry.info.title,
            "type": h.entry.info.type,
            "file": h.entry.info.file,
            "matches": [{"line": m.line, "text": m.text} for m in h.matches],
        }
        for h in hits
    ]


# stats answers B-12


@dataclass(frozen=True)
class Stats:
    documents: int
    # Each block with an ID, as read counts them
    blocks: int
    relationships: int
    by_type: dict[str, int]
    by_namespace: dict[str, int]
    by_owner: dict[str, int]
    by_tag: dict[str, int]
    untagged: int
    by_block_type: dict[str, int]
    by_relation: dict[str, int]
    read_at: str


def stats(model: views.Model, tags: tuple[str, ...], read_at: str) -> Stats:
    """Counts of the graph or, with tags, of the documents with one of them, their parts and the
    relationships whose two ends belong to these documents."""
    config = model.config
    entries = selected(model, Filters(tags=tags))
    chosen_nodes = {e.node for e in entries}

    def inside(node: str) -> bool:
        return model.document_of(node) in chosen_nodes

    relationships = [x for x in model.relationships if inside(x.source) and inside(x.target)]
    block_types = {config.type_iri(key).value: key for key in config.block_types}
    blocks = Counter(
        block_types[q.object.value]
        for q in model.store.quads_for_pattern(None, RDF_TYPE, None)
        if isinstance(q.subject, ox.NamedNode)
        and isinstance(q.object, ox.NamedNode)
        and q.object.value in block_types
        and inside(q.subject.value)
    )

    def sorted_counts(counter: Counter[str], *, label: bool = False) -> dict[str, int]:
        """By value, a type or block type by its label."""
        keys = sorted(counter, key=lambda k: (config.label(k), k) if label else (k, ""))
        return {k: counter[k] for k in keys}

    every_block = sum(
        1
        for q in model.store.quads_for_pattern(None, RDF_TYPE, u("Block"))
        if isinstance(q.subject, ox.NamedNode) and inside(q.subject.value)
    )
    return Stats(
        documents=len(entries),
        blocks=every_block,
        relationships=len(relationships),
        by_type=sorted_counts(Counter(e.info.type for e in entries if e.info.type), label=True),
        by_namespace=sorted_counts(Counter(e.namespace for e in entries if e.namespace)),
        by_owner=sorted_counts(Counter(e.info.owner for e in entries if e.info.owner)),
        by_tag=sorted_counts(Counter(t for e in entries for t in e.info.tags)),
        untagged=sum(1 for e in entries if not e.info.tags),
        by_block_type=sorted_counts(blocks, label=True),
        by_relation=sorted_counts(Counter(x.relation.key for x in relationships)),
        read_at=read_at,
    )
