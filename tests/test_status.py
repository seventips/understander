"""status, the conflicts, replaced documents and cycles of the reserved relations."""

import json
import re

import pytest

from tests.conftest import DOCUMENTATION, EXPECTED, request_id
from tests.test_reports import HOUSEHOLD, copy_and_read

STATUS = json.loads((EXPECTED / "status.json").read_text(encoding="utf-8"))
TOPICS = ["conflicts", "replaced", "cycles"]
# The topics of specsgraph that status does not show
DROPPED = ["unresolved", "resolved", "stale", "isolated", "coverage"]

CONFIG = """\
iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}
document_types:
  goal: {label: Goal, path: goals}
  need: {label: Need, path: needs}
  spec: {label: Spec, path: specs}
block_types:
  claim: {abbreviation: clm, label: Claim}
relations:
"""
# The reserved relations with field names; status reads only them and their combinations
RELATIONS = {
    "derives-from": "  derives-from:\n    field: needs\n    allowed:\n"
    "      - {from: [need], to: [goal]}\n",
    "resolves": (
        "  resolves:\n    field: solves\n    allowed:\n      - {from: [spec], to: [need]}\n"
    ),
    "conflicts-with": "  conflicts-with: {field: excludes}\n",
    "supersedes": "  supersedes: {field: replaces}\n",
}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return copy_and_read(DOCUMENTATION, tmp_path_factory.mktemp("demo") / "documentation")


@pytest.fixture(scope="module")
def household(tmp_path_factory):
    return copy_and_read(HOUSEHOLD, tmp_path_factory.mktemp("household") / "documentation")


@pytest.fixture
def project(tmp_path, run):
    """A project with the given relations and documents, after read."""

    def write(documents: dict[str, str], relations: str | None = None, config: str = CONFIG):
        text = config + (relations if relations is not None else "".join(RELATIONS.values()))
        (tmp_path / "understander.yml").write_text(text, encoding="utf-8")
        for name, content in documents.items():
            path = tmp_path / f"{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        assert run(tmp_path, "read").code == 0
        return tmp_path

    return write


def front(**fields: str | list[str]) -> str:
    """Front matter with links to the given documents."""
    lines = []
    for name, targets in fields.items():
        values = [targets] if isinstance(targets, str) else targets
        lines.append(f"{name}:\n" + "".join(f'  - "[[{t}]]"\n' for t in values))
    return "---\n" + "".join(lines) + "---\n"


def status_json(run, root, *args: str) -> dict:
    result = run(root, "status", *args, "--json")
    assert (result.code, result.err) == (0, "")
    return json.loads(result.out)


# Reference data under testsuite/examples/requirements/expected/


@pytest.mark.parametrize("case", STATUS, ids=lambda c: request_id(c["request"]))
def test_status_json_matches_reference(demo, run, case):
    request = case["request"]
    args = [a for t in request.get("show", []) for a in ("--show", t)]
    args += [a for t in request.get("tag", []) for a in ("--tag", t)]
    assert status_json(run, demo, *args) == case["result"]


# Replaced documents in the demo project


def test_status_shows_replaced_document_with_successor(demo, run):
    out = run(demo, "status", "--show", "replaced").out
    assert (
        "| A11Y/FR-03 | Functional requirement | Picture puzzle with audio alternative "
        "| A11Y/FR-04 |"
    ) in out


# The summary and the tables in a terminal


def test_status_in_terminal_prints_summary_of_three_lines(demo, run, monkeypatch):
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    assert run(demo, "status").out.splitlines() == [
        "Summary",
        "conflicts: 1, resolved by a solution 0, resolved by replacement 0, open 1",
        "replaced documents: 1",
        "cycles: 0",
    ]


def test_status_in_terminal_prints_each_table_with_its_header(demo, run, monkeypatch):
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    result = run(demo, "status", "--show", ",".join(TOPICS))
    assert (result.code, result.err) == (0, "")
    lines = result.out.splitlines()
    # In a terminal the line of dashes follows the header of each table
    headers = [
        re.split(r" {2,}", lines[i - 1])
        for i, line in enumerate(lines)
        if line.startswith("-") and set(line) <= {"-", " "}
    ]
    assert headers == [
        ["documents", "state", "details"],
        ["id", "type", "title", "replaced by"],
    ]


# --show


def test_show_takes_topics_with_spaces_commas_and_repeated_in_order_of_topics(demo, run):
    data = status_json(run, demo, "--show", "cycles", "replaced,cycles", "--show", "conflicts")
    assert list(data) == ["summary", "conflicts", "replaced", "cycles"]


@pytest.mark.parametrize("topic", ["open", *DROPPED])
def test_show_with_unknown_or_dropped_topic_ends_with_2_and_names_topics(demo, run, topic):
    result = run(demo, "status", "--show", f"replaced,{topic}")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        f"'{topic}' is no topic of `status`. The topics are: conflicts, replaced, cycles.\n"
    )


# Conflicts


@pytest.fixture
def conflicts(project):
    return project(
        {
            "needs/n1": front(excludes="needs/n2") + "# N1\n",
            "needs/n2": "# N2\n\n## Detail\n",
            "needs/n3": front(excludes="needs/n4") + "# N3\n",
            "needs/n4": "# N4\n",
            "needs/n5": front(excludes="needs/n6") + "# N5\n",
            "needs/n6": front(excludes="needs/n5") + "# N6\n",
            "needs/n7": front(replaces="needs/n5", excludes="needs/n6") + "# N7\n",
            "needs/n8": front(excludes="needs/n9")
            + "# N8\n\n- Inner (excludes:: [[#^clm-2]]) ^clm-1\n"
            "- Other ^clm-2\n",
            "needs/n9": "# N9\n",
            # A solution of a part solves its document
            "specs/s1": front(solves=["needs/n1", "needs/n2#Detail"]) + "# S1\n",
            "specs/s2": "# S2\n\n- First (solves:: [[needs/n3]]) ^clm-1\n"
            "- Second (solves:: [[needs/n4]]) ^clm-2\n",
            # A solution of one document of a conflict leaves the conflict open
            "specs/s3": front(solves="needs/n8") + "# S3\n",
        }
    )


def test_conflicts_resolved_by_solution_by_replacement_and_open(conflicts, run):
    data = status_json(run, conflicts, "--show", "conflicts")
    found = [(c["documents"], c["state"], c["resolved_by"]) for c in data["conflicts"]]
    assert found == [
        (["doc/needs/n1", "doc/needs/n2"], "resolved_by_solution", ["doc/specs/s1"]),
        (["doc/needs/n3", "doc/needs/n4"], "resolved_by_solution", ["doc/specs/s2"]),
        (["doc/needs/n5", "doc/needs/n6"], "resolved_by_replacement", []),
        (["doc/needs/n6", "doc/needs/n7"], "open", []),
        (["doc/needs/n8", "doc/needs/n9"], "open", []),
    ]
    replaced = data["conflicts"][2]
    assert (replaced["replaced"], replaced["replaced_by"], replaced["continued_in"]) == (
        ["doc/needs/n5"],
        ["doc/needs/n7"],
        ["doc/needs/n7"],
    )
    assert data["summary"]["conflicts"] == {
        "all": 5,
        "resolved_by_solution": 2,
        "resolved_by_replacement": 1,
        "open": 2,
    }


def test_conflicts_in_text_name_solution_and_successor(conflicts, run):
    out = run(conflicts, "status", "--show", "conflicts").out
    assert "conflicts: 5, resolved by a solution 2, resolved by replacement 1, open 2" in out.split(
        "\n"
    )
    # The text names documents by their names
    assert (
        "| n5, n6 | resolved by replacement | n5 replaced by n7; the conflict continues in n7 |"
    ) in out
    assert "| n1, n2 | resolved by a solution | s1 |" in out


def test_conflicts_with_tag_count_when_one_document_has_it(project, run):
    root = project(
        {
            "needs/n1": front(excludes="needs/n2") + "# N1\n",
            "needs/n2": "---\ntags: [web]\n---\n# N2\n",
            "needs/n3": front(excludes="needs/n4") + "# N3\n",
            "needs/n4": "# N4\n",
            "needs/n5": '---\ntags: [web]\nexcludes: "[[needs/n6]]"\n---\n# N5\n',
            "needs/n6": "# N6\n",
        }
    )
    data = status_json(run, root, "--show", "conflicts", "--tag", "web")
    assert [c["documents"] for c in data["conflicts"]] == [
        ["doc/needs/n1", "doc/needs/n2"],
        ["doc/needs/n5", "doc/needs/n6"],
    ]


def test_conflict_of_two_replaced_documents_names_successors_of_both(project, run):
    root = project(
        {
            "needs/n1": front(excludes="needs/n2") + "# N1\n",
            "needs/n2": "# N2\n",
            "needs/n3": front(replaces="needs/n1", excludes="needs/n2") + "# N3\n",
            "needs/n4": front(replaces="needs/n2", excludes="needs/n1") + "# N4\n",
        }
    )
    first = status_json(run, root, "--show", "conflicts")["conflicts"][0]
    assert first == {
        "documents": ["doc/needs/n1", "doc/needs/n2"],
        "state": "resolved_by_replacement",
        "resolved_by": [],
        "replaced": ["doc/needs/n1", "doc/needs/n2"],
        "replaced_by": ["doc/needs/n3", "doc/needs/n4"],
        "continued_in": ["doc/needs/n3", "doc/needs/n4"],
    }


def test_nodes_sort_by_short_form_in_json_and_by_name_in_text(project, run):
    # In the short form the space of "a b" sorts before the ! of "a!b", in the IRI %20 after it
    ab, a_b = "doc/needs/a b", "doc/needs/a!b"
    root = project(
        {
            "needs/a b": front(needs="needs/a!b", excludes="needs/a!b", replaces="needs/old")
            + "# AB\n",
            "needs/a!b": front(needs="needs/a b", excludes="needs/z", replaces="needs/old")
            + "# A!B\n",
            "needs/old": front(excludes="needs/y") + "# Old\n",
            "needs/y": "# Y\n",
            "needs/z": "# Z\n",
            "specs/s": front(solves="needs/old") + "# S\n",
        }
    )
    data = status_json(run, root, "--show", "conflicts,replaced,cycles")
    assert [c["documents"] for c in data["conflicts"]] == [
        [ab, a_b],
        [a_b, "doc/needs/z"],
        ["doc/needs/old", "doc/needs/y"],
    ]
    assert data["conflicts"][2]["replaced_by"] == [ab, a_b]
    assert data["replaced"][0]["replaced_by"] == [ab, a_b]
    assert [s["source"] for s in data["cycles"][0]["steps"]] == [ab, a_b]
    out = run(root, "status", "--show", "conflicts,replaced").out.split("\n")
    assert "| old, y | resolved by replacement | old replaced by a b, a!b |" in out
    assert "| old | Need | Old | a b, a!b |" in out


def test_text_sorts_conflicts_by_names_where_short_forms_sort_otherwise(project, run):
    # doc/needs/b sorts before doc/specs/a by short form, a before b by name
    root = project(
        {
            "needs/b": front(excludes="needs/c") + "# B\n",
            "needs/c": "# C\n",
            "specs/a": front(excludes="specs/d") + "# A\n",
            "specs/d": "# D\n",
        }
    )
    data = status_json(run, root, "--show", "conflicts")
    assert [c["documents"] for c in data["conflicts"]] == [
        ["doc/needs/b", "doc/needs/c"],
        ["doc/specs/a", "doc/specs/d"],
    ]
    out = run(root, "status", "--show", "conflicts").out.split("\n")
    rows = [line.split(" | ")[0] for line in out if line.startswith("| ") and "," in line]
    assert rows == ["| a, d", "| b, c"]


# Replaced documents


def test_replaced_document_that_replaces_part_counts_once_with_its_successor(project, run):
    # s is replaced and replaces a part of t, which u replaces
    root = project(
        {
            "needs/t": "# T\n\n## Step\n",
            "needs/u": front(replaces="needs/t") + "# U\n",
            "needs/s": front(replaces="needs/t#Step") + "# S\n",
            "needs/r": front(replaces="needs/s") + "# R\n",
        }
    )
    data = status_json(run, root, "--show", "replaced")
    assert [(d["id"], d["replaced_by"]) for d in data["replaced"]] == [
        ("doc/needs/s", ["doc/needs/r"]),
        ("doc/needs/t", ["doc/needs/u"]),
    ]


def test_relation_that_replaces_on_part_replaces_no_document(project, run):
    root = project(
        {
            "needs/kept": "# Kept\n\n## Step\n",
            "needs/other": front(replaces="needs/kept#Step") + "# Other\n",
            "specs/s": front(solves="needs/kept") + "# S\n",
        }
    )
    data = status_json(run, root, "--show", "replaced")
    assert (data["summary"]["replaced"], data["replaced"]) == (0, [])


# Missing relations


def test_without_relations_lines_name_the_missing_relation(project, run):
    root = project({"goals/g": "# G\n"}, RELATIONS["conflicts-with"])
    out = run(root, "status", "--show", "cycles").out.split("\n")
    # Each missing relation is named once, in the first line that depends on it
    assert out == [
        "## Summary",
        "",
        (
            "conflicts: 0, open 0. No conflict counts as resolved here, because understander.yml "
            "has neither the relation resolves nor supersedes."
        ),
        "cycles: understander.yml has no relation derives-from.",
        "",
        "## Cycles",
        "",
        "Chains of 'derives-from' that lead back to where they start.",
        "",
        "understander.yml has no relation derives-from.",
        "",
    ]
    data = status_json(run, root, "--show", "cycles")
    assert data["summary"] == {
        "conflicts": {
            "all": 0,
            "resolved_by_solution": None,
            "resolved_by_replacement": None,
            "open": 0,
        },
        "replaced": None,
        "cycles": None,
        "unused": [
            "derives-from",
            "resolves",
            "constrained-by",
            "informed-by",
            "supersedes",
            "quotes",
            "supports",
            "opposes",
        ],
    }
    assert data["cycles"] is None


# Household without resolves


def test_household_without_resolves_names_it_in_line_of_conflicts_and_ends_with_0(household, run):
    result = run(household, "status")
    # The note stands at the end of the first line that depends on it
    assert (result.code, result.out.split("\n")) == (
        0,
        [
            "## Summary",
            "",
            (
                "conflicts: 1, resolved by replacement 1, open 0. A conflict counts as resolved "
                "here only by replacement, because understander.yml has no relation resolves."
            ),
            "replaced documents: 1",
            "cycles: 0",
            "",
        ],
    )


@pytest.mark.parametrize(
    ("missing", "line"),
    [
        (
            "resolves",
            (
                "conflicts: 1, resolved by replacement 1, open 0. A conflict counts as resolved "
                "here only by replacement, because understander.yml has no relation resolves."
            ),
        ),
        (
            "supersedes",
            (
                "conflicts: 1, resolved by a solution 0, open 1. A conflict counts as resolved "
                "here only by a solution, because understander.yml has no relation supersedes."
            ),
        ),
    ],
)
def test_line_of_conflicts_says_how_conflict_counts_as_resolved_without_one_relation(
    project, run, missing, line
):
    relations = "".join(text for key, text in RELATIONS.items() if key != missing)
    root = project(
        {
            "needs/a": front(excludes="needs/b") + "# A\n",
            "needs/b": "# B\n",
            "needs/c": front(replaces="needs/b") + "# C\n",
        },
        relations,
    )
    out = run(root, "status").out.split("\n")
    # A line that depends on the missing relation as a whole is left out
    rest = ["cycles: 0"] if missing == "supersedes" else ["replaced documents: 1", "cycles: 0"]
    assert out == ["## Summary", "", line, *rest, ""]


# The sections of status in the household


def test_household_names_missing_resolves_once_and_explains_cycles(household, run):
    out = run(household, "status", "--show", ",".join(TOPICS)).out
    assert out.count("has no relation resolves") == 1
    sections = out.split("\n\n")
    cycles = sections.index("## Cycles")
    assert sections[cycles + 1] == "Chains of 'based on' that lead back to where they start."


# Cycles


def test_cycles_of_relation_without_acyclic(project, run):
    root = project(
        {
            "needs/a": front(needs="needs/b") + "# A\n",
            "needs/b": front(needs="needs/c") + "# B\n",
            "needs/c": front(needs=["needs/a", "needs/c"]) + "# C\n",
            "needs/d": "---\ntags: [web]\n---\n" + "# D\n\n- Step (needs:: [[needs/a]]) ^clm-1\n",
        }
    )
    out = run(root, "status", "--show", "cycles").out.split("\n")
    assert "cycles: 2" in out
    assert out[-3:] == [
        "a 'needs' b 'needs' c 'needs' a",
        "c 'needs' c",
        "",
    ]
    cycle = status_json(run, root, "--show", "cycles")["cycles"][1]
    assert cycle == {
        "steps": [{"source": "doc/needs/c", "relation": "derives-from", "target": "doc/needs/c"}]
    }
    assert status_json(run, root, "--tag", "web")["summary"]["cycles"] == 0


def test_cycle_through_part_follows_nodes_as_written(project, run):
    root = project(
        {
            "needs/a": "# A\n\n- Step (needs:: [[needs/b]]) ^clm-1\n",
            "needs/b": front(needs="needs/a#^clm-1") + "# B\n",
        }
    )
    cycles = status_json(run, root, "--show", "cycles")["cycles"]
    assert [[s["source"] for s in c["steps"]] for c in cycles] == [
        ["doc/needs/a#clm-1", "doc/needs/b"]
    ]


# MCP


def test_tool_status_returns_json_of_command(demo, run):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    result = call(demo, "status", {"show": ["replaced", "cycles"], "tag": ["release-1"]})
    expected = run(demo, "status", "--show", "replaced,cycles", "--tag", "release-1", "--json")
    assert texts(result) == [expected.out]
    # The tool takes only the three topics
    error = call(demo, "status", {"show": ["stale"]})
    message = "'stale' is no topic of `status`. The topics are: conflicts, replaced, cycles."
    assert (error.is_error, texts(error)) == (True, [message])


def test_text_shows_each_topic_as_section_in_order(demo, run):
    out = run(demo, "status", "--show", ",".join(reversed(TOPICS))).out.split("\n")
    titles = [line for line in out if line.startswith("## ")]
    assert titles == ["## Summary", "## Conflicts", "## Replaced documents", "## Cycles"]
    assert "| A11Y/NFR-01, A11Y/NFR-02 | open |  |" in out
    cycles = out.index("## Cycles")
    assert out[cycles + 2 : cycles + 5] == [
        "Chains of 'exists because of' that lead back to where they start.",
        "",
        "No results.",
    ]


def test_text_sections_name_missing_relations(project, run):
    root = project({"goals/g": "# G\n"}, RELATIONS["resolves"])
    out = run(root, "status", "--show", ",".join(TOPICS)).out.split("\n\n")
    # A line that depends on a relation named before is left out
    assert out[1].split("\n") == [
        "conflicts: understander.yml has no relation conflicts-with.",
        "replaced documents: understander.yml has no relation supersedes.",
        "cycles: understander.yml has no relation derives-from.",
    ]
    # The sentence under the heading names the field name, without the relation its key
    assert out[2:] == [
        "## Conflicts",
        "Pairs of documents that 'conflicts-with' connects, with their state.",
        "understander.yml has no relation conflicts-with.",
        "## Replaced documents",
        "Documents that another document refers to with 'supersedes', with these successors.",
        "understander.yml has no relation supersedes.",
        "## Cycles",
        "Chains of 'derives-from' that lead back to where they start.",
        "understander.yml has no relation derives-from.\n",
    ]
    # In JSON a value that depends on a missing relation is null
    assert status_json(run, root)["summary"]["conflicts"] is None


def test_text_of_conflict_names_replaced_sides_by_name_below_paragraph(project, run):
    # doc/needs/b sorts before doc/specs/a by short form, a before b by name
    root = project(
        {
            "needs/b": front(excludes="specs/a") + "# B\n",
            "specs/a": "# A\n",
            "needs/x": front(replaces="needs/b") + "# X\n",
            "specs/y": front(replaces="specs/a") + "# Y\n",
        }
    )
    lines = run(root, "status", "--show", "conflicts").out.splitlines()
    assert lines[lines.index("## Conflicts") :] == [
        "## Conflicts",
        "",
        "Pairs of documents that 'excludes' connects, with their state.",
        "",
        "| documents | state | details |",
        "|---|---|---|",
        "| a, b | resolved by replacement | a replaced by y; b replaced by x |",
    ]
