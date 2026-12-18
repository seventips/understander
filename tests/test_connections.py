"""about over several steps, for a part and for a pattern."""

import json
import shutil

import pytest

from tests.conftest import DOCUMENTATION, EXPECTED, TESTSUITE, request_id
from understander.cli import main

ABOUT_CALLS = json.loads((EXPECTED / "about-calls.json").read_text(encoding="utf-8"))
HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"
FILTER = "doc/instructions/Clean lint filter"
LOG = "doc/logs/2026-03-14 Washing machine descaled"


def copy_and_read(source, target):
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("local"))
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(target)
        assert main(["read"]) == 0
    return target


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """Copy of the demo project after read, shared by the tests that only read the graph."""
    return copy_and_read(DOCUMENTATION, tmp_path_factory.mktemp("demo") / "documentation")


@pytest.fixture(scope="module")
def household(tmp_path_factory):
    return copy_and_read(HOUSEHOLD, tmp_path_factory.mktemp("household") / "documentation")


def options(request: dict) -> list[str]:
    """Options of a request in about-calls.json, each list value as repeated option."""
    args = ["--depth", str(request["depth"])] if "depth" in request else []
    for name in ("relation", "tag"):
        for value in request.get(name, []):
            args += [f"--{name}", value]
    return args


def walk(steps: list[dict]):
    """Each step of a tree in JSON and all steps below it."""
    for step in steps:
        yield step
        yield from walk(step["steps"])


@pytest.mark.parametrize("case", ABOUT_CALLS, ids=lambda c: request_id(c["request"]))
def test_about_json_with_options_matches_reference(demo, run, case):
    request = case["request"]
    result = run(demo, "about", request["id"], *options(request), "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == case["result"]


def test_about_names_incoming_relationships_with_field_names(demo, run):
    lines = run(demo, "about", "A11Y/NFR-01").out.splitlines()
    assert lines[lines.index("  linked from:") + 1 :] == [
        "    ├─ A11Y/SPEC-01 \"Registration form\" 'constrained by' A11Y/NFR-01",
        (
            '    └─ A11Y/NFR-02 "Cancel the registration after ten minutes without input" '
            "'in conflict with' A11Y/NFR-01"
        ),
        "  mentions:",
        "    none",
        "  mentioned in:",
        "    none",
    ]
    lines = run(demo, "about", "A11Y/NFR-01", "--relation", "constrained-by").out.splitlines()
    assert lines[-4:] == [
        "  links to:",
        "    none",
        "  linked from:",
        "    └─ A11Y/SPEC-01 \"Registration form\" 'constrained by' A11Y/NFR-01",
    ]


def test_about_of_part_shows_only_its_relationships_and_document_shows_them_too(demo, run):
    line = "A11Y/FR-01 \"Registration form for screen readers\" 'implements' A11Y/SR-01#ac-1"
    part = run(demo, "about", "A11Y/SR-01#ac-1").out.splitlines()
    assert part[-6:-4] == ["  linked from:", "    └─ " + line]
    assert any(row.endswith(line) for row in run(demo, "about", "A11Y/SR-01").out.splitlines())


def test_about_pattern_shows_each_matching_document_separated_by_blank_line(demo, run):
    out = run(demo, "about", "A11Y/SR-*").out
    blocks = out.split("\n\n")
    assert [block.split("\n", 1)[0] for block in blocks] == [
        "A11Y/SR-01",
        "A11Y/SR-02",
        "A11Y/SR-03",
        "A11Y/SR-04",
    ]
    found = json.loads(run(demo, "about", "A11Y/SR-*", "--json").out)
    assert [entry["id"] for entry in found] == [
        "A11Y/SR-01",
        "A11Y/SR-02",
        "A11Y/SR-03",
        "A11Y/SR-04",
    ]


def test_about_pattern_sorts_documents_by_name_in_text_and_by_short_form_in_json(household, run):
    # The instructions come before the logs by short form and after them by name
    out = run(household, "about", "doc/*").out
    names = [block.split("\n", 1)[0] for block in out.split("\n\n")]
    assert names == sorted(names)
    assert names.index("2026-03-14 Washing machine descaled") < names.index("Clean lint filter")
    ids = [entry["id"] for entry in json.loads(run(household, "about", "doc/*", "--json").out)]
    assert ids == sorted(ids)
    assert ids.index(FILTER) < ids.index(LOG)


def test_about_pattern_without_match_says_no_results_and_ends_with_0(demo, run):
    result = run(demo, "about", "ZZ*")
    assert (result.code, result.out, result.err) == (0, "No results.\n", "")
    assert run(demo, "about", "ZZ*", "--json").out == "[]\n"


def test_about_with_depth_2_in_household_shows_logs_below_instruction(household, run):
    lines = run(household, "about", "Clean lint filter", "--depth", "2").out.splitlines()
    # The logs are cut off, because reasons of the decision refer to their observations
    assert lines[lines.index("  linked from:") + 1 :] == [
        "    └─ Descale washing machine 'prerequisite' Clean lint filter",
        (
            "       ├─ 2026-03-14 Washing machine descaled "
            '"Washing machine descaled on 2026-03-14" (cut off at depth 2) '
            "'performed per' Descale washing machine"
        ),
        (
            "       └─ 2026-09-20 Washing machine descaled "
            '"Washing machine descaled on 2026-09-20" (cut off at depth 2) '
            "'performed per' Descale washing machine"
        ),
        "  mentions:",
        "    none",
        "  mentioned in:",
        "    └─ Descale washing machine#step-1 mentions Clean lint filter",
    ]


# A reached document also follows the relationships of its parts


def test_about_follows_parts_of_each_reached_document(household, run):
    lines = run(household, "about", "Descale washing machine", "--depth", "2").out.splitlines()
    start = lines.index("  linked from:") + 1
    # A part stands without the title of its document, which would read like its text
    assert lines[start : lines.index("  mentions:")] == [
        (
            '    ├─ 2026-03-14 Washing machine descaled "Washing machine descaled on 2026-03-14" '
            "'performed per' Descale washing machine"
        ),
        (
            "    │  └─ Buy new washing machine#reason-1 'based on' "
            "2026-03-14 Washing machine descaled#observation-2"
        ),
        (
            '    └─ 2026-09-20 Washing machine descaled "Washing machine descaled on 2026-09-20" '
            "'performed per' Descale washing machine"
        ),
        (
            "       ├─ Buy new washing machine#reason-1 'based on' "
            "2026-09-20 Washing machine descaled#observation-1"
        ),
        (
            "       └─ Buy new washing machine#reason-2 'based on' "
            "2026-09-20 Washing machine descaled#observation-2"
        ),
    ]
    # A reached part follows only its own relationships: the reason leads to the decision only
    # from the decision on
    args = ("about", LOG + "#observation-2", "--depth", "2", "--json")
    found = json.loads(run(household, *args).out)
    [reason] = found["incoming"]
    assert reason["source"] == "doc/decisions/Buy new washing machine#reason-1"
    assert reason["steps"] == []


def test_why_and_path_go_on_from_document_not_from_its_parts(household, demo, run):
    # No step of why or path leads from a document to one of its parts
    part = "A11Y/SR-01#clm-1 'exists because of' accessibility-concept#clm-1"
    assert part in run(demo, "about", "A11Y/FR-04", "--depth", "2").out
    assert "A11Y/SR-01#clm-1" not in run(demo, "why", "A11Y/FR-04").out
    found = run(household, "path", "Buy new washing machine", "Descale washing machine")
    assert found.out == "No results.\n"


# Mentions


@pytest.mark.parametrize("depth", ["1", "2"])
def test_about_lists_mentions_in_both_directions_once(household, run, depth):
    mention = "    └─ Descale washing machine#step-1 mentions Clean lint filter"
    lines = run(household, "about", "Clean lint filter", "--depth", depth).out.splitlines()
    assert lines.count(mention) == 1
    assert lines[-4:] == ["  mentions:", "    none", "  mentioned in:", mention]
    lines = run(household, "about", "Descale washing machine", "--depth", depth).out.splitlines()
    assert lines.count(mention) == 1
    assert lines[-4:] == ["  mentions:", mention, "  mentioned in:", "    none"]


def test_about_json_lists_mentions_in_both_directions_and_none_without_relation(
    household, demo, run
):
    found = json.loads(run(household, "about", FILTER, "--json").out)
    assert (found["mentions"], found["mentioned_in"]) == (
        [],
        [
            {
                "source": "doc/instructions/Descale washing machine#step-1",
                "source_title": "Descale washing machine",
                "target": FILTER,
            }
        ],
    )
    found = json.loads(run(household, "about", "Descale washing machine", "--json").out)
    assert found["mentions"] == [
        {
            "source": "doc/instructions/Descale washing machine#step-1",
            "target": FILTER,
            "target_title": "Clean lint filter",
        }
    ]
    # A mention has no relation
    for node in (FILTER, "Descale washing machine"):
        filtered = run(household, "about", node, "--relation", "prerequisite")
        assert "mention" not in filtered.out
        args = ("about", node, "--relation", "prerequisite", "--json")
        data = json.loads(run(household, *args).out)
        assert (data["mentions"], data["mentioned_in"]) == (None, None)
    lines = run(demo, "about", "A11Y/SR-01").out.splitlines()
    assert lines[-4:] == ["  mentions:", "    none", "  mentioned in:", "    none"]


# A single part with its heading or its block type and text


def test_about_of_block_shows_block_type_and_text_also_with_caret(household, run):
    with_caret = run(household, "about", "Descale washing machine#^step-1")
    plain = run(household, "about", "Descale washing machine#step-1")
    assert (with_caret.code, with_caret.err) == (0, "")
    assert with_caret.out == plain.out
    assert with_caret.out.splitlines() == [
        "Descale washing machine#step-1",
        "  title: Descale washing machine",
        "  type: Instruction",
        "  file: instructions/Descale washing machine.md",
        "  block type: Step",
        "  text: Clean the lint filter as described in [[Clean lint filter]].",
        "  links to:",
        "    none",
        "  linked from:",
        "    none",
        "  mentions:",
        "    └─ Descale washing machine#step-1 mentions Clean lint filter",
        "  mentioned in:",
        "    none",
    ]
    data = json.loads(run(household, "about", "Descale washing machine#^step-1", "--json").out)
    assert (data["heading"], data["block_type"], data["block_type_label"], data["text"]) == (
        None,
        "step",
        "Step",
        "Clean the lint filter as described in [[Clean lint filter]].",
    )
    document = json.loads(run(household, "about", "Descale washing machine", "--json").out)
    keys = ("heading", "block_type", "block_type_label", "text")
    assert [document[k] for k in keys] == [None] * 4


def test_about_of_section_shows_its_heading_and_no_text(demo, run, tmp_path):
    lines = run(demo, "about", "accessibility-concept#standard").out.splitlines()
    assert "  heading: Standard" in lines
    assert not any(line.startswith(("  text:", "  block type:")) for line in lines)
    data = json.loads(run(demo, "about", "accessibility-concept#standard", "--json").out)
    assert (data["heading"], data["block_type"], data["text"]) == ("Standard", None, None)
    # A heading with umlauts and ß gives a section ID with the same letters
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("# A\n\n## Maßstab für Größe\n", encoding="utf-8")
    run(tmp_path, "read")
    lines = run(tmp_path, "about", "a#maßstab-für-größe").out.splitlines()
    assert "  heading: Maßstab für Größe" in lines


@pytest.mark.parametrize(
    "args",
    [
        ["about", "Descale washing machine#^step-9"],
        ["why", "doc/instructions/Descale washing machine#^step-9"],
        ["what-if", "Descale washing machine#^step-9"],
        ["path", "Descale washing machine#^step-9", "Clean lint filter"],
    ],
)
def test_caret_without_block_names_id_without_caret_and_ends_with_2(household, run, args):
    result = run(household, *args)
    message = "Descale washing machine has no block with the ID 'step-9'.\n"
    assert (result.code, result.out, result.err) == (2, "", message)


def test_why_what_if_and_path_take_block_with_caret(household, run):
    node = "2026-03-14 Washing machine descaled#observation-2"
    for command in ("why", "what-if"):
        with_caret = run(household, command, node.replace("#", "#^"))
        assert (with_caret.code, with_caret.out) == (0, run(household, command, node).out)
    end = "Buy new washing machine#^reason-1"
    assert run(household, "path", node.replace("#", "#^"), end).out == (
        "Buy new washing machine#reason-1 'based on' "
        "2026-03-14 Washing machine descaled#observation-2\n"
    )


def test_about_without_depth_shows_one_level_without_cut_off_note(household, run):
    result = run(household, "about", "Clean lint filter")
    assert "Washing machine descaled" not in result.out
    assert "cut off" not in result.out
    found = json.loads(run(household, "about", "Clean lint filter", "--json").out)
    assert [(s["cut_off"], s["steps"]) for s in found["incoming"]] == [(False, [])]


def test_about_with_depth_json_has_steps_ending_at_node_above(household, run):
    found = json.loads(run(household, "about", FILTER, "--depth", "2", "--json").out)
    [instruction] = found["incoming"]
    assert (instruction["see_above"], instruction["cut_off"]) == (False, False)
    assert instruction["target"] == FILTER
    assert {step["target"] for step in instruction["steps"]} == {instruction["source"]}


def test_about_keeps_direction_of_each_branch(demo, run):
    found = json.loads(run(demo, "about", "A11Y/FR-04", "--depth", "2", "--json").out)
    [requirement] = [s for s in found["outgoing"] if s["target"] == "A11Y/SR-01"]
    assert requirement["steps"]
    # The reached document leads on from itself and its parts, each from the source to the target
    assert {step["source"].split("#", 1)[0] for step in requirement["steps"]} == {"A11Y/SR-01"}


def test_about_shows_conflict_once_in_writing_direction_without_step_back(demo, run):
    found = json.loads(run(demo, "about", "A11Y/NFR-02", "--depth", "2", "--json").out)
    steps = walk(found["outgoing"] + found["incoming"])
    conflicts = [s for s in steps if s["relation"] == "conflicts-with"]
    assert [(s["source"], s["target"]) for s in conflicts] == [("A11Y/NFR-02", "A11Y/NFR-01")]
    assert found["incoming"] == []
    lines = run(demo, "about", "A11Y/NFR-02", "--depth", "2").out.splitlines()
    assert sum("'in conflict with'" in line for line in lines) == 1


def test_about_with_tag_leaves_out_nodes_without_tag_and_shows_argument(demo, run):
    tagged = {d["id"] for d in json.loads(run(demo, "list", "--tag", "release-1", "--json").out)}
    assert "A11Y/NFR-01" not in tagged
    found = json.loads(
        run(demo, "about", "A11Y/NFR-01", "--depth", "2", "--tag", "release-1", "--json").out
    )
    assert found["id"] == "A11Y/NFR-01"
    reached = [s["target"] for s in walk(found["outgoing"])]
    reached += [s["source"] for s in walk(found["incoming"])]
    assert reached
    assert {node.split("#", 1)[0] for node in reached} <= tagged, reached
    every = json.loads(run(demo, "about", "A11Y/NFR-01", "--depth", "2", "--json").out)
    assert len(list(walk(every["outgoing"] + every["incoming"]))) > len(reached)


def test_about_with_name_and_field_name_shows_same_as_with_id_and_key(household, run):
    by_name = run(
        household, "about", "2026-03-14 Washing machine descaled", "--relation", "based on"
    )
    by_id = run(household, "about", LOG, "--relation", "derives-from")
    assert (by_name.code, by_name.err) == (0, "")
    assert by_name.out == by_id.out
    assert "'based on'" in by_name.out


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ["A11Y/XX-99"],
            (
                "No document has the ID or the name 'A11Y/XX-99'.\n"
                "Name a document with its ID or with the name of its file without .md, as in a "
                "link.\n`understander list` shows the IDs of all documents."
            ),
        ),
        (
            ["A11Y/NFR-01", "--relation", "derives-from,unknown"],
            (
                "'unknown' is neither the key nor the field name of a relation in "
                "understander.yml. The relations: `understander explain --relations`"
            ),
        ),
    ],
)
def test_about_with_unknown_id_or_relation_ends_with_2(demo, run, args, message):
    result = run(demo, "about", *args)
    assert (result.code, result.out, result.err) == (2, "", message + "\n")


def test_visualize_with_depth_shows_documents_of_both_trees_of_about(demo, run):
    found = json.loads(run(demo, "about", "A11Y/BR-01", "--depth", "2", "--json").out)
    nodes = {
        n for s in walk(found["outgoing"] + found["incoming"]) for n in (s["source"], s["target"])
    }
    documents = {node.split("#", 1)[0] for node in nodes} | {"A11Y/BR-01"}
    picture = json.loads(run(demo, "visualize", "A11Y/BR-01", "--depth", "2", "--json").out)
    assert set(picture["documents"]) == documents
    picture = json.loads(
        run(
            demo, "visualize", "A11Y/BR-01", "--depth", "2", "--relation", "derives-from", "--json"
        ).out
    )
    assert picture["edges"]
    assert {r for edge in picture["edges"] for r in edge["relations"]} == {"derives-from"}


# The tool about with parts, mentions and #^, and the descriptions of about, why and what-if

DESCRIPTIONS = {
    "about": (
        "Show a document, section or block with its details and all relationships in both "
        "directions, each as it stands in a document, for every relation. With depth, each "
        "direction follows the relationships over at most that many steps, as a tree, for each "
        "document also those of its sections and blocks, for a section or block only its own. "
        "mentions lists the links without a "
        "field name that start at it, mentioned_in those that point to it. For a section, "
        "heading is its heading; for a block, block_type_label and text are its block type and "
        "text. With * at the end of id, each document whose ID starts with the text before it. "
        "You judge what a relationship means."
    ),
    "why": (
        "Show as a tree what a document or part goes back to, over the reserved relations "
        "derives-from, resolves and quotes only. For a document, the trees of its sections and "
        "blocks follow in parts. Only written references count: no steps and no parts means that "
        "no reference with these relations is written. followed lists the relations with their "
        "field names. about shows all relationships. A step with cut_off stands at the depth "
        "limit and has further steps."
    ),
    "what-if": (
        "Show as a tree which documents and parts are affected if a document or part changes, "
        "over the reserved relations derives-from, resolves, constrained-by, informed-by, "
        "conflicts-with, quotes, supports and opposes only. The first level is affected directly, "
        "each further level only if the entry above it changes. For a document, the trees of its "
        "sections and blocks follow in parts. Only written references count: no steps and no "
        "parts means that no reference with these relations is written. followed lists the "
        "relations with their field names. about shows all relationships. A step with cut_off "
        "stands at the depth limit and has further steps."
    ),
}


def test_tool_description_of_path_names_note_without_path():
    from understander import mcp  # noqa: PLC0415 - the package of mcp imports slowly

    assert mcp.STANDARD["path"].description.endswith(
        ". Without a path, a note gives the id and depth with which about shows the other end, "
        "because about also follows the relationships of sections and blocks; if no tree of about "
        "reaches it, the note gives the id with which about shows all relationships."
    )


@pytest.mark.parametrize("name", DESCRIPTIONS)
def test_tool_descriptions_of_about_why_and_what_if_match_texts(name):
    from understander import mcp  # noqa: PLC0415 - the package of mcp imports slowly

    assert mcp.STANDARD[name].description == DESCRIPTIONS[name]
    [node] = [a for a in mcp.STANDARD[name].args if a.name == "id"]
    assert "for a block also #^ as in a link" in node.description


def test_tool_about_takes_block_with_caret_and_gives_its_details_and_mentions(household, run):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    result = call(household, "about", {"id": "Descale washing machine#^step-1"})
    expected = run(household, "about", "Descale washing machine#step-1", "--json").out
    assert texts(result) == [expected]
    data = json.loads(texts(call(household, "about", {"id": FILTER}))[0])
    assert [m["source"] for m in data["mentioned_in"]] == [
        "doc/instructions/Descale washing machine#step-1"
    ]
    missing = call(household, "about", {"id": "Descale washing machine#^step-9"})
    assert (missing.is_error, texts(missing)) == (
        True,
        ["Descale washing machine has no block with the ID 'step-9'."],
    )


def test_about_within_reached_document_shows_relationship_once_and_mentions_by_tag(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {claim: {abbreviation: clm, label: Claim}}\n"
        "relations:\n"
        "  relates-to: {field: relates to, meaning: Both belong together., both_directions: true}\n"
        "  refers-to: {field: refers to, meaning: Mentions it.}\n",
        encoding="utf-8",
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text(
        "---\ntags: [t]\n---\n# A\n\n## Goal\n\nSee [[#Goal]] and [[b]].\n\n"
        "- Point (relates to:: [[a#Goal]]) ^clm-2\n",
        encoding="utf-8",
    )
    (notes / "b.md").write_text(
        '---\nrefers to: "[[a]]"\n---\n# B\n\n- Mention of [[a#Goal]] ^clm-1\n', encoding="utf-8"
    )
    run(tmp_path, "read")
    lines = run(tmp_path, "about", "b", "--depth", "2").out.splitlines()
    # The relationship in both directions within a stands once, in writing direction
    assert lines[lines.index("  links to:") + 1 : lines.index("  linked from:")] == [
        "    └─ b 'refers to' a \"A\"",
        "       └─ a#clm-2 'relates to' a#goal",
    ]
    # A mention within a stands only under mentions; the link in the section without a block
    # ID belongs to the document
    lines = run(tmp_path, "about", "a").out.splitlines()
    assert lines[lines.index("  mentions:") :] == [
        "  mentions:",
        "    ├─ a mentions a#goal",
        "    └─ a mentions b",
        "  mentioned in:",
        "    └─ b#clm-1 mentions a#goal",
    ]
    # --tag applies to the target under mentions and to the source under mentioned in
    lines = run(tmp_path, "about", "a", "--tag", "t").out.splitlines()
    assert lines[lines.index("  mentions:") :] == [
        "  mentions:",
        "    └─ a mentions a#goal",
        "  mentioned in:",
        "    none",
    ]
    # A section is never the source of a mention, so the link from a points to it from outside
    assert run(tmp_path, "about", "a#goal").out.splitlines()[-5:] == [
        "  mentions:",
        "    none",
        "  mentioned in:",
        "    ├─ a mentions a#goal",
        "    └─ b#clm-1 mentions a#goal",
    ]
    # #^ names a block only, also where a section has the ID
    result = run(tmp_path, "about", "a#^goal")
    assert (result.code, result.err) == (2, "a has no block with the ID 'goal'.\n")
