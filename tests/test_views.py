"""about, why and what-if."""

import json
import shutil
import sys

import pytest

from tests.conftest import DOCUMENTATION, EXPECTED
from understander import cache, graph, views
from understander.cli import main
from understander.config import load

ABOUT = json.loads((EXPECTED / "about.json").read_text(encoding="utf-8"))
WHY = json.loads((EXPECTED / "why.json").read_text(encoding="utf-8"))
WHAT_IF = json.loads((EXPECTED / "what-if.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """Copy of the demo project after read, shared by the tests that only read the graph."""
    root = tmp_path_factory.mktemp("demo") / "documentation"
    shutil.copytree(DOCUMENTATION, root, ignore=shutil.ignore_patterns("local"))
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(root)
        assert main(["read"]) == 0
    return root


@pytest.mark.parametrize("key", sorted(ABOUT))
def test_about_json_of_each_document_with_id_matches_reference(demo, run, key):
    result = run(demo, "about", key, "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == ABOUT[key]


@pytest.mark.parametrize("key", sorted(WHY))
def test_why_json_of_each_node_matches_reference(demo, run, key):
    result = run(demo, "why", key, "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == WHY[key]


@pytest.mark.parametrize("key", sorted(WHAT_IF))
def test_what_if_json_of_each_node_matches_reference(demo, run, key):
    result = run(demo, "what-if", key, "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == WHAT_IF[key]


@pytest.mark.parametrize(
    ("args", "line"),
    [
        (["why", "A11Y/FR-03"], "A11Y/FR-03 (replaced by A11Y/FR-04)"),
        (
            ["what-if", "A11Y/SR-01"],
            "├─ A11Y/FR-03 (replaced by A11Y/FR-04) 'exists because of' A11Y/SR-01",
        ),
        (["about", "A11Y/FR-03"], "A11Y/FR-03 (replaced by A11Y/FR-04)"),
        (
            ["about", "A11Y/FR-04"],
            (
                "    └─ A11Y/FR-04 'succeeds' A11Y/FR-03 \"Picture puzzle with audio alternative\" "
                "(replaced by A11Y/FR-04)"
            ),
        ),
    ],
)
def test_text_output_of_replaced_document_names_successor(project, run, args, line):
    run(project, "read")
    assert line in run(project, *args).out.splitlines()


def test_text_output_with_language_de_is_german(german_project, run):
    # The field names and labels come from understander.yml and stay English
    run(german_project, "read")
    what_if = run(german_project, "what-if", "A11Y/BR-01").out.splitlines()
    assert "│  └─ A11Y/NFR-01 (siehe oben) 'exists because of' A11Y/SR-02" in what_if
    assert what_if[-1] == (
        "Ab der zweiten Ebene ist ein Eintrag betroffen, wenn sich der Eintrag darüber ändert."
    )
    about = run(german_project, "about", "A11Y/FR-03").out.splitlines()
    assert about[0] == "A11Y/FR-03 (ersetzt durch A11Y/FR-04)"
    assert about[1].startswith("  Titel: ")
    assert about[2] == "  Typ: Functional requirement"
    assert {"  verweist auf:", "  darauf verweisen:"} <= set(about)


# onto#business-requirement is the short form of an IRI of the vocabulary, which lies under the
# base of the demo project
@pytest.mark.parametrize("node", ["A11Y/XX-99", "onto#business-requirement"])
@pytest.mark.parametrize("command", ["about", "why", "what-if"])
def test_command_with_unknown_id_ends_with_2(project, run, command, node):
    run(project, "read")
    result = run(project, command, node)
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        f"No document has the ID or the name '{node}'.\n"
        "Name a document with its ID or with the name of its file without .md, as in a link.\n"
        "`understander list` shows the IDs of all documents.\n"
    )


def test_about_of_document_without_relationships_says_none(project, run):
    (project / "wiki" / "concepts" / "raw" / "notes.md").write_text("# Notes\n", encoding="utf-8")
    run(project, "read")
    result = run(project, "about", "doc/wiki/concepts/raw/notes")
    assert result.out == (
        "notes\n  title: Notes\n  type: Concept\n"
        "  file: wiki/concepts/raw/notes.md\n"
        "  links to:\n    none\n  linked from:\n    none\n  mentions:\n    none\n"
        "  mentioned in:\n    none\n"
    )


CONFIG = """\
iri:
  base: https://example.org/x/
  vocabulary: https://example.org/x/o#
document_types:
  note: {label: Note, path: notes}
block_types:
  claim: {abbreviation: clm, label: Claim}
relations:
  derives-from:
    field: needs
  resolves:
    field: solves
  conflicts-with:
    field: excludes
  supersedes:
    field: replaces
  refers-to:
    field: refers to
    meaning: Mentions the target.
    both_directions: true
"""


@pytest.fixture
def notes(tmp_path):
    """Project with the folder notes/, three reserved relations and one with its own key."""

    def write(**documents: str):
        (tmp_path / "understander.yml").write_text(CONFIG, encoding="utf-8")
        for name, text in documents.items():
            path = tmp_path / "notes" / f"{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return tmp_path

    return write


def steps_of(root, run, command: str, node: str) -> list:
    """The steps of the tree and the trees of the parts of the JSON output."""
    data = json.loads(run(root, command, node, "--json").out)
    return data["steps"] + data["parts"]


def test_what_if_follows_conflicts_with_in_both_directions_and_why_does_not(notes, run):
    # what-if of clm-1 follows the relationship in clm-1 against its writing
    # direction. The line keeps the writing direction, and the relationship does not lead back
    root = notes(a="# A\n\n- First (excludes:: [[#^clm-2]]) ^clm-1\n- Second ^clm-2\n")
    run(root, "read")
    assert run(root, "what-if", "doc/notes/a#clm-1").out == (
        "a#clm-1\n└─ a#clm-1 'excludes' a#clm-2\n"
    )
    step = json.loads(run(root, "what-if", "doc/notes/a#clm-1", "--json").out)["steps"][0]
    assert (step["source"], step["relation"], step["target"]) == (
        "doc/notes/a#clm-2",
        "conflicts-with",
        "doc/notes/a#clm-1",
    )
    assert steps_of(root, run, "why", "doc/notes/a#clm-2") == []


def test_way_starts_exactly_at_the_node_without_parts_or_document(notes, run):
    # No step from a part to its document or from a document to its parts. The tree of
    # a document is followed by the trees of its parts with steps
    root = notes(
        a='---\nneeds: "[[notes/b]]"\n---\n# A\n\n## Below\n\n- One (needs:: [[notes/c]]) ^clm-1\n',
        b="# B\n",
        c="# C\n",
        d="# D\n\n- Uses the section (needs:: [[notes/a#Below]]) ^clm-2\n",
    )
    run(root, "read")
    outputs = {
        ("why", "doc/notes/a"): "a\n└─ a 'needs' b\n\na#clm-1\n└─ a#clm-1 'needs' c\n",
        ("why", "doc/notes/a#clm-1"): "a#clm-1\n└─ a#clm-1 'needs' c\n",
        ("what-if", "doc/notes/a#below"): "a#below\n└─ d#clm-2 'needs' a#below\n",
        ("what-if", "doc/notes/b"): "b\n└─ a 'needs' b\n",
    }
    assert {args: run(root, *args).out for args in outputs} == outputs
    assert steps_of(root, run, "why", "doc/notes/a#below") == []
    assert steps_of(root, run, "what-if", "doc/notes/a#clm-1") == []


def test_why_and_about_show_part_with_name_of_its_document(notes, run):
    # A part appears with the name of its document, also in the same document, and
    # without the title, which only a document gets
    root = notes(
        a="# A\n\n- One (needs:: [[#^clm-2]]) ^clm-1\n- Two (needs:: [[notes/a]]) ^clm-2\n",
        b="# B\n\n- Three (needs:: [[notes/a#^clm-1]]) ^clm-3\n",
    )
    run(root, "read")
    about = run(root, "about", "doc/notes/a").out.splitlines()
    assert about[about.index("  links to:") + 1 :] == [
        "    ├─ a#clm-1 'needs' a#clm-2",
        # The argument shows its steps in this tree
        "    └─ a#clm-2 'needs' a (see above)",
        "  linked from:",
        "    └─ b#clm-3 'needs' a#clm-1",
        "  mentions:",
        "    none",
        "  mentioned in:",
        "    none",
    ]
    assert run(root, "why", "doc/notes/a#clm-1").out == (
        "a#clm-1\n└─ a#clm-1 'needs' a#clm-2\n   └─ a#clm-2 'needs' a\n"
    )
    assert run(root, "why", "doc/notes/b#clm-3").out == (
        "b#clm-3\n"
        "└─ b#clm-3 'needs' a#clm-1\n"
        "   └─ a#clm-1 'needs' a#clm-2\n"
        "      └─ a#clm-2 'needs' a\n"
    )


def test_why_sorts_steps_by_field_name_and_indents_below_step_that_is_not_last(notes, run):
    root = notes(
        a='---\nsolves: "[[notes/b]]"\nneeds: "[[notes/z]]"\n---\n# A\n',
        b="# B\n",
        z='---\nneeds: "[[notes/y]]"\n---\n# Z\n',
        y="# Y\n",
    )
    run(root, "read")
    assert run(root, "why", "doc/notes/a").out == (
        "a\n├─ a 'needs' z\n│  └─ z 'needs' y\n└─ a 'solves' b\n"
    )


def test_relation_with_own_key_is_not_followed_by_why_and_what_if(notes, run):
    # why and what-if follow only reserved relations, also not one in both directions
    root = notes(a='---\nrefers to: "[[notes/b]]"\n---\n# A\n', b="# B\n")
    run(root, "read")
    for command, node in (("why", "a"), ("why", "b"), ("what-if", "a"), ("what-if", "b")):
        assert steps_of(root, run, command, f"doc/notes/{node}") == []
    lines = run(root, "about", "doc/notes/a").out.splitlines()
    assert "    └─ a 'refers to' b \"B\"" in lines


def test_tree_shows_node_once_with_its_steps_also_in_a_cycle(notes, run):
    root = notes(
        a='---\nneeds: "[[notes/b]]"\n---\n# A\n', b='---\nneeds: "[[notes/a]]"\n---\n# B\n'
    )
    run(root, "read")
    assert run(root, "why", "doc/notes/a").out == (
        "a\n└─ a 'needs' b\n   └─ b 'needs' a (see above)\n"
    )
    assert run(root, "what-if", "doc/notes/a").out == (
        "a\n└─ b 'needs' a\n   └─ a (see above) 'needs' b\n\n"
        "From the second level on, an entry is affected if the entry above it changes.\n"
    )


def test_argument_matching_two_nodes_ends_with_2_and_names_both_encoded(notes, run):
    # The id X Y has the short form X%20Y with encoding, the id X%20Y the same without
    root = notes(a='---\nid: "X Y"\n---\n# A\n', b='---\nid: "X%20Y"\n---\n# B\n')
    run(root, "read")
    result = run(root, "why", "X%20Y")
    assert (result.code, result.out) == (2, "")
    assert result.err == "X%20Y matches more than one node: X%20Y, X%2520Y.\n"


def test_argument_with_encoding_finds_node(notes, run):
    root = notes(a='---\nid: "X Y"\n---\n# A\n')
    run(root, "read")
    assert run(root, "about", "X%20Y").out.splitlines()[0] == "X Y"


def test_document_with_two_successors_names_both_sorted(notes, run):
    # A split document has more than one successor
    root = notes(
        old="# Old\n",
        b='---\nreplaces: "[[notes/old]]"\n---\n# B\n',
        a='---\nreplaces: "[[notes/old]]"\nneeds: "[[notes/old]]"\n---\n# A\n',
    )
    run(root, "read")
    replaced = "old (replaced by a, b)"
    assert run(root, "about", "doc/notes/old").out.splitlines()[0] == replaced
    # why does not follow supersedes
    assert run(root, "why", "doc/notes/a").out.splitlines()[1:] == [f"└─ a 'needs' {replaced}"]
    assert run(root, "what-if", "doc/notes/old").out.splitlines()[0] == replaced
    data = json.loads(run(root, "about", "doc/notes/old", "--json").out)
    assert data["replaced_by"] == ["doc/notes/a", "doc/notes/b"]
    assert data["incoming"][0]["source_replaced_by"] == []
    step = json.loads(run(root, "why", "doc/notes/a", "--json").out)["steps"][0]
    assert step["replaced_by"] == ["doc/notes/a", "doc/notes/b"]


def test_tree_deeper_than_recursion_limit_ends_with_0(notes, run):
    # A chain of documents, each with needs on the one before
    depth = sys.getrecursionlimit() + 100
    documents = {"n0": "# N0\n"}
    for i in range(1, depth + 1):
        documents[f"n{i}"] = f'---\nneeds: "[[notes/n{i - 1}]]"\n---\n# N{i}\n'
    root = notes(**documents)
    run(root, "read")
    result = run(root, "why", f"doc/notes/n{depth}", "--depth", str(depth))
    assert (result.code, result.err) == (0, "")
    assert result.out.splitlines()[-1].endswith("└─ n1 'needs' n0")
    result = run(root, "what-if", "doc/notes/n0", "--depth", str(depth), "--json")
    assert (result.code, result.err) == (0, "")
    assert result.out.count('"see_above": false') == depth


# A section or block with the name of its document, # and its ID


def test_about_and_why_show_section_of_same_document_with_name_of_document(notes, run):
    root = notes(a="# A\n\n## Goal\n\nText (needs:: [[#Goal]]) ^clm-1\n")
    run(root, "read")
    about = run(root, "about", "doc/notes/a").out.splitlines()
    assert "    └─ a#clm-1 'needs' a#goal" in about
    assert run(root, "why", "doc/notes/a#clm-1").out == "a#clm-1\n└─ a#clm-1 'needs' a#goal\n"


# The short form decodes %23, so the document and the fragment may contain a #
HASH_TEXT = "# A\n\nText (needs:: [[#^clm-2]]) ^clm-1\n\nOther ^clm-2\n"
# File, front matter, argument and name of the document
WITH_HASH = [
    ("a", "---\nid: 'A#1'\n---\n", "A#1", "A#1"),
    ("c#1", "", "doc/notes/c#1", "c#1"),
]


@pytest.mark.parametrize("case", WITH_HASH, ids=["id-with-hash", "path-with-hash"])
def test_about_and_why_show_local_id_after_document_with_hash(notes, run, case):
    file, front, document, name = case
    root = notes(**{file: front + HASH_TEXT})
    run(root, "read")
    about = run(root, "about", document).out.splitlines()
    assert f"    └─ {name}#clm-1 'needs' {name}#clm-2" in about
    why = run(root, "why", f"{document}#clm-1").out
    assert why == f"{name}#clm-1\n└─ {name}#clm-1 'needs' {name}#clm-2\n"


def test_fragment_of_heading_with_hash_is_rest_after_document(notes, run):
    # A link cannot name such a heading: [[#C# Grundlagen]] is the heading Grundlagen under C
    root = notes(**{"c#1": "---\nid: 'A#1'\n---\n# A\n\n## C# Grundlagen\n"})
    run(root, "read")
    config = load(root)
    data = (root / cache.LOCAL_DIR / cache.GRAPH_FILE).read_bytes()
    model = views.Model(graph.load(data), config)
    [section] = [s for s in model.sections if model.short(s).endswith("grundlagen")]
    assert model.short(section) == "A#1#c#-grundlagen"
    assert model.fragment(section) == "c#-grundlagen"


def test_about_shows_owner_and_tags_only_when_set(notes, run):
    root = notes(a="---\nowner: me\ntags: [y, x]\n---\n# A\n", b="# B\n")
    run(root, "read")
    lines = run(root, "about", "doc/notes/a").out.splitlines()
    assert lines[:6] == [
        "a",
        "  title: A",
        "  type: Note",
        "  owner: me",
        "  tags: x, y",
        "  file: notes/a.md",
    ]
    assert run(root, "about", "doc/notes/b").out.splitlines()[2:4] == [
        "  type: Note",
        "  file: notes/b.md",
    ]


def test_about_leaves_out_title_equal_to_short_form(notes, run):
    root = notes(a='---\nid: A\nneeds: "[[notes/b]]"\n---\nText\n', b="---\nid: B\n---\nText\n")
    run(root, "read")
    lines = run(root, "about", "A").out.splitlines()
    assert "    └─ A 'needs' B" in lines
    assert lines[1] == "  title: A"


def test_successor_of_block_is_its_document_and_part_is_not_replaced(notes, run):
    # status: the relation that replaces replaces only the document it points to,
    # and the successor is the document of its source, also from a block
    root = notes(
        old="# Old\n\n## Step\n\nText\n",
        new="# New\n\n- New text (replaces:: [[notes/old]]) ^clm-1\n",
        kept="# Kept\n\n## Step\n\nText\n",
        other='---\nreplaces: "[[notes/kept#Step]]"\n---\n# Other\n',
    )
    run(root, "read")
    old = json.loads(run(root, "about", "doc/notes/old", "--json").out)
    assert old["replaced_by"] == ["doc/notes/new"]
    kept = json.loads(run(root, "about", "doc/notes/kept", "--json").out)
    assert kept["replaced_by"] == []
    tree = json.loads(run(root, "what-if", "doc/notes/old#step", "--json").out)
    assert tree["replaced_by"] == ["doc/notes/new"]
