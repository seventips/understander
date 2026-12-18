"""Rule types, and values that reach queries by substitution."""

import re

import pyoxigraph as ox
import pytest

from understander.config import RDF_TYPE, load, parse
from understander.extract import Finding
from understander.rules import DOCUMENT, EDGE, _edges, check, rules


@pytest.fixture
def config(demo_project):
    return load(demo_project)


def test_rule_queries_contain_no_value_of_configuration(config):
    texts = {config.vocabulary, config.base}
    texts |= set(config.relations) | set(config.document_types) | set(config.block_types)
    for rule in rules(config):
        assert not [t for t in texts if t in rule.query], rule.query


def test_rule_values_are_variables_of_select_clause(config):
    for rule in rules(config):
        select = rule.query.split("WHERE", 1)[0]
        assert all(f"?{name}" in select for name in rule.values), rule.query


def test_rule_values_are_variables_of_where_clause(config):
    for rule in rules(config):
        where = rule.query.split("WHERE", 1)[1]
        assert all(re.search(rf"\?{name}\b", where) for name in rule.values), rule.query


CONFIG = """\
iri:
  base: https://example.org/x/
  vocabulary: https://example.org/x/o#
document_types:
  note: {label: Note, path: notes}
  task: {label: Task, path: tasks}
  idea: {label: Idea, path: ideas}
block_types:
  claim: {abbreviation: clm, label: Claim}
relations:
  based-on:
    field: based on
    meaning: Rests on the target.
    acyclic: true
    allowed:
      - { from: [note, task] }
      - { from_block: claim, to: [idea], to_block: claim }
  follows:
    field: follows
    meaning: Comes after the target.
  replaces:
    field: replaces
    meaning: Takes the place of the target.
    max_incoming: 2
    incompatible: [follows]
  contradicts:
    field: contradicts
    meaning: Says the opposite of the target.
    both_directions: true
    write_once: true
"""

# Front matter of each document. d -> e with based on and e -> d with follows form no cycle,
# because only based on is acyclic. The claim in j may point to the claim in k.
DOCUMENTS = {
    "notes/a": 'based on: "[[notes/a]]"',
    "notes/b": 'based on: "[[notes/c]]"',
    "notes/c": 'based on: "[[notes/b]]"',
    "notes/d": 'based on: "[[notes/e]]"',
    "notes/e": 'follows: "[[notes/d]]"',
    "ideas/i": 'based on: "[[notes/d]]"',
    "notes/x": "title: x",
    "tasks/t1": 'replaces: "[[notes/x]]"\nfollows: "[[notes/x]]"',
    "tasks/t2": 'replaces: "[[notes/x]]"',
    "tasks/t3": 'replaces: "[[notes/x]]"',
    "notes/p": 'contradicts: "[[notes/q]]"',
    "notes/q": 'contradicts: "[[notes/p]]"',
}


def test_check_with_each_rule_violated_reports_message_of_each_rule(tmp_path, run):
    (tmp_path / "understander.yml").write_text(CONFIG, encoding="utf-8")
    for name, front_matter in DOCUMENTS.items():
        path = tmp_path / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\n{front_matter}\n---\n# {name}\n", encoding="utf-8")
    (tmp_path / "ideas" / "j.md").write_text(
        "# J\n\nFirst claim (based on:: [[ideas/k#^clm-2]]). ^clm-1\n", encoding="utf-8"
    )
    (tmp_path / "ideas" / "k.md").write_text("# K\n\nSecond claim. ^clm-2\n", encoding="utf-8")
    assert run(tmp_path, "read").code == 0
    result = run(tmp_path, "check")
    assert result.code == 1
    max_message = "3 relationships 'replaces' point to doc/notes/x. At most 2 are allowed."
    twice = (
        "is written in both documents. The relationship applies in both directions and is "
        "written in only one of the two documents."
    )
    type_message = (
        "'based on' from doc/ideas/i to doc/notes/d is not allowed. "
        "understander.yml allows no reference with 'based on' from Idea."
    )
    cycle = (
        "'based on' from doc/notes/{0} to doc/notes/{1} is part of a cycle: "
        "'based on' leads from doc/notes/{1} back to doc/notes/{0}."
    )
    conflict = (
        "'replaces' and 'follows' both connect doc/tasks/t1 and doc/notes/x. "
        "understander.yml excludes this combination."
    )
    assert result.out.splitlines() == [
        f"E-REL-TYPE ideas/i.md:2 {type_message}",
        "E-REL-CYCLE notes/a.md:2 'based on' points to itself.",
        f"E-REL-CYCLE notes/b.md:2 {cycle.format('b', 'c')}",
        f"E-REL-CYCLE notes/c.md:2 {cycle.format('c', 'b')}",
        f"E-REL-TWICE notes/p.md:2 'contradicts' between doc/notes/p and doc/notes/q {twice}",
        f"E-REL-TWICE notes/q.md:2 'contradicts' between doc/notes/q and doc/notes/p {twice}",
        f"E-REL-CONFLICT tasks/t1.md:2 {conflict}",
        f"E-REL-MAX tasks/t1.md:2 {max_message}",
        f"E-REL-MAX tasks/t2.md:2 {max_message}",
        f"E-REL-MAX tasks/t3.md:2 {max_message}",
    ]


def test_check_with_relationship_without_location_reports_no_finding():
    config = parse(
        {
            "iri": {"base": "https://example.org/x/", "vocabulary": "https://example.org/x/o#"},
            "document_types": {"note": {"label": "Note", "path": "notes"}},
            "relations": {"based-on": {"field": "based on", "meaning": "M.", "acyclic": True}},
        }
    )
    a = "https://example.org/x/doc/notes/a"
    iri = config.relations["based-on"].iri
    store = ox.Store()
    store.add(ox.Quad(ox.NamedNode(a), ox.NamedNode(iri), ox.NamedNode(a)))
    assert check(store, config, {}) == []
    message = "'based on' points to itself."
    assert check(store, config, {(a, iri, a): [("notes/a.md", 2, "")]}) == [
        Finding("E-REL-CYCLE", "notes/a.md", 2, message)
    ]
    # Only E-REL-TYPE names a link to the ID after the front matter
    assert check(store, config, {(a, iri, a): [("notes/a.md", 2, "fm-1")]}) == [
        Finding("E-REL-CYCLE", "notes/a.md", 2, message)
    ]


# Limits at the relation and at a combination of allowed

LIMITS_CONFIG = """\
iri:
  base: https://example.org/x/
  vocabulary: https://example.org/x/o#
document_types:
  note: {label: Note, path: notes}
  task: {label: Task, path: tasks}
  idea: {label: Idea, path: ideas}
block_types:
  claim: {abbreviation: clm, label: Claim}
relations:
  links:
    field: links
    meaning: Points to the target.
    allowed:
      - { from: [task], to: [note], max_outgoing: 1 }
      - { from: [task, note], to: [idea], max_incoming: 1 }
  cites:
    field: cites
    meaning: Quotes the target.
    max_outgoing: 1
  answers:
    field: answers
    meaning: Replies to the target.
    max_outgoing: 0
"""

# t links to two notes and two ideas: only the two notes count for max_outgoing: 1. u links to
# one note, which stays within the limit of its own. i gets links from t and n. In k the block and
# the document are two sources with one relationship each. q exceeds max_outgoing: 0 with one.
LIMITS_DOCUMENTS = {
    "tasks/t": 'links:\n  - "[[notes/a]]"\n  - "[[notes/b]]"\n  - "[[ideas/i]]"\n  - "[[ideas/j]]"',
    "tasks/u": 'links: "[[notes/a]]"',
    "notes/n": 'links: "[[ideas/i]]"',
    "notes/m": 'cites:\n  - "[[notes/a]]"\n  - "[[notes/b]]"',
    "notes/q": 'answers: "[[notes/a]]"',
    "notes/a": "title: a",
    "notes/b": "title: b",
    "ideas/i": "title: i",
    "ideas/j": "title: j",
}


def read_limits_project(folder, run) -> None:
    """Write LIMITS_CONFIG, LIMITS_DOCUMENTS and notes/k with a block into folder and read it."""
    (folder / "understander.yml").write_text(LIMITS_CONFIG, encoding="utf-8")
    for name, front_matter in LIMITS_DOCUMENTS.items():
        path = folder / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\n{front_matter}\n---\n# {name}\n", encoding="utf-8")
    (folder / "notes" / "k.md").write_text(
        '---\ncites: "[[notes/a]]"\n---\n# K\n\nClaim (cites:: [[notes/b]]). ^clm-1\n',
        encoding="utf-8",
    )
    assert run(folder, "read").code == 0


def test_check_limits_count_relationships_of_relation_or_combination(tmp_path, run):
    read_limits_project(tmp_path, run)
    result = run(tmp_path, "check")
    outgoing = (
        "2 relationships 'links' start at doc/tasks/t. "
        "At most 1 is allowed for references from Task to Note."
    )
    incoming = (
        "2 relationships 'links' point to doc/ideas/i. "
        "At most 1 is allowed for references from Note or Task to Idea."
    )
    cites = "2 relationships 'cites' start at doc/notes/m. At most 1 is allowed."
    answers = "1 relationship 'answers' starts at doc/notes/q. At most 0 are allowed."
    assert result.out.splitlines() == [
        f"E-REL-MAX-OUT notes/m.md:3 {cites}",
        f"E-REL-MAX-OUT notes/m.md:4 {cites}",
        f"E-REL-MAX notes/n.md:2 {incoming}",
        f"E-REL-MAX-OUT notes/q.md:2 {answers}",
        f"E-REL-MAX-OUT tasks/t.md:3 {outgoing}",
        f"E-REL-MAX-OUT tasks/t.md:4 {outgoing}",
        f"E-REL-MAX tasks/t.md:5 {incoming}",
    ]


@pytest.mark.parametrize("key", ["links", "cites"])
def test_edges_of_relation_hold_its_relationships_and_types_of_ends_and_their_documents(
    tmp_path, run, key
):
    """The store of a relation holds nothing of other nodes. links has only documents as ends,
    cites also the block of notes/k, whose document gives its types."""
    read_limits_project(tmp_path, run)
    store = ox.Store()
    store.load(path=str(tmp_path / ".understander/local/graph.ttl"), format=ox.RdfFormat.TURTLE)
    relation = load(tmp_path).relations[key]
    predicate, document = ox.NamedNode(relation.iri), ox.NamedNode(DOCUMENT)
    relationships = [q.triple for q in store if q.predicate == predicate]
    ends = {t.subject for t in relationships} | {t.object for t in relationships}
    documents = {q.object for q in store if q.subject in ends and q.predicate == document}
    expected = {ox.Triple(t.subject, ox.NamedNode(EDGE), t.object) for t in relationships}
    expected |= {
        q.triple
        for q in store
        if (q.subject in ends and q.predicate in (RDF_TYPE, document))
        or (q.subject in documents and q.predicate == RDF_TYPE)
    }
    assert {q.triple for q in _edges(store, relation)} == expected


def test_check_relationship_from_block_of_unknown_type_names_block_in_document_type(tmp_path, run):
    # The block has no block type, so the message names its document type
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://example.org/x/', vocabulary: 'https://example.org/x/o#'}\n"
        "document_types: {note: {label: Note, path: notes}, log: {label: Log, path: logs}}\n"
        "relations:\n"
        "  refers-to: {field: refers to, meaning: M., allowed: [{from: [log], to: [note]}]}\n",
        encoding="utf-8",
    )
    for folder in ("notes", "logs"):
        (tmp_path / folder).mkdir()
    (tmp_path / "notes" / "n.md").write_text("# N\n", encoding="utf-8")
    (tmp_path / "logs" / "m.md").write_text("# M\n", encoding="utf-8")
    (tmp_path / "logs" / "l.md").write_text(
        "# L\n\nDone (refers to:: [[logs/m]]). ^x-1\n", encoding="utf-8"
    )
    run(tmp_path, "read")
    found = [line for line in run(tmp_path, "check").out.splitlines() if "E-REL-TYPE" in line]
    assert found == [
        (
            "E-REL-TYPE logs/l.md:3 'refers to' from doc/logs/l#x-1 to doc/logs/m is not allowed. "
            "From block in Log, 'refers to' may point to: Note."
        )
    ]


def test_rel_type_names_targets_sorted_like_column_target_in_household(tmp_path, run):
    # The rows of decision and of rationale in decision come together
    from tests.test_explain import household_copy  # noqa: PLC0415 - helper of the household

    root = household_copy(tmp_path)
    config = root / "understander.yml"
    text = config.read_text(encoding="utf-8")
    head = "    field: informed by\n    allowed:\n"
    assert text.count(head) == 1
    extra = "      - { from: [decision], from_block: rationale, to: [instruction] }\n"
    config.write_text(text.replace(head, head + extra), encoding="utf-8")
    decision = root / "decisions" / "Buy new washing machine.md"
    text = decision.read_text(encoding="utf-8")
    assert text.count(" ^reason-3") == 1
    reference = " (informed by:: [[Buy new washing machine]]) ^reason-3"
    decision.write_text(text.replace(" ^reason-3", reference), encoding="utf-8")
    run(root, "read")
    found = [line for line in run(root, "check").out.splitlines() if "E-REL-TYPE" in line]
    assert len(found) == 1
    assert found[0].endswith(
        "From Reason in Decision, 'informed by' may point to: Instruction, "
        "Observation in Maintenance log, Note."
    )
