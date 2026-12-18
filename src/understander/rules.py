"""Rule types of the configuration as SPARQL queries.

Each violation is a finding with code, file and line.
A finding about a relationship names every place where the relationship is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

import pyoxigraph as ox

from understander.config import RDF_TYPE, U, integer, u
from understander.extract import Finding
from understander.graph import Edge, Location, Unresolved, prefixes, short, with_note
from understander.i18n import _, ngettext

if TYPE_CHECKING:
    from collections.abc import Callable

    from understander.config import Allowed, Config, Relation

Row = dict[str, str]


# Predicate of the edges in the store of a single relation, see Rule.edges_of
EDGE = U + "edge"
DOCUMENT = U + "document"


@dataclass(frozen=True)
class Rule:
    code: str
    # The query names no value of the configuration. Each value is substituted for a variable.
    # Oxigraph substitutes only variables in the SELECT clause, so the query lists
    # them there and in the SELECT clause of each subquery that uses them.
    query: str
    values: dict[str, ox.NamedNode | ox.Literal]
    # Relation whose locations the finding names; None: the finding names the document
    relation: Relation | None
    message: Callable[[Row], str]
    # The query of such a rule reads the relationships of this relation as u:edge in a store of
    # their own, with the types of both ends and of their documents (_edges). A property path
    # cannot contain a variable, and E-REL-TYPE runs many times faster on this store than on the
    # whole graph, with the same findings (plan, S10).
    edges_of: Relation | None = None


def check(
    store: ox.Store,
    config: Config,
    locations: dict[Edge, list[Location]],
    unresolved: list[Unresolved] | None = None,
) -> list[Finding]:
    """Evaluate all rules of the configuration on the graph.

    E-REL-REQUIRED is left out for a document whose links with the field name of the relation
    all end in E-LINK-TARGET, which names the cause.
    """
    findings: list[Finding] = []
    only_unresolved = _only_unresolved(store, locations, unresolved or [])
    # One store per relation, shared by its rules
    stores: dict[str, ox.Store] = {}
    for rule in rules(config):
        source = store
        if rule.edges_of is not None:
            iri = rule.edges_of.iri
            if iri not in stores:
                stores[iri] = _edges(store, rule.edges_of)
            source = stores[iri]
        result = source.query(
            rule.query,
            prefixes=prefixes(config),
            substitutions={ox.Variable(name): value for name, value in rule.values.items()},
        )
        if not isinstance(result, ox.QuerySolutions):
            continue  # pragma: no mutate — every rule query is a SELECT, this only narrows the type
        names = [v.value for v in result.variables if v.value not in rule.values]
        for solution in result:
            full = {name: solution[name] for name in names}
            row = {name: short(term, config) for name, term in full.items()}
            message = rule.message(row)
            if rule.relation is not None:
                # ?s and ?o are in a triple pattern of every rule with a relation, so both are bound
                edge = (full["s"].value, rule.relation.iri, full["o"].value)
                # After a link to the ID after the front matter, E-REL-TYPE names it
                typed = rule.code == "E-REL-TYPE"
                findings += [
                    Finding(rule.code, f, n, with_note(message, pointed) if typed else message)
                    for f, n, pointed in locations.get(edge, [])
                ]
            elif (full["s"].value, rule.values["rel"].value) not in only_unresolved:
                # Only E-REL-REQUIRED has no relation; ?rel is its relation
                findings.append(Finding(rule.code, row["file"], 1, message))
    return list(dict.fromkeys(findings))


def _only_unresolved(
    store: ox.Store, locations: dict[Edge, list[Location]], unresolved: list[Unresolved]
) -> set[tuple[str, str]]:
    """Document and relation of each link with a field name without a target, unless a
    relationship of the relation starts at the document or one of its parts."""
    if not unresolved:
        return set()
    document = u("document")

    def of(iri: str) -> str:
        # Each document and part has u:document, the document itself as object for a document
        quad = next(store.quads_for_pattern(ox.NamedNode(iri), document, None), None)
        return quad.object.value if quad and isinstance(quad.object, ox.NamedNode) else iri

    failed = {(of(source), relation) for source, relation, _file, _line in unresolved}
    return failed - {(of(source), relation) for source, relation, _target in locations}


def _edges(store: ox.Store, relation: Relation) -> ox.Store:
    """Store with the relationships of one relation as u:edge and the types of their ends.

    Each end keeps its types and its u:document, each document of an end its types.
    """
    predicate = ox.NamedNode(EDGE)
    relationships = list(store.quads_for_pattern(None, ox.NamedNode(relation.iri), None))
    quads = [ox.Quad(q.subject, predicate, q.object) for q in relationships]
    ends = {q.subject for q in relationships}
    # read writes only IRIs as targets of relationships
    ends |= {q.object for q in relationships if isinstance(q.object, ox.NamedNode)}
    document = ox.NamedNode(DOCUMENT)
    for end in ends:
        quads += store.quads_for_pattern(end, RDF_TYPE, None)
        for link in store.quads_for_pattern(end, document, None):
            quads.append(link)
            if isinstance(link.object, ox.NamedNode):  # pragma: no mutate - u:document is an IRI
                quads += store.quads_for_pattern(link.object, RDF_TYPE, None)
    edges = ox.Store()
    edges.extend(quads)
    return edges


def rules(config: Config) -> list[Rule]:
    """One query per rule of each relation, in the order of the relations."""
    label = config.label
    out: list[Rule] = []
    for r in config.relations.values():
        rel = ox.NamedNode(r.iri)
        if r.allowed:
            values: dict[str, ox.NamedNode | ox.Literal] = {}
            branches = " UNION ".join(  # pragma: no mutate — SPARQL keywords ignore case
                _allowed_pattern(config, a, values) for a in r.allowed
            )
            out.append(
                Rule(
                    "E-REL-TYPE",
                    # MINUS evaluates the allowed combinations once for all relationships,
                    # FILTER NOT EXISTS once per relationship. ?st is the document type of the
                    # source, ?sb its block type, ?block whether it is a block.
                    f"SELECT {_projection(values)} ?s ?o ?st ?sb ?block WHERE {{\n"
                    "  ?s u:edge ?o .\n"
                    f"  MINUS {{ {branches} }}\n"
                    "  ?s u:document/a ?st . FILTER (?st != u:Document)\n"
                    "  OPTIONAL { ?s a u:Block , ?sb . FILTER (?sb != u:Block) }\n"
                    "  BIND (EXISTS { ?s a u:Block } AS ?block)\n}",
                    values,
                    r,
                    partial(_type_message, config, r),
                    edges_of=r,
                )
            )
        out.extend(
            Rule(
                "E-REL-REQUIRED",
                """SELECT ?type ?rel ?s ?file WHERE {
  ?s a ?type ; u:file ?file .
  MINUS { ?p u:document ?s . ?p ?rel ?x }
}""",
                {"type": config.type_iri(t), "rel": rel},
                None,
                lambda row, r=r, t=t: _(
                    "{document} has no relationship '{field}'. It is required for {type}."
                ).format(document=row["s"], field=r.field, type=label(t)),
            )
            for t in r.required
        )
        out.extend(_required_combinations(config, r))
        if r.same_type:
            out.append(
                Rule(
                    "E-REL-TYPE",
                    # Each document has u:Document and its document type as types
                    """SELECT ?s ?o ?st ?ot WHERE {
  ?s u:edge ?o . ?s u:document/a ?st . ?o u:document/a ?ot .
  FILTER (?st != u:Document && ?ot != u:Document && ?st != ?ot)
}""",
                    {},
                    r,
                    lambda row, r=r: _(
                        "'{field}' from {source} to {target} connects {source_type} and "
                        "{target_type}. '{field}' is allowed only between documents of the same "
                        "type."
                    ).format(
                        field=r.field,
                        source=row["s"],
                        target=row["o"],
                        source_type=label(row["st"].removeprefix("o:")),
                        target_type=label(row["ot"].removeprefix("o:")),
                    ),
                    edges_of=r,
                )
            )
        if r.acyclic:
            out.append(
                Rule(
                    "E-REL-CYCLE",
                    """SELECT ?s ?o WHERE {
  ?s u:edge ?o . ?o u:edge* ?s
}""",
                    {},
                    r,
                    lambda row, r=r: (
                        _("'{field}' points to itself.").format(field=r.field)
                        if row["s"] == row["o"]
                        else _(
                            "'{field}' from {source} to {target} is part of a cycle: "
                            "'{field}' leads from {target} back to {source}."
                        ).format(field=r.field, source=row["s"], target=row["o"])
                    ),
                    edges_of=r,
                )
            )
        out.extend(_limits(config, r))
        for key in r.incompatible:
            other = config.relations[key]
            out.append(
                Rule(
                    "E-REL-CONFLICT",
                    """SELECT ?rel ?other ?s ?o WHERE {
  ?s ?rel ?o . ?s ?other ?o
}""",
                    {"rel": rel, "other": ox.NamedNode(other.iri)},
                    r,
                    lambda row, r=r, other=other: _(
                        "'{field}' and '{other}' both connect {source} and {target}. "
                        "understander.yml excludes this combination."
                    ).format(field=r.field, other=other.field, source=row["s"], target=row["o"]),
                )
            )
        if r.write_once:
            out.append(
                Rule(
                    "E-REL-TWICE",
                    """SELECT ?rel ?s ?o WHERE {
  ?s ?rel ?o . ?o ?rel ?s . FILTER (?s != ?o)
}""",
                    {"rel": rel},
                    r,
                    lambda row, r=r: _(
                        "'{field}' between {source} and {target} is written in both documents. "
                        "The relationship applies in both directions and is written in only one "
                        "of the two documents."
                    ).format(field=r.field, source=row["s"], target=row["o"]),
                )
            )
    return out


def _required_combinations(config: Config, relation: Relation) -> list[Rule]:
    """E-REL-REQUIRED for each type under from of a combination with required: true.

    A relationship from the document or one of its blocks fulfils the combination. The query
    reads the whole graph, because a document without relationships is not in the store of the
    relation.
    """
    out = []
    for allowed in relation.allowed:
        if not allowed.required:
            continue
        combination = combination_text(Names(config), allowed)
        for key in allowed.from_types:
            values: dict[str, ox.NamedNode | ox.Literal] = {
                "type": config.type_iri(key),
                "rel": ox.NamedNode(relation.iri),
            }
            pattern = _allowed_pattern(config, allowed, values, ends=("p", "o"), edge="?rel")
            out.append(
                Rule(
                    "E-REL-REQUIRED",
                    f"""SELECT {_projection(values)} ?s ?file WHERE {{
  ?s a ?type ; u:file ?file .
  MINUS {{ ?p u:document ?s . {pattern} }}
}}""",
                    values,
                    None,
                    lambda row, key=key, combination=combination: _(
                        "{document} has no relationship '{field}' for {combination}. It is "
                        "required for {type}."
                    ).format(
                        document=row["s"],
                        field=relation.field,
                        combination=combination,
                        type=config.label(key),
                    ),
                )
            )
    return out


# The end of a relationship that a limit counts at: the target for max_incoming, the source for
# max_outgoing
LIMITS = (("max_incoming", "E-REL-MAX", "o"), ("max_outgoing", "E-REL-MAX-OUT", "s"))


def _limits(config: Config, relation: Relation) -> list[Rule]:
    """E-REL-MAX and E-REL-MAX-OUT for the limits of the relation and of its combinations."""
    out = []
    rel = ox.NamedNode(relation.iri)
    for key, code, end in LIMITS:
        # ?x is the other end of each counted relationship
        counted = "?x ?rel ?o" if end == "o" else "?s ?rel ?x"
        maximum = getattr(relation, key)
        if maximum is not None:
            out.append(
                Rule(
                    code,
                    f"""SELECT ?rel ?max ?s ?o ?n WHERE {{
  ?s ?rel ?o .
  {{ SELECT ?rel ?max ?{end} (COUNT(?x) AS ?n) WHERE {{ {counted} }}
    GROUP BY ?rel ?max ?{end} HAVING (COUNT(?x) > ?max) }}
}}""",
                    {"rel": rel, "max": integer(maximum)},
                    relation,
                    partial(_limit_message, relation.field, maximum, end, None),
                )
            )
        for allowed in relation.allowed:
            maximum = getattr(allowed, key)
            if maximum is None:
                continue
            values: dict[str, ox.NamedNode | ox.Literal] = {"max": integer(maximum)}
            pattern = _allowed_pattern(config, allowed, values)
            # The same combination with ?x at the other end, so that the subquery counts the
            # relationships of ?s or ?o that fulfil the combination
            ends = ("x", "o") if end == "o" else ("s", "x")
            others = _allowed_pattern(config, allowed, values, ends=ends)
            names = _projection(values)
            combination = combination_text(Names(config), allowed)
            out.append(
                Rule(
                    code,
                    f"""SELECT {names} ?s ?o ?n WHERE {{
  {pattern}
  {{ SELECT {names} ?{end} (COUNT(DISTINCT ?x) AS ?n) WHERE {{ {others} }}
    GROUP BY {names} ?{end} HAVING (COUNT(DISTINCT ?x) > ?max) }}
}}""",
                    values,
                    relation,
                    partial(_limit_message, relation.field, maximum, end, combination),
                    edges_of=relation,
                )
            )
    return out


def _limit_message(field: str, maximum: int, end: str, combination: str | None, row: Row) -> str:
    """Message of E-REL-MAX and E-REL-MAX-OUT. Each of the two numbers decides the plural form of
    its sentence."""
    count = int(row["n"])
    if end == "o":
        found = ngettext(
            "{n} relationship '{field}' points to {target}.",
            "{n} relationships '{field}' point to {target}.",
            count,
        )
    else:
        found = ngettext(
            "{n} relationship '{field}' starts at {source}.",
            "{n} relationships '{field}' start at {source}.",
            count,
        )
    found = found.format(n=count, field=field, source=row["s"], target=row["o"])
    if combination is None:
        allowed = ngettext("At most {max} is allowed.", "At most {max} are allowed.", maximum)
    else:
        allowed = ngettext(
            "At most {max} is allowed for {combination}.",
            "At most {max} are allowed for {combination}.",
            maximum,
        )
    return f"{found} {allowed.format(max=maximum, combination=combination)}"


def _projection(values: dict[str, ox.NamedNode | ox.Literal]) -> str:
    return " ".join(f"?{name}" for name in values)


def _allowed_pattern(
    config: Config,
    allowed: Allowed,
    values: dict[str, ox.NamedNode | ox.Literal],
    *,
    ends: tuple[str, str] = ("s", "o"),
    edge: str = "u:edge",
) -> str:
    """Pattern of one allowed combination between the variables in ends, source and target.
    Adds its types and block types to values; a type already in values keeps its variable.

    edge is the predicate of the relationship: u:edge in the store of the relation, a variable
    for the relation in the whole graph.

    Each combination starts with the relationship ?s u:edge ?o. It binds both ends, also in a
    combination that names only one side, and Oxigraph joins the types to the relationships of
    the relation instead of to all documents of these types.
    """

    def variable(key: str) -> str:
        iri = config.type_iri(key)
        name = next((n for n, v in values.items() if n.startswith("t") and v == iri), None)
        if name is None:
            # values grows with each type, so its size gives each variable its own name
            name = f"t{len(values)}"
            values[name] = iri
        return f"?{name}"

    source, target = ends
    parts = [f"?{source} {edge} ?{target} ."]
    if allowed.from_types:
        types = ", ".join(variable(key) for key in allowed.from_types)
        parts.append(f"?{source} u:document/a ?st . FILTER (?st IN ({types}))")
    if allowed.from_block:
        parts.append(f"?{source} a {variable(allowed.from_block)} .")
    if allowed.to_types:
        types = ", ".join(variable(key) for key in allowed.to_types)
        parts.append(f"?{target} u:document/a ?ot . FILTER (?ot IN ({types}))")
    if allowed.to_block:
        parts.append(f"?{target} a {variable(allowed.to_block)} .")
    return "{ " + " ".join(parts) + " }"


def _type_message(config: Config, relation: Relation, row: Row) -> str:
    """E-REL-TYPE of allowed: the source as in the column source and the targets that allowed
    permits for it, each once and sorted like the column target."""
    names = Names(config)
    document_type = row["st"].removeprefix("o:")
    block_type = row["sb"].removeprefix("o:") or None
    if row["block"] == "true" and block_type is None:
        # A block whose ID names no known block type
        kind = _("block in {type}").format(type=names.of(document_type))
    else:
        kind = cell(names, End(document_type, block_type))
    ends = {
        o
        for s, o in pairs(names, relation)
        if s.type in (None, document_type) and s.block in (None, block_type)
    }
    targets = [cell(names, o) for o in sorted(ends, key=lambda end: end_order(names, end))]
    if targets:
        message = _(
            "'{field}' from {source} to {target} is not allowed. From {kind}, '{field}' may "
            "point to: {targets}."
        )
    else:
        message = _(
            "'{field}' from {source} to {target} is not allowed. understander.yml allows no "
            "reference with '{field}' from {kind}."
        )
    return message.format(
        field=relation.field,
        source=row["s"],
        target=row["o"],
        kind=kind,
        targets=", ".join(targets),
    )


@dataclass(frozen=True)
class Names:
    """How the rules name document types and block types in explain and in the findings of check:
    by label."""

    config: Config

    def of(self, key: str) -> str:
        return self.config.label(key)

    def order(self, key: str) -> str:
        """Sort name of a type: its label."""
        return self.config.label(key).casefold()

    def sorted(self, keys: tuple[str, ...]) -> list[str]:
        return sorted(keys, key=self.order)


@dataclass(frozen=True)
class End:
    """Source or target of a row of allowed: a document type, None for any document, with a block
    type or without."""

    type: str | None
    block: str | None


def end_order(names: Names, end: End) -> tuple[bool, str, bool, str]:
    """By the document type; within it the document before its block types; any document last,
    before the block types in any document."""
    return (
        end.type is None,
        names.order(end.type) if end.type else "",
        end.block is not None,
        names.order(end.block) if end.block else "",
    )


def pairs(names: Names, relation: Relation) -> list[tuple[End, End]]:
    """The rows of allowed: each pair of source and target once, sorted by source, then target."""
    found = {
        (End(s, a.from_block), End(o, a.to_block)): None
        for a in relation.allowed
        for s in a.from_types or (None,)
        for o in a.to_types or (None,)
    }
    return sorted(found, key=lambda pair: (end_order(names, pair[0]), end_order(names, pair[1])))


def required_by(config: Config, key: str) -> list[str]:
    """Relations that each document of the type needs, after required at the relation or at a
    combination."""
    return [
        r.key
        for r in config.relations.values()
        if key in r.required or any(a.required and key in a.from_types for a in r.allowed)
    ]


def required_fields(config: Config, key: str) -> list[str]:
    """The field names of the relations that each document of the type needs, by field name like
    the relations in explain KEY and the type files."""
    return sorted((config.relations[k].field for k in required_by(config, key)), key=str.casefold)


def type_pairs(names: Names, relation: Relation, document_type: str) -> list[tuple[End, End]]:
    """The rows of allowed that apply to documents of the type: those with it or any document in
    source or target."""
    return [(s, o) for s, o in pairs(names, relation) if {s.type, o.type} & {document_type, None}]


def cell(names: Names, end: End) -> str:
    """A cell of the columns source and target, also the source in E-REL-TYPE."""
    if end.type is None:
        if end.block:
            return _("{part} in any document").format(part=names.of(end.block))
        return _("any document")
    if end.block:
        return _("{part} in {types}").format(part=names.of(end.block), types=names.of(end.type))
    return names.of(end.type)


def combination_text(names: Names, allowed: Allowed) -> str:
    """A combination in sentences and messages, such as references from A or B to C."""

    def side(types: tuple[str, ...], part: str | None) -> str:
        if not types:
            return cell(names, End(None, part))
        # Translators: joins the labels of document types, such as "A or B"
        joined = _(" or ").join(names.of(t) for t in names.sorted(types))
        if part:
            return _("{part} in {types}").format(part=names.of(part), types=joined)
        return joined

    target = side(allowed.to_types, allowed.to_block)
    if not allowed.from_types and not allowed.from_block:
        # "from" asks for another case in some languages, as "von jedem Dokument" in German
        return _("references from any document to {target}").format(target=target)
    source = side(allowed.from_types, allowed.from_block)
    return _("references from {source} to {target}").format(source=source, target=target)


def from_front_matter(relation: Relation) -> bool:
    """The relation allows a reference in the front matter: it connects not only parts and has
    no allowed or a combination without from_block."""
    return not relation.parts and (
        not relation.allowed or any(not a.from_block for a in relation.allowed)
    )


def to_block(relation: Relation) -> bool:
    """Each reference of the relation points to a block: it connects only parts, or each of its
    combinations has to_block."""
    return relation.parts or (bool(relation.allowed) and all(a.to_block for a in relation.allowed))


def example_relation(config: Config, relations: list[Relation]) -> Relation | None:
    """The relation of the examples in explain: of the relations that allow a
    reference from the front matter to a document, the first that a document type needs, otherwise
    the first. Such a relation has no allowed or a combination without from_block and to_block and
    connects not only parts."""
    front = [
        r
        for r in relations
        if not r.parts
        and (not r.allowed or any(not (a.from_block or a.to_block) for a in r.allowed))
    ]
    # A new document of the type needs it, so the example shows a relationship that check asks for
    needed = {key for t in config.document_types for key in required_by(config, t)}
    return next((r for r in front if r.key in needed), next(iter(front), None))


def rows_paragraph() -> str:
    """The paragraph under Rules without its last sentence: what a cell with a document type or
    with a block type applies to, what applies to a relation without a table and which rules
    understander sets for a reserved relation."""
    return _(
        "If the source or the target names only a document type or any document, the row applies "
        "to the document and to every section and block with an ID in it. If the source or the "
        "target names a block type, the row applies only to blocks of this type. The sentences "
        "below a table can restrict its rows. For a relation without a table, any source may "
        "point to any target unless its sentences say otherwise. For a reserved relation, "
        "understander sets whether it applies in both directions and whether it connects only "
        "parts or only a document as target. All other rules are in understander.yml."
    )


def rules_paragraph() -> str:
    """The paragraph under Rules in explain."""
    return rows_paragraph() + " " + _("A relation that is not listed here has no rules.")


def allowed_sentence(relation: Relation) -> str:
    """The sentence above the table of the allowed references of a relation."""
    return _("Allowed references: the source may refer to the target with '{field}'.").format(
        field=relation.field
    )


def has_rules(names: Names, relation: Relation) -> bool:
    """The relation has a table or a sentence below it, so that Rules lists it."""
    return bool(relation.allowed) or bool(rule_sentences(names, relation))


def rule_sentences(names: Names, relation: Relation) -> list[str]:
    """Each rule of the relation except allowed as a sentence below its table, in the order of the
    rule types, then the level of a reserved relation. Sentences
    of the same rule type about combinations follow the text of their combination."""
    field = relation.field
    by_text = sorted(
        ((combination_text(names, a), a) for a in relation.allowed),
        key=lambda item: item[0].casefold(),
    )
    out = []
    if relation.required:
        out.append(_needs(names, field, relation.required, None))
    out.extend(_needs(names, field, a.from_types, text) for text, a in by_text if a.required)
    if relation.acyclic:
        # A chain follows set references as why, what-if and path do
        sentence = _(
            "Chains of '{field}' do not lead back to their start. A chain continues only at the "
            "document or block that the previous reference points to."
        )
        out.append(sentence.format(field=field))
    for key, _code, end in LIMITS:
        maximum = getattr(relation, key)
        if maximum is not None:
            out.append(_limit_sentence(field, maximum, end, None))
        out.extend(
            _limit_sentence(field, limit, end, text)
            for text, a in by_text
            if (limit := getattr(a, key)) is not None
        )
    sentence = _("'{field}' and '{other}' must not both connect the same source and target.")
    out.extend(
        sentence.format(field=field, other=names.config.relations[key].field)
        for key in relation.incompatible
    )
    if relation.same_type:
        out.append(
            _("'{field}' is allowed only between documents of the same type.").format(field=field)
        )
    if relation.write_once:
        out.append(
            _(
                "'{field}' applies in both directions and is written in only one of the two "
                "documents."
            ).format(field=field)
        )
    elif relation.both_directions:
        out.append(_("'{field}' applies in both directions.").format(field=field))
    return out + _level_sentences(relation)


def _level_sentences(relation: Relation) -> list[str]:
    """The level of a reserved relation, worded like E-RELATION-LEVEL."""
    if relation.document_target:
        sentence = _("The target of '{field}' is a whole document, linked without #.")
    elif relation.parts:
        sentence = _(
            "'{field}' connects parts: write it as an inline field in a block with a block ID. "
            "Its target is a part, linked with #^ and a block ID or with # and a heading."
        )
    else:
        return []
    return [sentence.format(field=relation.field)]


def _needs(names: Names, field: str, types: tuple[str, ...], combination: str | None) -> str:
    """Sentence of required: the documents of these types need the relationship, in the front
    matter or in one of their blocks."""
    joined = ", ".join(names.of(t) for t in names.sorted(types))
    if combination is None:
        text = ngettext(
            "Each document of the type {types} needs at least one relationship '{field}'. It can "
            "stand in the front matter or in one of its blocks.",
            "Each document of these types needs at least one relationship '{field}': {types}. It "
            "can stand in the front matter or in one of its blocks.",
            len(types),
        )
    else:
        text = ngettext(
            "Each document of the type {types} needs at least one relationship '{field}' for "
            "{combination}. It can stand in the front matter or in one of its blocks.",
            "Each document of these types needs at least one relationship '{field}' for "
            "{combination}: {types}. It can stand in the front matter or in one of its blocks.",
            len(types),
        )
    return text.format(types=joined, field=field, combination=combination)


def _limit_sentence(field: str, maximum: int, end: str, combination: str | None) -> str:
    """Sentence of max_incoming or max_outgoing, of the relation or of a combination."""
    if end == "o" and combination is None:
        text = ngettext(
            "At most {max} relationship '{field}' points to the same target.",
            "At most {max} relationships '{field}' point to the same target.",
            maximum,
        )
    elif end == "o":
        text = ngettext(
            "At most {max} relationship '{field}' points to the same target for {combination}.",
            "At most {max} relationships '{field}' point to the same target for {combination}.",
            maximum,
        )
    elif combination is None:
        text = ngettext(
            "At most {max} relationship '{field}' starts at the same source.",
            "At most {max} relationships '{field}' start at the same source.",
            maximum,
        )
    else:
        text = ngettext(
            "At most {max} relationship '{field}' starts at the same source for {combination}.",
            "At most {max} relationships '{field}' start at the same source for {combination}.",
            maximum,
        )
    return text.format(max=maximum, field=field, combination=combination)
