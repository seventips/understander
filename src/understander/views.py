"""about, why, what-if and path: neighbourhood, origin, impact and paths of a document or part."""

from __future__ import annotations

import heapq
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander.config import RDF_TYPE, RESERVED, U
from understander.graph import names, short
from understander.i18n import N_, _

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from understander.config import Config, Relation

    # Steps of a walk: node, relation and next node in the direction of the search
    Walk = tuple[tuple[str, Relation, str], ...]
    # The steps from a node, each with the node it leads to, given the step that led to the node
    Candidates = Callable[[str, "Step | None"], list[tuple["Step", str]]]
    # The sort key of a step among the steps below a node
    Order = Callable[["Step"], tuple[str, ...]]

DOCUMENT = ox.NamedNode(U + "document")
TITLE = ox.NamedNode(U + "title")
SECTION = ox.NamedNode(U + "Section")
LINE = ox.NamedNode(U + "line")
MENTIONS = ox.NamedNode(U + "mentions")
# The headings of the mentions that start at the argument of about and of those that point to
# it, also in the instructions for agents
MENTION_HEADINGS = (N_("mentions"), N_("mentioned in"))


# Steps below the node of why and what-if without --depth, like trace and impact in specsgraph
TREE_DEPTH = 20
# Steps of each tree of about without --depth
ABOUT_DEPTH = 1


@dataclass(frozen=True)
class Follow:
    """Options of the trees of about, why and what-if.

    depth: most steps below the root, None for no limit; CLI and MCP server set TREE_DEPTH or
    ABOUT_DEPTH without --depth. relations: keys of the relations that about follows,
    None for each relation; why and what-if follow the reserved relations of their command.
    tags: only nodes whose document has one of them, none for every node. by_name:
    the steps below a node sort by the names of a text output, otherwise by short form like
    JSON.
    """

    depth: int | None = None
    relations: frozenset[str] | None = None
    tags: frozenset[str] = frozenset()
    by_name: bool = False


@dataclass(frozen=True)
class Relationship:
    source: str
    relation: Relation
    target: str


@dataclass
class Step:
    """One line of a tree: a relationship from the node above to the node it leads to.

    source and target stand in the direction of the tree: with why and under "links to" the
    source is the node above, with what-if and under "linked from" the target. reverse: the tree
    follows the relationship against its writing direction, so the document states it
    from target to source.
    """

    source: str
    relation: Relation
    target: str
    reverse: bool = False
    see_above: bool = False
    steps: list[Step] = field(default_factory=list)
    # The nodes that the steps of a node at the depth limit lead to: the tree is cut off there
    beyond: list[str] = field(default_factory=list)

    def written(self) -> tuple[str, str]:
        """Source and target as the document states them."""
        return (self.target, self.source) if self.reverse else (self.source, self.target)


@dataclass
class Tree:
    root: str
    steps: list[Step]
    # why leads from a node to the target of a step, what-if to its source
    to_source: bool
    # The depth limit, None for none
    depth: int | None = None
    # The trees of the sections and blocks of a document that have steps, in the order of the
    # document
    parts: list[Tree] = field(default_factory=list)

    def all(self) -> list[Tree]:
        """The tree and the trees of the parts."""
        return [self, *self.parts]


class Model:
    """Documents, parts and relationships of the graph, read once per call. Nodes are IRIs."""

    def __init__(self, store: ox.Store, config: Config) -> None:
        self.store = store
        self.config = config
        self.document = dict(_pairs(store, DOCUMENT))
        self.titles = {
            q.subject.value: q.object.value
            for q in store.quads_for_pattern(None, TITLE, None)
            if isinstance(q.subject, ox.NamedNode) and isinstance(q.object, ox.Literal)
        }
        self.sections = {
            q.subject.value
            for q in store.quads_for_pattern(None, RDF_TYPE, SECTION)
            if isinstance(q.subject, ox.NamedNode)
        }
        self.tags: dict[str, set[str]] = defaultdict(set)
        for q in store.quads_for_pattern(None, u("tag"), None):
            if isinstance(q.subject, ox.NamedNode) and isinstance(q.object, ox.Literal):
                self.tags[q.subject.value].add(q.object.value)
        self.relationships = [
            Relationship(s, r, o)
            for r in config.relations.values()
            for s, o in _pairs(store, ox.NamedNode(r.iri))
        ]
        self.by_source: dict[str, list[Relationship]] = defaultdict(list)
        self.by_target: dict[str, list[Relationship]] = defaultdict(list)
        for x in self.relationships:
            self.by_source[x.source].append(x)
            self.by_target[x.target].append(x)
        # Each relationship, and one of a relation in both directions also in reverse
        self.edges = {(x.source, x.relation.key, x.target) for x in self.relationships}
        self.edges |= {
            (x.target, x.relation.key, x.source)
            for x in self.relationships
            if x.relation.both_directions
        }
        # A relationship of the relation that replaces replaces the document it points to, not a
        # part; the successor is the document of its source, also from a block
        successors: dict[str, set[str]] = defaultdict(set)
        for x in self.relationships:
            if x.relation.replaces and self.is_document(x.target):
                successors[x.target].add(self.document_of(x.source))
        # Each successor, sorted by short form
        self.successors = {old: sorted(new, key=self.short) for old, new in successors.items()}
        # Links without a field name: source and target
        self.mentions = _pairs(store, MENTIONS)

    def steps(
        self, followed: Callable[[Relation], bool]
    ) -> tuple[dict[str, list[tuple[Relation, str]]], dict[str, list[tuple[str, Relation]]]]:
        """Steps from each node and to each node over the followed relations."""
        outgoing: dict[str, list[tuple[Relation, str]]] = defaultdict(list)
        incoming: dict[str, list[tuple[str, Relation]]] = defaultdict(list)
        for s, key, o in self.edges:
            relation = self.config.relations[key]
            if followed(relation):
                outgoing[s].append((relation, o))
                incoming[o].append((s, relation))
        return outgoing, incoming

    def has_tag(self, node: str, tags: frozenset[str]) -> bool:
        """Whether the document of the node has one of the tags; without tags each node has."""
        return not tags or not tags.isdisjoint(self.tags.get(self.document_of(node), ()))

    def short(self, node: str) -> str:
        return short(ox.NamedNode(node), self.config)

    @cached_property
    def names(self) -> dict[str, str]:
        """The name of each document in text outputs."""
        return names(self.store, self.config)

    def name(self, node: str) -> str:
        """The name of a document or part in text outputs: that of its document, for a part
        with # and the ID of the part."""
        document = self.document_of(node)
        base = self.names.get(document) or self.short(document)
        return base if node == document else f"{base}#{self.fragment(node)}"

    @cached_property
    def lines(self) -> dict[str, int]:
        """The line at which each node starts."""
        return {
            q.subject.value: int(q.object.value)
            for q in self.store.quads_for_pattern(None, LINE, None)
            if isinstance(q.subject, ox.NamedNode) and isinstance(q.object, ox.Literal)
        }

    @cached_property
    def parts_of(self) -> dict[str, list[str]]:
        """The sections and blocks of each document in the order of the document."""
        found: dict[str, list[str]] = defaultdict(list)
        for node, document in self.document.items():
            if node != document:
                found[document].append(node)
        for parts in found.values():
            parts.sort(key=lambda p: (self.lines.get(p, 0), self.short(p)))
        return found

    def is_document(self, node: str) -> bool:
        return self.document.get(node) == node

    def with_parts(self, node: str) -> set[str]:
        """A document with its sections and blocks, a part alone."""
        return {node, *self.parts_of.get(node, ())} if self.is_document(node) else {node}

    def literal(self, node: str, name: str) -> str | None:
        """The value of the first literal of the node with the predicate u:name."""
        quads = self.store.quads_for_pattern(ox.NamedNode(node), u(name), None)
        return next((q.object.value for q in quads if isinstance(q.object, ox.Literal)), None)

    def document_of(self, node: str) -> str:
        return self.document.get(node, node)

    def fragment(self, part: str) -> str:
        """The fragment of a part: its short form after that of its document and the #.

        short decodes %23, so both the document and the fragment may contain a #.
        """
        return self.short(part)[len(self.short(self.document_of(part))) + 1 :]

    def title(self, node: str) -> str:
        """Title of the document of the node."""
        document = self.document_of(node)
        return self.titles.get(document, self.short(document))

    def replaced_by(self, node: str) -> list[str]:
        """Successors of the document of the node, sorted by short form; none if not replaced."""
        return self.successors.get(self.document_of(node), [])

    def followed(self, *, to_source: bool) -> list[Relation]:
        """The relations of the project that what-if follows with to_source, otherwise why, in
        the order of the reserved relations."""
        relations = (self.config.relations.get(key) for key in RESERVED)
        return [r for r in relations if r is not None and (r.what_if if to_source else r.why)]


def _pairs(store: ox.Store, predicate: ox.NamedNode) -> list[tuple[str, str]]:
    """Subject and object of each quad of the predicate between two IRIs."""
    pairs = []
    for quad in store.quads_for_pattern(None, predicate, None):
        subject, obj = quad.subject, quad.object
        if isinstance(subject, ox.NamedNode) and isinstance(obj, ox.NamedNode):
            pairs.append((subject.value, obj.value))
    return pairs


def text_order(model: Model) -> Order:
    """Steps below a node in a text output: by field name, source and target, each node by its
    name."""
    return lambda s: (s.relation.field, *(model.name(n) for n in s.written()))


def json_order(model: Model) -> Order:
    """Steps below a node in JSON: by field name, source and target, each node by its short
    form, so that the output is the same in each language."""
    return lambda s: (s.relation.field, *(model.short(n) for n in s.written()))


def about_json_order(model: Model) -> Order:
    """Steps of about in JSON: by key of the relation, source and target in short form."""
    return lambda s: (s.relation.key, *(model.short(n) for n in s.written()))


# about


@dataclass(frozen=True)
class Info:
    """Metadata of a document from the graph."""

    title: str
    type: str | None
    owner: str | None
    tags: list[str]
    file: str


@dataclass(frozen=True)
class Part:
    """The details of a single section or block: the heading of a section, the key
    of the block type and the text of a block."""

    heading: str | None = None
    block_type: str | None = None
    text: str | None = None


@dataclass
class About:
    """A document or part with the metadata of its document, the details of a part, the trees
    of its relationships and its mentions: outgoing from the source to the target, incoming from
    the target to the source; mentions that start at it and mentioned_in that point to it, each
    as source and target, None with --relation."""

    node: str
    document: str
    info: Info
    outgoing: list[Step]
    incoming: list[Step]
    depth: int | None
    part: Part = Part()
    mentions: list[tuple[str, str]] | None = None
    mentioned_in: list[tuple[str, str]] | None = None


def info(model: Model, document: str) -> Info:
    """Title, document type, owner, tags sorted and file of the document."""
    subject = ox.NamedNode(document)
    vocabulary = model.config.vocabulary
    types = [
        q.object.value.removeprefix(vocabulary)
        for q in model.store.quads_for_pattern(subject, RDF_TYPE, None)
        if isinstance(q.object, ox.NamedNode) and q.object.value.startswith(vocabulary)
    ]

    def literal(name: str) -> list[str]:
        quads = model.store.quads_for_pattern(subject, u(name), None)
        return [q.object.value for q in quads if isinstance(q.object, ox.Literal)]

    owners = literal("owner")
    files = literal("file")
    return Info(
        title=model.title(document),
        type=next((t for t in types if t in model.config.document_types), None),
        owner=owners[0] if owners else None,
        tags=sorted(model.tags.get(document, ())),
        file=files[0] if files else "",
    )


def u(name: str) -> ox.NamedNode:
    return ox.NamedNode(U + name)


def about(
    model: Model,
    node: str,
    follow: Follow = Follow(depth=ABOUT_DEPTH),
    *,
    cut_notes: bool | None = None,
) -> About:
    """All relationships of a document and its parts, or of exactly one part, as two trees, and
    the mentions of the same nodes.

    On the first level each relationship appears once, in its writing direction; one within the
    document with the outgoing ones. Each further step starts at the node at the other end, at a
    document also at its parts, and there a relation in both directions also leads against its
    writing direction. cut_notes: whether a step at the depth limit holds the nodes
    beyond it, by default from depth 2 on; the trees are the same either way.
    """
    order = text_order(model) if follow.by_name else about_json_order(model)
    document = model.document_of(node)

    def allowed(relation: Relation) -> bool:
        return follow.relations is None or relation.key in follow.relations

    trees = []
    for to_source in (False, True):
        candidates = _candidates(
            model, allowed, follow.tags, order, to_source=to_source, with_parts=True
        )
        # Below depth 1 about shows the direct relationships, and nearly each node would have
        # further ones
        notes = follow.depth != 1 if cut_notes is None else cut_notes
        grower = _Grower(candidates, follow.depth, cut_notes=notes)
        trees.append(grower.grow(node))
    # A mention has no relation
    mentions = mentioned_in = None
    if follow.relations is None:
        mentions = _mentions(model, node, follow, to_source=False)
        mentioned_in = _mentions(model, node, follow, to_source=True)
    return About(
        node,
        document,
        info(model, document),
        trees[0],
        trees[1],
        follow.depth,
        _part(model, node),
        mentions,
        mentioned_in,
    )


def first_reached(view: About, targets: set[str]) -> tuple[str | None, bool]:
    """The node among targets that the first line of the text output of about leads to, None
    without such a line, and whether a tree is cut off at the depth limit. The trees
    must hold the nodes beyond the limit, see cut_notes of about."""
    cut = False
    for steps, to_source in ((view.outgoing, False), (view.incoming, True)):
        # In reverse, so that the first step comes first from the stack, as in _step_lines
        stack = list(reversed(steps))
        while stack:
            step = stack.pop()
            reached = step.source if to_source else step.target
            if reached in targets:
                return reached, True
            cut = cut or bool(step.beyond)
            stack.extend(reversed(step.steps))
    return None, cut


def _part(model: Model, node: str) -> Part:
    """The heading of a section, the block type and text of a block; nothing for a document."""
    if model.is_document(node):
        return Part()
    if node in model.sections:
        return Part(heading=model.literal(node, "heading"))
    vocabulary = model.config.vocabulary
    types = (
        q.object.value.removeprefix(vocabulary)
        for q in model.store.quads_for_pattern(ox.NamedNode(node), RDF_TYPE, None)
        if isinstance(q.object, ox.NamedNode) and q.object.value.startswith(vocabulary)
    )
    block_type = next((t for t in types if t in model.config.block_types), None)
    return Part(block_type=block_type, text=model.literal(node, "text"))


def _mentions(model: Model, node: str, follow: Follow, *, to_source: bool) -> list[tuple[str, str]]:
    """The links without a field name that start at the node, or with to_source those that point
    to it, at a document also at or to its parts. A link within the group counts only as one
    that starts there. The node at the other end belongs to a document with one of the tags. The
    links are sorted by source and target, by name in a text output, otherwise by short form."""
    group = model.with_parts(node)
    if to_source:
        found = [
            (source, target)
            for source, target in model.mentions
            if target in group and source not in group and model.has_tag(source, follow.tags)
        ]
    else:
        found = [
            (source, target)
            for source, target in model.mentions
            if source in group and model.has_tag(target, follow.tags)
        ]
    name = model.name if follow.by_name else model.short
    return sorted(found, key=lambda m: (name(m[0]), name(m[1])))


def about_json(model: Model, view: About) -> dict:
    data = view.info
    label = model.config.document_types[data.type].label if data.type else None
    part = view.part
    mentions = mentioned_in = None
    if view.mentions is not None:
        mentions = [
            {
                "source": model.short(source),
                "target": model.short(target),
                "target_title": model.title(target),
            }
            for source, target in view.mentions
        ]
    if view.mentioned_in is not None:
        mentioned_in = [
            {
                "source": model.short(source),
                "source_title": model.title(source),
                "target": model.short(target),
            }
            for source, target in view.mentioned_in
        ]
    return {
        "id": model.short(view.node),
        "document": model.short(view.document),
        "title": data.title,
        "type": data.type,
        "type_label": label,
        "owner": data.owner,
        "tags": data.tags,
        "file": data.file,
        "replaced_by": _shorts(model, model.replaced_by(view.document)),
        "heading": part.heading,
        "block_type": part.block_type,
        "block_type_label": model.config.label(part.block_type) if part.block_type else None,
        "text": part.text,
        "outgoing": _about_steps_json(model, view.outgoing, to_source=False),
        "incoming": _about_steps_json(model, view.incoming, to_source=True),
        "mentions": mentions,
        "mentioned_in": mentioned_in,
    }


def _about_steps_json(model: Model, steps: list[Step], *, to_source: bool) -> list[dict]:
    """The steps of a tree of about with the title and successors of the node each leads to."""
    top: list[dict] = []
    # A stack instead of recursion, like _Grower
    stack: list[tuple[list[Step], list[dict]]] = [(steps, top)]
    while stack:
        below, out = stack.pop()
        for s in below:
            entry: dict = {"source": model.short(s.source)}
            if to_source:
                entry["source_title"] = model.title(s.source)
                entry["source_replaced_by"] = _shorts(model, model.replaced_by(s.source))
            entry["relation"] = s.relation.key
            entry["target"] = model.short(s.target)
            if not to_source:
                entry["target_title"] = model.title(s.target)
                entry["target_replaced_by"] = _shorts(model, model.replaced_by(s.target))
            entry["see_above"] = s.see_above
            entry["cut_off"] = bool(s.beyond)
            entry["steps"] = []
            out.append(entry)
            stack.append((s.steps, entry["steps"]))
    return top


def about_lines(model: Model, view: About) -> list[str]:
    """The metadata, the details of a part, the two trees and the mentions. Each line of a tree
    is a relationship in writing direction; a document that a line leads to has its title if it
    differs from the name, except the document of the argument."""
    lines = [model.name(view.node) + _replaced(model, view.node), *_info_lines(model, view.info)]
    lines += _part_lines(model, view.part)
    for heading, steps, to_source in (
        (_("links to:"), view.outgoing, False),
        (_("linked from:"), view.incoming, True),
    ):
        lines.append("  " + heading)
        if steps:
            tree = Tree(view.node, steps, to_source, view.depth)
            lines += _step_lines(model, tree, "    ", argument=view.document)
        else:
            lines.append("    " + _("none"))
    for heading, mentions in zip(MENTION_HEADINGS, (view.mentions, view.mentioned_in), strict=True):
        if mentions is None:
            continue
        lines.append("  " + _(heading) + ":")
        last = len(mentions) - 1
        lines += [
            "    "
            + ("└─ " if i == last else "├─ ")
            + _("{source} mentions {target}").format(
                source=model.name(source), target=model.name(target)
            )
            for i, (source, target) in enumerate(mentions)
        ]
        if not mentions:
            lines.append("    " + _("none"))
    return lines


def _part_lines(model: Model, part: Part) -> list[str]:
    """The heading of a section, or the block type and text of a block. The text stands on one
    line, because u:text has a space for each line break."""
    lines = []
    if part.heading is not None:
        lines.append("  " + _("heading:") + " " + part.heading)
    if part.block_type is not None:
        lines.append("  " + _("block type:") + " " + model.config.label(part.block_type))
    if part.text is not None:
        lines.append("  " + _("text:") + " " + part.text)
    return lines


def _info_lines(model: Model, data: Info) -> list[str]:
    """Title, type with label, owner and tags if set, and file, each on a line of its own."""
    lines = ["  " + _("title:") + " " + data.title]
    if data.type is not None:
        lines.append("  " + _("type:") + " " + model.config.document_types[data.type].label)
    if data.owner is not None:
        lines.append("  " + _("owner:") + " " + data.owner)
    if data.tags:
        lines.append("  " + _("tags:") + " " + ", ".join(data.tags))
    lines.append("  " + _("file:") + " " + data.file)
    return lines


# Trees of about, why and what-if


def _candidates(  # noqa: PLR0913 - the options of the trees of three commands
    model: Model,
    allowed: Callable[[Relation], bool],
    tags: frozenset[str],
    order: Order,
    *,
    to_source: bool,
    with_parts: bool = False,
) -> Candidates:
    """The steps from a node in one direction: from the source to the target, or with to_source
    from the target to the source; a relation in both directions also the other way.

    A step reaches only nodes whose document has one of the tags. The relationship that led to
    a node does not lead back from it.

    with_parts, for about: a document also has the steps of its sections and blocks. A
    relationship within the document leads only from the source to the target, once, and the
    reverse direction starts with the second step, because on the first level each relationship
    appears once, in its writing direction.
    """
    ahead, behind = (
        (model.by_target, model.by_source) if to_source else (model.by_source, model.by_target)
    )

    def candidates(node: str, via: Step | None) -> list[tuple[Step, str]]:
        group = model.with_parts(node) if with_parts else {node}
        reverse = not (with_parts and via is None)
        found = []
        for member in group:
            found += [
                (x, member, x.source if to_source else x.target, False)
                for x in ahead.get(member, ())
                if allowed(x.relation) and not (with_parts and to_source and x.source in group)
            ]
            if reverse:
                found += [
                    (x, member, x.target if to_source else x.source, True)
                    for x in behind.get(member, ())
                    if x.relation.both_directions
                    and (x.target if to_source else x.source) not in group
                    and allowed(x.relation)
                ]
        steps = []
        for x, member, other, backwards in found:
            if to_source:
                step = Step(other, x.relation, member, backwards)
            else:
                step = Step(member, x.relation, other, backwards)
            if model.has_tag(other, tags) and not _back(step, via):
                steps.append((step, other))
        return sorted(steps, key=lambda c: order(c[0]))

    return candidates


def _back(step: Step, via: Step | None) -> bool:
    """Whether the step is the relationship that led to its node."""
    return (
        via is not None
        and step.relation.key == via.relation.key
        and step.written() == via.written()
    )


@dataclass(eq=False)
class _Shown:
    """One showing of the steps of a node in a tree.

    level: the level of the node. steps: the steps below it. cut: whether the tree below it is
    cut off, None while open. True is set for a step directly below it at the depth limit and by
    _cut_below, False only by _cut_below. below: the showings that its steps lead to, of a node
    with steps or of a node with see_above.
    """

    level: int
    steps: list[Step]
    cut: bool | None = None
    below: list[_Shown] = field(default_factory=list)
    finished: bool = False


def _cut_below(shown: _Shown) -> bool:
    """Whether the tree below a finished showing is cut off somewhere.

    A step with see_above counts with the showing it refers to. A showing that is not finished
    belongs to an ancestor of the current place, where its node gets see_above anyway. The result
    is kept at the showing once it can no longer change.
    """
    if shown.cut is not None:
        return shown.cut
    seen = {id(shown)}
    pending = [shown]
    open_skipped = False
    while pending:
        current = pending.pop()
        if current.cut:
            # Once cut off, always cut off: the tree below a finished showing only grows
            shown.cut = True
            return True
        if current.cut is False:
            # Each showing below it is finished and not cut off
            continue
        for s in current.below:
            if not s.finished:
                open_skipped = True
            elif id(s) not in seen:
                seen.add(id(s))
                pending.append(s)
    if not open_skipped:
        # Below finished showings nothing is added, so no cut can come up there
        shown.cut = False
    return False


class _Grower:
    """Grows the trees of one output in one direction, so that see_above holds across them.

    candidates gives the steps of a node, each with the node it leads to. A step to a node that
    is shown above with its steps gets see_above and no steps. A node without steps and a node
    at the depth limit show no steps, so they do not count as shown; the step of a node at the
    limit holds the nodes that its steps would lead to in beyond, unless cut_notes is off. If the
    tree below a node is cut off and the node comes again on a smaller level, it shows its steps
    again, so that the tree holds each node at most depth steps away. A stack takes
    the place of recursion, so that the depth of a tree has no limit.
    """

    def __init__(
        self, candidates: Candidates, depth: int | None, *, cut_notes: bool = True
    ) -> None:
        self.candidates = candidates
        self.depth = depth
        self.cut_notes = cut_notes
        self.last: dict[str, _Shown] = {}
        self.cut_anywhere = False

    def grow(self, root: str, first: list[tuple[Step, str]] | None = None) -> list[Step]:
        """The steps under the root in depth-first preorder; first in place of the steps that
        candidates gives for the root."""
        top: list[Step] = []
        self.last[root] = _Shown(0, top)
        start = self.candidates(root, None) if first is None else first
        # The steps still to show, the list they go into and the showing of their node
        stack: list[tuple[Iterator[tuple[Step, str]], list[Step], _Shown]] = [
            (iter(start), top, self.last[root])
        ]
        while stack:
            pending, out, above = stack[-1]
            item = next(pending, None)
            if item is None:
                stack.pop()
                above.finished = True
                continue
            step, node = item
            out.append(step)
            level = above.level + 1
            earlier = self.last.get(node)
            if earlier is not None and self._counts(earlier, level):
                step.see_above = True
                above.below.append(earlier)
                continue
            if self.depth is None or level < self.depth:
                shown = _Shown(level, step.steps)
                self.last[node] = shown
                above.below.append(shown)
                stack.append((iter(self.candidates(node, step)), step.steps, shown))
            elif self.cut_notes:
                step.beyond = [n for _step, n in self.candidates(node, step)]
                if step.beyond:
                    above.cut = self.cut_anywhere = True
        return top

    def _counts(self, earlier: _Shown, level: int) -> bool:
        """Whether an earlier showing counts as shown above for a node on the level: it shows
        steps, and the tree below it is not cut off where the node comes nearer to the root."""
        if earlier.finished and not earlier.steps:
            return False
        return not (
            self.cut_anywhere and earlier.finished and level < earlier.level and _cut_below(earlier)
        )


def why(model: Model, root: str, follow: Follow = Follow()) -> Tree:
    """What the node goes back to: each step starts exactly at the node above.

    For a document, the trees of its sections and blocks with steps follow.
    """
    return _answer(model, root, follow, to_source=False)


def what_if(model: Model, root: str, follow: Follow = Follow()) -> Tree:
    """What is affected if the node changes: each step ends exactly at the node above."""
    return _answer(model, root, follow, to_source=True)


def _answer(model: Model, root: str, follow: Follow, *, to_source: bool) -> Tree:
    """The tree of why, or of what-if with to_source, over the reserved relations that the
    command follows, and the trees of the parts of a document."""

    def allowed(relation: Relation) -> bool:
        return relation.what_if if to_source else relation.why

    order = text_order(model) if follow.by_name else json_order(model)
    candidates = _candidates(model, allowed, follow.tags, order, to_source=to_source)
    grower = _Grower(candidates, follow.depth)
    tree = Tree(root, grower.grow(root), to_source=to_source, depth=follow.depth)
    if model.is_document(root):
        for part in model.parts_of.get(root, ()):
            steps = grower.grow(part)
            if steps:
                tree.parts.append(Tree(part, steps, to_source=to_source, depth=follow.depth))
    return tree


def has_steps(tree: Tree) -> bool:
    return any(t.steps for t in tree.all())


def has_levels(tree: Tree) -> bool:
    """Whether a tree of the output has more than one level."""
    return any(s.steps for t in tree.all() for s in t.steps)


# path

MAX_PATHS = 1000
PATH_DEPTH = 20


@dataclass(frozen=True)
class Path:
    """Relationships in writing direction: each one ends where the next one starts."""

    steps: list[Relationship]


def paths(
    model: Model, start: str, end: str, depth: int, tags: frozenset[str]
) -> tuple[list[Path], bool]:
    """Paths between two nodes over each relation, without a node twice, sorted by length and
    text with the short forms; and whether there are more than MAX_PATHS.

    First the paths that lead from start like what-if from target to source; without one, those
    that lead like why from source to target.
    """
    outgoing, incoming = model.steps(lambda _r: True)
    against: dict[str, list[tuple[Relation, str]]] = {
        node: [(relation, s) for s, relation in found] for node, found in incoming.items()
    }
    for links, reverse in ((against, True), (outgoing, False)):
        found, more = _Search(model, links, end, tags, reverse=reverse).walks(start, depth)
        if found:
            result = [_written(w, reverse=reverse) for w in found]
            result.sort(key=lambda p: (len(p.steps), path_text(model, p)))
            return result, more
    return [], False


def _written(walk: Walk, *, reverse: bool) -> Path:
    """The walk as a path in writing direction."""
    if reverse:
        return Path([Relationship(b, r, a) for a, r, b in reversed(walk)])
    return Path([Relationship(a, r, b) for a, r, b in walk])


def _edge(step: tuple[str, Relation, str]) -> tuple[str, str, str]:
    """A step as edge: two relations between the same nodes are two edges."""
    return step[0], step[1].key, step[2]


class _Search:
    """The shortest walks to end over links without a node twice, over nodes with the tags.

    Yen's algorithm for the k shortest simple paths with k = MAX_PATHS + 1: each walk after the
    first branches off a walk found before at one of its nodes, and a breadth-first search finds
    the shortest rest that avoids the nodes before the branch and the edges that walks with the
    same beginning take there. The effort grows with the number of walks, the depth and the size
    of the graph, also in a graph with many cycles.
    """

    def __init__(
        self,
        model: Model,
        links: dict[str, list[tuple[Relation, str]]],
        end: str,
        tags: frozenset[str],
        *,
        reverse: bool,
    ) -> None:
        self.model = model
        self.end = end
        self.reverse = reverse
        # The order of the search: field name and short form of the next node
        self.links = {
            node: sorted(found, key=lambda x: (x[0].field, model.short(x[1])))
            for node, found in links.items()
        }
        # Fewest steps from each node with the tags to end, a lower bound for each search
        back: dict[str, list[str]] = defaultdict(list)
        for node, found in links.items():
            for _relation, other in found:
                back[other].append(node)
        self.distance = {end: 0} if model.has_tag(end, tags) else {}
        frontier = list(self.distance)
        while frontier:
            following = []
            for node in frontier:
                for before in back[node]:
                    if before not in self.distance and model.has_tag(before, tags):
                        self.distance[before] = self.distance[node] + 1
                        following.append(before)
            frontier = following

    def walks(self, start: str, depth: int) -> tuple[list[Walk], bool]:
        """The shortest walks from start with at most depth steps, at most MAX_PATHS, and
        whether there are more.

        The walks come by length. Of the length at which the limit falls, they are the ones
        found first.
        """
        if start == self.end or self.distance.get(start, depth + 1) > depth:
            return [], False
        found: list[Walk] = []
        # The edges that found walks take after each beginning
        branches: dict[tuple[tuple[str, str, str], ...], set[tuple[str, str, str]]] = defaultdict(
            set
        )
        candidates: list[tuple[int, str, int, Walk]] = []
        seen: set[tuple[tuple[str, str, str], ...]] = set()
        # With distance[start] <= depth there is a first walk
        walk = self._shortest(start, depth, frozenset(), set())
        while walk is not None:
            found.append(walk)
            if len(found) > MAX_PATHS:
                return found[:MAX_PATHS], True
            edges = tuple(_edge(s) for s in walk)
            seen.add(edges)
            for i in range(len(walk)):
                branches[edges[:i]].add(edges[i])
            self._branch(walk, depth, branches, seen, candidates)
            walk = heapq.heappop(candidates)[3] if candidates else None
        return found, False

    def _branch(
        self,
        walk: Walk,
        depth: int,
        branches: dict[tuple[tuple[str, str, str], ...], set[tuple[str, str, str]]],
        seen: set[tuple[tuple[str, str, str], ...]],
        candidates: list[tuple[int, str, int, Walk]],
    ) -> None:
        """Adds the shortest walk that branches off walk at each of its nodes."""
        edges = tuple(_edge(s) for s in walk)
        for i, (spur, _relation, _next) in enumerate(walk):
            before = frozenset(s[0] for s in walk[:i])
            rest = self._shortest(spur, depth - i, before, branches[edges[:i]])
            if rest is None:
                continue
            candidate = walk[:i] + rest
            key = tuple(_edge(s) for s in candidate)
            if key not in seen:
                seen.add(key)
                text = path_text(self.model, _written(candidate, reverse=self.reverse))
                heapq.heappush(candidates, (len(candidate), text, len(seen), candidate))

    def _shortest(
        self,
        start: str,
        budget: int,
        avoided: frozenset[str],
        taken: set[tuple[str, str, str]],
    ) -> Walk | None:
        """The first shortest walk from start to end with at most budget steps, without the
        avoided nodes and without the taken edges from start."""
        came: dict[str, tuple[str, Relation, str]] = {}
        visited = {start} | avoided
        frontier = [start]
        steps = 0
        while frontier and steps < budget:
            steps += 1
            following = []
            for node in frontier:
                for relation, other in self.links.get(node, ()):
                    near = self.distance.get(other)
                    if other in visited or near is None or steps + near > budget:
                        continue
                    if node == start and (node, relation.key, other) in taken:
                        continue
                    visited.add(other)
                    came[other] = (node, relation, other)
                    if other == self.end:
                        return self._back(start, came)
                    following.append(other)
            frontier = following
        return None

    def _back(self, start: str, came: dict[str, tuple[str, Relation, str]]) -> Walk:
        walk = []
        node = self.end
        while node != start:
            step = came[node]
            walk.append(step)
            node = step[0]
        return tuple(reversed(walk))


def path_text(model: Model, path: Path, name: Callable[[str], str] | None = None) -> str:
    """The path in writing direction: source, field name and target of each relationship, each
    node by name, by default by short form."""
    name = name or model.short
    parts = [name(path.steps[0].source)]
    parts.extend(f"'{x.relation.field}' {name(x.target)}" for x in path.steps)
    return " ".join(parts)


def path_json(model: Model, path: Path) -> dict:
    return {
        "steps": [
            {
                "source": model.short(x.source),
                "relation": x.relation.key,
                "target": model.short(x.target),
            }
            for x in path.steps
        ]
    }


def tree_json(model: Model, tree: Tree) -> dict:
    """The tree with the trees of the parts and the relations that the command follows. Each
    step stands in the direction of the tree, so that replaced_by holds for the node it leads to."""
    data = _tree_json(model, tree)
    data["parts"] = [_tree_json(model, t) for t in tree.parts]
    data["followed"] = [
        {"relation": r.key, "field": r.field} for r in model.followed(to_source=tree.to_source)
    ]
    return data


def _tree_json(model: Model, tree: Tree) -> dict:
    root = {
        "id": model.short(tree.root),
        "replaced_by": _shorts(model, model.replaced_by(tree.root)),
        "steps": [],
    }
    # A stack instead of recursion, like _Grower
    stack: list[tuple[list[Step], list[dict]]] = [(tree.steps, root["steps"])]
    while stack:
        steps, out = stack.pop()
        for s in steps:
            reached = s.source if tree.to_source else s.target
            entry: dict = {
                "source": model.short(s.source),
                "relation": s.relation.key,
                "target": model.short(s.target),
                "replaced_by": _shorts(model, model.replaced_by(reached)),
                "see_above": s.see_above,
                "cut_off": bool(s.beyond),
                "steps": [],
            }
            out.append(entry)
            stack.append((s.steps, entry["steps"]))
    return root


def tree_lines(model: Model, tree: Tree) -> list[str]:
    """The tree and the tree of each part, separated by an empty line."""
    lines: list[str] = []
    for t in tree.all():
        if lines:
            lines.append("")
        lines.append(model.name(t.root) + _replaced(model, t.root))
        lines += _step_lines(model, t, "")
    return lines


def _step_lines(model: Model, tree: Tree, indent: str, argument: str | None = None) -> list[str]:
    """The lines of the steps of a tree below its root, each a relationship in writing direction:
    source, field name, target.

    The notes on the node a line leads to stand directly after its name: in about first the
    title of a document, unless it is the document of the argument, and none at a part, whose
    text the title would seem to be; then its successors, the note on the depth limit and see
    above.
    """
    lines = []

    def pushed(below: list[Step], at: str) -> list[tuple[Step, str, bool]]:
        # In reverse, so that the first step comes first from the stack
        last = len(below) - 1
        return [(below[i], at, i == last) for i in reversed(range(len(below)))]

    stack = pushed(tree.steps, indent)
    while stack:
        s, at, last = stack.pop()
        reached = s.source if tree.to_source else s.target

        def label(node: str, s: Step = s, reached: str = reached) -> str:
            text = model.name(node)
            if node != reached:
                return text
            if argument is not None and model.is_document(node) and node != argument:
                text += _title(model, node)
            text += _replaced(model, node)
            if s.beyond:
                text += " " + cut_off_note(tree.depth)
            if s.see_above:
                text += " " + _("(see above)")
            return text

        source, target = s.written()
        branch = "└─ " if last else "├─ "
        lines.append(f"{at}{branch}{label(source)} '{s.relation.field}' {label(target)}")
        stack += pushed(s.steps, at + ("   " if last else "│  "))
    return lines


def cut_off_note(depth: int | None) -> str:
    """Note on a node at the depth limit that has further steps."""
    return _("(cut off at depth {n})").format(n=depth)


def _title(model: Model, node: str) -> str:
    """The title of the document of the node between quotation marks, if it differs from the
    name of the document."""
    text = model.title(node)
    return "" if text == model.name(model.document_of(node)) else f' "{text}"'


def _replaced(model: Model, node: str) -> str:
    """The note on the successors of a replaced document, sorted by their names."""
    successors = sorted(model.name(n) for n in model.replaced_by(node))
    if not successors:
        return ""
    return " " + _("(replaced by {documents})").format(documents=", ".join(successors))


def _shorts(model: Model, nodes: list[str]) -> list[str]:
    return [model.short(n) for n in nodes]
