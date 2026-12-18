"""status: conflicts, replaced documents and cycles, as they follow from the meaning of the
reserved relations.

Conflicts and replaced documents hold on the level of documents: a relationship from a part goes
out from its document, one to a part points to its document. Cycles follow the nodes as they stand
at the relationships, like a path.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from understander import reports, views
from understander.config import RESERVED

if TYPE_CHECKING:
    from understander.config import Relation

TOPICS = ("conflicts", "replaced", "cycles")
# States of a conflict
OPEN = "open"
BY_SOLUTION = "resolved_by_solution"
BY_REPLACEMENT = "resolved_by_replacement"


class UnknownTopicError(Exception):
    def __init__(self, topic: str) -> None:
        super().__init__(topic)
        self.topic = topic


def role_key(role: str) -> str:
    """Key of the reserved relation with the role, an attribute of config.Reserved."""
    return next(key for key, reserved in RESERVED.items() if getattr(reserved, role))


def topics_of(values: list[str] | tuple[str, ...]) -> list[str]:
    """The topics in the order of TOPICS, each once; raises UnknownTopicError."""
    for value in values:
        if value not in TOPICS:
            raise UnknownTopicError(value)
    return [t for t in TOPICS if t in values]


@dataclass(frozen=True)
class Conflict:
    """Two documents, sorted by short form, with the state of their conflict."""

    documents: tuple[str, str]
    state: str
    resolved_by: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    replaced_by: list[str] = field(default_factory=list)
    # Successors that contradict the other document themselves
    continued_in: list[str] = field(default_factory=list)


@dataclass
class Status:
    """Conflicts, replaced documents and cycles; None for a value that depends on a reserved
    relation that the configuration does not name."""

    unused: list[str]
    conflicts: list[Conflict] | None
    by_solution: bool
    by_replacement: bool
    replaced: list[tuple[reports.Entry, list[str]]] | None
    cycles: list[views.Path] | None


def status(model: views.Model, tags: tuple[str, ...]) -> Status:
    """The evaluation of the whole graph; with tags what concerns a document with one of them."""
    return _Evaluation(model, frozenset(tags)).status()


class _Evaluation:
    def __init__(self, model: views.Model, tags: frozenset[str]) -> None:
        self.model = model
        self.tags = tags
        config = model.config
        self.keys = {
            role: role_key(role) for role in ("derives", "solves", "contradicts", "replaces")
        }
        self.relations: dict[str, Relation | None] = {
            role: config.relations.get(key) for role, key in self.keys.items()
        }
        self.entries = reports.documents(model)
        self.chosen = [e for e in self.entries if model.has_tag(e.node, tags)]
        doc = model.document_of
        # Replaced documents and their successors, sorted by short form
        self.successors = model.successors
        self.solvers: dict[str, set[str]] = defaultdict(set)
        self.pairs: set[tuple[str, str]] = set()
        for x in model.relationships:
            source, target = doc(x.source), doc(x.target)
            if self._is(x.relation, "solves"):
                self.solvers[target].add(source)
            elif self._is(x.relation, "contradicts") and source != target:
                self.pairs.add(self._pair(source, target))

    def _is(self, relation: Relation, role: str) -> bool:
        return relation.key == self.keys[role]

    def _pair(self, a: str, b: str) -> tuple[str, str]:
        first, second = sorted((a, b), key=self.model.short)
        return first, second

    def _tagged(self, *nodes: str) -> bool:
        return any(self.model.has_tag(n, self.tags) for n in nodes)

    def _short(self, nodes: set[str] | list[str]) -> list[str]:
        return sorted(nodes, key=self.model.short)

    def status(self) -> Status:
        config = self.model.config
        unused = [key for key in RESERVED if key not in config.relations]
        has = {role: relation is not None for role, relation in self.relations.items()}
        return Status(
            unused=unused,
            conflicts=self._conflicts() if has["contradicts"] else None,
            by_solution=has["solves"],
            by_replacement=has["replaces"],
            replaced=self._replaced() if has["replaces"] else None,
            cycles=self._cycles() if has["derives"] else None,
        )

    # Conflicts and replaced documents

    def _conflicts(self) -> list[Conflict]:
        out = []
        for a, b in sorted(
            self.pairs, key=lambda p: (self.model.short(p[0]), self.model.short(p[1]))
        ):
            if not self._tagged(a, b):
                continue
            solvers = self.solvers.get(a, set()) & self.solvers.get(b, set())
            replaced = [x for x in (a, b) if self.successors.get(x)]
            if solvers:
                out.append(Conflict((a, b), BY_SOLUTION, resolved_by=self._short(solvers)))
            elif replaced:
                successors: set[str] = set()
                continued: set[str] = set()
                for side in replaced:
                    other = b if side == a else a
                    successors |= set(self.successors[side])
                    continued |= {
                        s for s in self.successors[side] if self._pair(s, other) in self.pairs
                    }
                out.append(
                    Conflict(
                        (a, b),
                        BY_REPLACEMENT,
                        replaced=replaced,
                        replaced_by=self._short(successors),
                        continued_in=self._short(continued),
                    )
                )
            else:
                out.append(Conflict((a, b), OPEN))
        return out

    def _replaced(self) -> list[tuple[reports.Entry, list[str]]]:
        return [
            (e, self._short(self.successors[e.node]))
            for e in self.chosen
            if self.successors.get(e.node)
        ]

    # Cycles

    def _cycles(self) -> list[views.Path]:
        """A depth-first search over the relation that derives, in writing direction, start
        nodes and neighbours sorted by short form: each relationship back to a node on the
        current walk closes a cycle from that node."""
        short = self.model.short
        following: dict[str, list[views.Relationship]] = defaultdict(list)
        for x in self.model.relationships:
            if self._is(x.relation, "derives"):
                following[x.source].append(x)
        for found in following.values():
            found.sort(key=lambda x: short(x.target))
        done: set[str] = set()
        cycles: list[views.Path] = []
        for start in sorted(following, key=short):
            if start not in done:
                cycles += _cycles_from(start, following, done)
        chosen = [c for c in cycles if self._tagged(*(x.source for x in c.steps))]
        return sorted(chosen, key=lambda c: views.path_text(self.model, c))


def _cycles_from(
    start: str, following: dict[str, list[views.Relationship]], done: set[str]
) -> list[views.Path]:
    """The cycles that the search finds from start; adds each node it finishes to done."""
    cycles = []
    # Index of each node on the walk; walk[i] leads from the node at i to the next one
    on_walk = {start: 0}
    walk: list[views.Relationship] = []
    stack = [(start, iter(following[start]))]
    while stack:
        node, pending = stack[-1]
        x = next(pending, None)
        if x is None:
            stack.pop()
            del on_walk[node]
            done.add(node)
            if walk:
                walk.pop()
        elif x.target in on_walk:
            cycles.append(views.Path([*walk[on_walk[x.target] :], x]))
        elif x.target not in done:
            on_walk[x.target] = len(stack)
            stack.append((x.target, iter(following.get(x.target, []))))
            walk.append(x)
    return cycles


# JSON


def status_json(model: views.Model, report: Status, topics: list[str]) -> dict:
    config = model.config

    def names(nodes: list[str]) -> list[str]:
        return [model.short(n) for n in nodes]

    def document(e: reports.Entry) -> dict:
        label = config.label(e.info.type) if e.info.type else None
        return {"id": e.id, "type": e.info.type, "type_label": label, "title": e.info.title}

    def count(values: list | None) -> int | None:
        return None if values is None else len(values)

    conflicts = None
    if report.conflicts is not None:
        states = [c.state for c in report.conflicts]
        conflicts = {
            "all": len(states),
            "resolved_by_solution": states.count(BY_SOLUTION) if report.by_solution else None,
            "resolved_by_replacement": (
                states.count(BY_REPLACEMENT) if report.by_replacement else None
            ),
            "open": states.count(OPEN),
        }
    result: dict = {
        "summary": {
            "conflicts": conflicts,
            "replaced": count(report.replaced),
            "cycles": count(report.cycles),
            "unused": report.unused,
        }
    }
    topic: dict = {
        "conflicts": lambda: [
            {
                "documents": names(list(c.documents)),
                "state": c.state,
                "resolved_by": names(c.resolved_by),
                "replaced": names(c.replaced),
                "replaced_by": names(c.replaced_by),
                "continued_in": names(c.continued_in),
            }
            for c in report.conflicts or []
        ],
        "replaced": lambda: [
            document(e) | {"replaced_by": names(by)} for e, by in report.replaced or []
        ],
        "cycles": lambda: [views.path_json(model, c) for c in report.cycles or []],
    }
    for name in topics:
        result[name] = topic[name]() if _available(report, name) else None
    return result


def _available(report: Status, topic: str) -> bool:
    """Whether the configuration names the reserved relations that the topic depends on."""
    value = {
        "conflicts": report.conflicts,
        "replaced": report.replaced,
        "cycles": report.cycles,
    }[topic]
    return value is not None
