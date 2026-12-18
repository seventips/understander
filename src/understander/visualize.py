"""visualize: the graph or a section of it as Mermaid, Mermaid in Markdown or DOT.

The views follow about, why and what-if. Nodes are IRIs.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander.config import RDF_TYPE, U
from understander.extract import iri_escape
from understander.i18n import _
from understander.views import About, Follow, Model, Step, Tree, cut_off_note, why

if TYPE_CHECKING:
    from collections.abc import Iterable

    from understander.config import Relation

PART_COLOR = "#ffffff"
# Colour of an edge with more than one relation in Mermaid, which draws one colour per edge
MIXED_COLOR = "#555555"
# Characters that stand in a label of Mermaid as they are; each other one as entity code
MERMAID_SAFE = frozenset(" -_./,:^+*!?=@~'")


@dataclass
class Picture:
    documents: set[str]
    parts: set[str]
    # Relations of each pair of source and target, sorted by key: one edge with all field names
    edges: dict[tuple[str, str], list[Relation]]
    # Documents at which a tree is cut off with a step to a document outside the picture, and
    # the depth limit of the trees
    cut_off: set[str] = field(default_factory=set)
    depth: int | None = None


class Details:
    """Type, title, tags and label of each document and heading of each section."""

    def __init__(self, store: ox.Store, model: Model) -> None:
        config = model.config
        by_iri = {config.type_iri(key).value: key for key in config.document_types}
        self.type = {
            node: by_iri[value] for node, value in _values(store, RDF_TYPE.value) if value in by_iri
        }
        self.title = dict(_values(store, U + "title"))
        self.heading = dict(_values(store, U + "heading"))
        self.tags: dict[str, set[str]] = defaultdict(set)
        for node, tag in _values(store, U + "tag"):
            self.tags[node].add(tag)
        # A document without id has the path as identifier
        self.without_id = {
            node
            for node, file in _values(store, U + "file")
            if node == config.base + iri_escape("doc/" + file.removesuffix(".md"))
        }


def _values(store: ox.Store, predicate: str) -> list[tuple[str, str]]:
    """Subject IRI and value of the object of each quad of the predicate."""
    pairs = []
    for quad in store.quads_for_pattern(None, ox.NamedNode(predicate), None):
        subject, obj = quad.subject, quad.object
        if isinstance(subject, ox.NamedNode) and isinstance(obj, ox.NamedNode | ox.Literal):
            pairs.append((subject.value, obj.value))
    return pairs


# Views


def picture_all(
    model: Model,
    details: Details,
    *,
    namespaces: Iterable[str] = (),
    types: Iterable[str] = (),
    tags: Iterable[str] = (),
) -> Picture:
    """All documents with their relationships, restricted.

    A document has one of the values of each filter that has values.
    """
    prefixes = tuple(f"{n}/" for n in namespaces)
    wanted = set(types)
    tagged = frozenset(tags)
    documents = {
        node
        for node in model.document
        if model.is_document(node)
        and (not prefixes or model.short(node).startswith(prefixes))
        and (not wanted or details.type.get(node) in wanted)
        and (not tagged or not tagged.isdisjoint(details.tags[node]))
    }
    return Picture(documents, *_written_edges(model, documents))


def picture_about(model: Model, view: About) -> Picture:
    """The two trees of about, with the parts involved as nodes within their document and each
    relationship in its writing direction."""
    found = [
        (*s.written(), s.relation)
        for steps in (view.outgoing, view.incoming)
        for s in _all_steps(steps)
    ]
    nodes = {n for source, target, _relation in found for n in (source, target)}
    documents = {view.document} | {model.document_of(n) for n in nodes}
    parts = {n for n in nodes if not model.is_document(n)}
    trees = [
        Tree(view.node, view.outgoing, to_source=False),
        Tree(view.node, view.incoming, to_source=True),
    ]
    return Picture(
        documents,
        parts,
        _merged((source, relation, target) for source, target, relation in found),
        _cut_off(model, trees, documents),
        view.depth,
    )


def _all_steps(steps: list[Step]) -> list[Step]:
    """The steps and all steps below them."""
    found = []
    stack = list(steps)
    while stack:
        step = stack.pop()
        found.append(step)
        stack.extend(step.steps)
    return found


def picture_tree(model: Model, tree: Tree) -> Picture:
    """Documents of a tree of why or what-if and of the trees of the parts of a document,
    with all relationships between them."""
    documents = _tree_documents(model, tree)
    return Picture(
        documents,
        *_written_edges(model, documents),
        _cut_off(model, tree.all(), documents),
        tree.depth,
    )


def picture_with_bindings(model: Model, tree: Tree, follow: Follow) -> Picture:
    """Documents of a tree of what-if and of the tree of why of each of them, both
    with the same options."""
    affected = _tree_documents(model, tree)
    documents = set(affected)
    trees = tree.all()
    for document in affected:
        found = why(model, document, follow)
        trees += found.all()
        documents |= _tree_documents(model, found)
    return Picture(
        documents,
        *_written_edges(model, documents),
        _cut_off(model, trees, documents),
        tree.depth,
    )


def _tree_documents(model: Model, tree: Tree) -> set[str]:
    """The document of the root and of each step of the tree and of the trees of its parts."""
    documents = {model.document_of(tree.root)}
    for step in _all_steps([s for t in tree.all() for s in t.steps]):
        documents |= {model.document_of(step.source), model.document_of(step.target)}
    return documents


def _cut_off(model: Model, trees: list[Tree], documents: set[str]) -> set[str]:
    """Documents of the nodes at the depth limit whose further steps lead to a document outside
    the picture. A step to a document in the picture is already an edge in it."""
    found = set()
    for tree in trees:
        stack = list(tree.steps)
        while stack:
            step = stack.pop()
            stack.extend(step.steps)
            node = step.source if tree.to_source else step.target
            if any(model.document_of(n) not in documents for n in step.beyond):
                found.add(model.document_of(node))
    return found


def _written_edges(
    model: Model, documents: set[str]
) -> tuple[set[str], dict[tuple[str, str], list[Relation]]]:
    """The relationships between the shown documents and their parts, each at the document,
    section or block where it starts and ends, as why and what-if follow it, and
    the parts at them."""
    found = [
        (x.source, x.relation, x.target)
        for x in model.relationships
        if {model.document_of(x.source), model.document_of(x.target)} <= documents
    ]
    parts = {n for source, _relation, target in found for n in (source, target)}
    return {n for n in parts if not model.is_document(n)}, _merged(found)


def _merged(
    found: Iterable[tuple[str, Relation, str]],
) -> dict[tuple[str, str], list[Relation]]:
    """Each relation once per pair of nodes, sorted by key."""
    pairs: dict[tuple[str, str], dict[str, Relation]] = defaultdict(dict)
    for source, relation, target in found:
        pairs[(source, target)][relation.key] = relation
    return {pair: [r[k] for k in sorted(r)] for pair, r in pairs.items()}


# Output


def picture_json(model: Model, picture: Picture) -> dict:
    return {
        "documents": sorted(model.short(n) for n in picture.documents),
        "parts": sorted(model.short(n) for n in picture.parts),
        "edges": [
            {
                "source": model.short(source),
                "target": model.short(target),
                "relations": [r.key for r in relations],
            }
            for (source, target), relations in _sorted_edges(model, picture)
        ],
        "cut_off": sorted(model.short(n) for n in picture.cut_off),
    }


def _sorted_edges(model: Model, picture: Picture) -> list[tuple[tuple[str, str], list[Relation]]]:
    return sorted(picture.edges.items(), key=lambda e: (model.short(e[0][0]), model.short(e[0][1])))


@dataclass(frozen=True)
class Layout:
    """Node names, labels and frames of a picture, the same for Mermaid and DOT."""

    names: dict[str, str]
    # Label and fill colour of each node; the label of a document may have two lines and the
    # note that a tree is cut off there
    labels: dict[str, tuple[list[str], str]]
    # Parts of each document shown in a frame; the document has a node in it if it has an edge
    frames: dict[str, list[str]]
    in_edges: set[str]
    documents: list[str]
    edges: list[tuple[tuple[str, str], list[Relation]]]


def layout(model: Model, details: Details, picture: Picture) -> Layout:
    order = sorted(picture.documents | picture.parts, key=model.short)
    names = {node: f"n{i}" for i, node in enumerate(order)}
    labels: dict[str, tuple[list[str], str]] = {}
    for document in picture.documents:
        short = model.short(document)
        title = details.title.get(document, short)
        # A document with id shows it above the title, once if the title is the id
        lines = [title] if document in details.without_id or title == short else [short, title]
        if document in picture.cut_off:
            lines.append(cut_off_note(picture.depth))
        key = details.type.get(document)
        color = model.config.document_types[key].color if key else PART_COLOR
        labels[document] = (lines, color)
    for part in picture.parts:
        heading = details.heading.get(part)
        labels[part] = (
            ["#" + heading if heading is not None else "^" + model.fragment(part)],
            PART_COLOR,
        )
    frames: dict[str, list[str]] = defaultdict(list)
    for part in sorted(picture.parts, key=model.short):
        frames[model.document_of(part)].append(part)
    in_edges = {node for pair in picture.edges for node in pair}
    documents = sorted(picture.documents, key=model.short)
    return Layout(names, labels, dict(frames), in_edges, documents, _sorted_edges(model, picture))


def to_mermaid(model: Model, details: Details, picture: Picture, *, edge_labels: bool) -> str:
    """flowchart from bottom to top: the target of a relationship stands above its source."""
    plan = layout(model, details, picture)
    lines = ["flowchart BT"]

    def node(n: str, indent: str, label: list[str], color: str) -> None:
        lines.append(f'{indent}{plan.names[n]}["{_mermaid_text(label)}"]')
        lines.append(f"{indent}style {plan.names[n]} fill:{color}")

    for document in plan.documents:
        label, color = plan.labels[document]
        parts = plan.frames.get(document)
        if not parts:
            node(document, "  ", label, color)
            continue
        frame = plan.names[document] + "_frame"
        lines.append(f'  subgraph {frame}["{_mermaid_text(label)}"]')
        if document in plan.in_edges:
            node(document, "    ", [_("document")], color)
        for part in parts:
            node(part, "    ", *plan.labels[part])
        lines.append("  end")
        lines.append(f"  style {frame} fill:{color}")
    for i, ((source, target), relations) in enumerate(plan.edges):
        arrow = "-->"
        if edge_labels:
            arrow += f'|"{_mermaid_text([", ".join(r.field for r in relations)])}"|'
        lines.append(f"  {plan.names[source]} {arrow} {plan.names[target]}")
        color = relations[0].color if len(relations) == 1 else MIXED_COLOR
        lines.append(f"  linkStyle {i} stroke:{color}")
    return "\n".join(lines) + "\n"


def _mermaid_text(lines: list[str]) -> str:
    """Lines of a label: letters, digits and safe characters as they are, others as #code;."""

    def code(c: str) -> str:
        return c if c.isalnum() or c in MERMAID_SAFE else f"#{ord(c)};"

    return "<br/>".join("".join(map(code, line)) for line in lines)


def to_markdown(model: Model, details: Details, picture: Picture, *, edge_labels: bool) -> str:
    """Mermaid in a code block, which Obsidian shows as a diagram."""
    return f"```mermaid\n{to_mermaid(model, details, picture, edge_labels=edge_labels)}```\n"


def to_dot(model: Model, details: Details, picture: Picture, *, edge_labels: bool) -> str:
    """Graph for Graphviz from bottom to top. An edge has the colours of all its relations."""
    plan = layout(model, details, picture)
    lines = [
        "digraph understander {",
        "  rankdir=BT; fontname=Helvetica;",
        "  node [shape=box, style=filled, fontname=Helvetica, fontsize=10];",
        "  edge [fontname=Helvetica, fontsize=8];",
    ]

    def node(n: str, indent: str, label: list[str], color: str, shape: str = "") -> None:
        extra = f", shape={shape}" if shape else ""
        lines.append(
            f'{indent}{plan.names[n]} [label="{_dot_text(label)}", '
            f'fillcolor="{_dot_color(color)}"{extra}];'
        )

    for document in plan.documents:
        label, color = plan.labels[document]
        parts = plan.frames.get(document)
        if not parts:
            node(document, "  ", label, color)
            continue
        lines.append(
            f'  subgraph cluster_{plan.names[document]} {{ label="{_dot_text(label)}"; '
            f'style=filled; fillcolor="{_dot_color(color)}"; fontsize=10;'
        )
        if document in plan.in_edges:
            node(document, "    ", [_("document")], color)
        for part in parts:
            node(part, "    ", *plan.labels[part], shape="note")
        lines.append("  }")
    for (source, target), relations in plan.edges:
        colors = ":".join(_dot_color(r.color) for r in relations)
        attributes = f'color="{colors}"'
        if edge_labels:
            font = relations[0].color if len(relations) == 1 else MIXED_COLOR
            text = _dot_text([", ".join(r.field for r in relations)])
            attributes += f', label="{text}", fontcolor="{_dot_color(font)}"'
        lines.append(f"  {plan.names[source]} -> {plan.names[target]} [{attributes}];")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _dot_color(color: str) -> str:
    """#rgb as #rrggbb: Graphviz reads one hex digit per component only from version 9.0.0."""
    short = len("#rgb")
    return "#" + "".join(c * 2 for c in color[1:]) if len(color) == short else color


def _dot_text(lines: list[str]) -> str:
    r"""Lines of a quoted string of DOT: backslash and quote escaped, lines joined by \n."""
    escaped = (line.replace("\\", "\\\\").replace('"', '\\"') for line in lines)
    return "\\n".join(" ".join(e.split("\n")) for e in escaped)
