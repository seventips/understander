"""Options of why and what-if, and path."""

import json
import shutil
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from tests.conftest import DOCUMENTATION, EXPECTED, TESTSUITE, request_id
from understander import core, query_process, views, visualize
from understander.cli import main, state

TREES = json.loads((EXPECTED / "trees.json").read_text(encoding="utf-8"))
PATHS = json.loads((EXPECTED / "path.json").read_text(encoding="utf-8"))
HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"
WASHING = "doc/logs/2026-03-14 Washing machine descaled"
FILTER = "doc/instructions/Clean lint filter"
DECISION = "doc/decisions/Buy new washing machine"


def copy_and_read(source, target):
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("local"))
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(target)
        assert main(["read"]) == 0
    return target


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return copy_and_read(DOCUMENTATION, tmp_path_factory.mktemp("demo") / "documentation")


@pytest.fixture(scope="module")
def household(tmp_path_factory):
    return copy_and_read(HOUSEHOLD, tmp_path_factory.mktemp("household") / "documentation")


def tree_options(request: dict) -> list[str]:
    args = ["--depth", str(request["depth"])] if "depth" in request else []
    for value in request.get("tag", []):
        args += ["--tag", value]
    return args


# Reference data under testsuite/examples/requirements/expected/

LEVELS = "From the second level on, an entry is affected if the entry above it changes."


@pytest.mark.parametrize("case", TREES, ids=lambda c: f"{c['command']} {request_id(c['request'])}")
def test_tree_with_options_matches_reference(demo, run, case):
    request = case["request"]
    result = run(demo, case["command"], request["id"], *tree_options(request), "--json")
    assert result.code == 0
    assert json.loads(result.out) == case["result"]


@pytest.mark.parametrize("case", PATHS, ids=lambda c: request_id(c["request"]))
def test_path_json_matches_reference(demo, run, case):
    request = case["request"]
    args = [request["from"], request["to"], *tree_options(request)]
    result = run(demo, "path", *args, "--json")
    assert result.code == 0
    assert json.loads(result.out) == case["result"]
    # Without a path, the hint gives the call that shows all relationships of FROM: in the
    # demo project no tree of about connects two documents with id that path does not
    hint = "" if case["result"] else f"\nAll relationships:\n  understander about {args[0]}\n"
    assert result.err == hint


# Options of why and what-if


def test_why_with_depth_1_notes_node_with_further_steps(demo, run):
    assert run(demo, "why", "A11Y/FR-04", "--depth", "1").out.splitlines() == [
        "A11Y/FR-04",
        "└─ A11Y/FR-04 'exists because of' A11Y/SR-01 (cut off at depth 1)",
    ]


def test_what_if_follows_conflict_against_writing_direction_without_step_back(demo, run):
    # A11Y/NFR-02 states the conflict with A11Y/NFR-01; what-if of A11Y/NFR-02 follows it backwards
    lines = run(demo, "what-if", "A11Y/NFR-02").out.splitlines()
    assert "└─ A11Y/NFR-02 'in conflict with' A11Y/NFR-01" in lines
    lines = run(demo, "what-if", "A11Y/NFR-01").out.splitlines()
    conflicts = [line for line in lines if "'in conflict with'" in line]
    assert conflicts == ["└─ A11Y/NFR-02 'in conflict with' A11Y/NFR-01"]


def test_tree_with_tag_of_other_document_shows_only_argument_and_note(demo, project, run):
    result = run(demo, "why", "A11Y/FR-04", "--tag", "release-1,release-2")
    assert (result.code, result.out) == (0, "A11Y/FR-04\n")
    assert result.err == "A11Y/FR-04 has none of the tags release-1, release-2.\n"
    data = json.loads(run(demo, "what-if", "A11Y/FR-04", "--tag", "release-1", "--json").out)
    assert (data["id"], data["steps"], data["parts"]) == ("A11Y/FR-04", [], [])
    # In English the plural comes from the code, not from a catalog
    run(project, "read")
    result = run(project, "why", "A11Y/FR-04", "--tag", "release-1", "--tag", "release-2")
    assert (result.code, result.out) == (0, "A11Y/FR-04\n")
    assert result.err == "A11Y/FR-04 has none of the tags release-1, release-2.\n"


def test_tree_with_tag_shows_only_nodes_with_tag(demo, run):
    data = json.loads(run(demo, "what-if", "A11Y/BR-01", "--tag", "x,release-1", "--json").out)
    stack = list(data["steps"])
    shown = set()
    while stack:
        step = stack.pop()
        shown.add(step["source"].split("#")[0])
        stack.extend(step["steps"])
    tagged = {d["id"] for d in json.loads(run(demo, "list", "--tag", "release-1", "--json").out)}
    assert shown
    assert shown <= tagged
    every = json.loads(run(demo, "what-if", "A11Y/BR-01", "--json").out)
    assert len(json.dumps(every["steps"])) > len(json.dumps(data["steps"]))


WRONG_OPTIONS = [
    (["--depth", "0"], "'0' is not a whole number of 1 or more"),
    (["--depth", "-1"], "'-1' is not a whole number of 1 or more"),
    (["--depth", "x"], "'x' is not a whole number of 1 or more"),
    # why and what-if follow only their reserved relations
    (["--relation", "derives-from"], "--relation"),
    (["--all-relations"], "--all-relations"),
]


@pytest.mark.parametrize(
    "case", [(c, a, m) for c in ("why", "what-if") for a, m in WRONG_OPTIONS], ids=str
)
def test_wrong_options_end_with_2(demo, run, capsys, case):
    command, args, message = case
    with pytest.raises(SystemExit) as info:
        run(demo, command, "A11Y/FR-01", *args)
    assert info.value.code == 2
    assert message in capsys.readouterr().err


def test_depth_limits_levels_and_does_not_hide_steps_of_node_found_again_higher_up(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "relations: {derives-from: {field: needs}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    for name, needs in (("a", ["b", "c"]), ("b", ["c"]), ("c", ["d"]), ("d", [])):
        front = "".join(f'  - "[[notes/{n}]]"\n' for n in needs)
        text = f"---\nneeds:\n{front}---\n# {name}\n" if needs else f"# {name}\n"
        (tmp_path / "notes" / f"{name}.md").write_text(text, encoding="utf-8")
    run(tmp_path, "read")
    # c is first reached under b at the limit, without steps; under a it shows its step to d
    assert run(tmp_path, "why", "doc/notes/a", "--depth", "2").out.splitlines() == [
        "a",
        "├─ a 'needs' b",
        "│  └─ b 'needs' c (cut off at depth 2)",
        "└─ a 'needs' c",
        "   └─ c 'needs' d",
    ]
    # With depth 3, d is the third level under b and c
    assert run(tmp_path, "why", "doc/notes/a", "--depth", "3").out.splitlines() == [
        "a",
        "├─ a 'needs' b",
        "│  └─ b 'needs' c",
        "│     └─ c 'needs' d",
        "└─ a 'needs' c (see above)",
    ]


# Depth 20 without --depth and the note where the tree is cut off

NEEDS_CONFIG = (
    "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
    "document_types: {note: {label: Note, path: notes}}\n"
    "relations: {derives-from: {field: needs}, resolves: {field: solves}, "
    "informed-by: {field: informed by}}\n"
)


def needs(*names: str) -> str:
    return "needs:\n" + "".join(f'  - "[[notes/{n}]]"\n' for n in names)


def notes_with(root: Path, **front: str) -> Path:
    """Project with a note per keyword; the value is its front matter, empty for none."""
    (root / "understander.yml").write_text(NEEDS_CONFIG, encoding="utf-8")
    (root / "notes").mkdir()
    for name, text in front.items():
        head = f"---\n{text}---\n" if text else ""
        (root / "notes" / f"{name}.md").write_text(f"{head}# {name}\n", encoding="utf-8")
    return root


def test_why_and_what_if_without_depth_show_20_steps_and_note_where_cut_off(tmp_path, run):
    # 22 notes, each needs the next one
    names = [f"n{i:02}" for i in range(1, 23)]
    front = {a: needs(b) for a, b in pairwise(names)} | {names[-1]: ""}
    root = notes_with(tmp_path, **front)
    run(root, "read")
    why = run(root, "why", "doc/notes/n01").out.splitlines()
    assert len(why) == 1 + 20
    assert why[-1] == " " * 57 + "└─ n20 'needs' n21 (cut off at depth 20)"
    assert "cut off" not in "\n".join(why[:-1])
    *what_if, blank, levels = run(root, "what-if", "doc/notes/n22").out.splitlines()
    assert what_if[-1] == " " * 57 + "└─ n02 (cut off at depth 20) 'needs' n03"
    assert (blank, levels.startswith("From the second level on")) == ("", True)
    deeper = run(root, "why", "doc/notes/n01", "--depth", "21").out.splitlines()
    assert deeper[-1] == " " * 60 + "└─ n21 'needs' n22"
    data = json.loads(run(root, "why", "doc/notes/n01", "--json").out)
    flags, steps = [], data["steps"]
    while steps:
        flags.append(steps[0]["cut_off"])
        steps = steps[0]["steps"]
    assert flags == [False] * 19 + [True]
    picture = json.loads(run(root, "visualize", "--why", "doc/notes/n01", "--json").out)
    assert picture["documents"] == [f"doc/notes/{n}" for n in names[:21]]
    assert picture["cut_off"] == ["doc/notes/n21"]


def test_why_and_what_if_with_depth_note_only_nodes_with_further_steps(project, run):
    run(project, "read")
    why = ["why", "A11Y/FR-04", "--depth", "1"]
    assert run(project, *why).out.splitlines() == [
        "A11Y/FR-04",
        "└─ A11Y/FR-04 'exists because of' A11Y/SR-01 (cut off at depth 1)",
    ]
    steps = json.loads(run(project, *why, "--json").out)["steps"]
    assert [(s["target"], s["cut_off"]) for s in steps] == [("A11Y/SR-01", True)]
    assert list(steps[0]) == [
        "source",
        "relation",
        "target",
        "replaced_by",
        "see_above",
        "cut_off",
        "steps",
    ]
    what_if = run(project, "what-if", "A11Y/BR-01", "--depth", "1")
    assert what_if.out.splitlines()[1:] == [
        "├─ A11Y/SR-01 (cut off at depth 1) 'exists because of' A11Y/BR-01",
        "├─ A11Y/SR-02 (cut off at depth 1) 'exists because of' A11Y/BR-01",
        "└─ A11Y/SR-03 'exists because of' A11Y/BR-01",
    ]


def test_step_with_see_above_at_depth_limit_has_no_note(tmp_path, run):
    root = notes_with(tmp_path, a=needs("b", "c"), b=needs("x"), c=needs("b"), x="")
    run(root, "read")
    assert run(root, "why", "doc/notes/a", "--depth", "2").out.splitlines() == [
        "a",
        "├─ a 'needs' b",
        "│  └─ b 'needs' x",
        "└─ a 'needs' c",
        "   └─ c 'needs' b (see above)",
    ]
    steps = json.loads(run(root, "why", "doc/notes/a", "--depth", "2", "--json").out)["steps"]
    assert steps[1]["steps"][0]["see_above"] is True
    assert steps[1]["steps"][0]["cut_off"] is False


def test_note_counts_only_steps_that_tag_and_relation_allow(tmp_path, run):
    tag = "tags: [t]\n"
    root = notes_with(
        tmp_path,
        a=tag + needs("b"),
        b=tag + needs("c"),
        c="",
        e=tag + needs("f"),
        f=tag + 'informed by: "[[notes/g]]"\n',
        g=tag,
    )
    run(root, "read")
    cut = "└─ a 'needs' b (cut off at depth 1)"
    assert run(root, "why", "doc/notes/a", "--depth", "1").out.splitlines()[1] == cut
    tagged = run(root, "why", "doc/notes/a", "--depth", "1", "--tag", "t").out.splitlines()
    assert tagged[1] == "└─ a 'needs' b"
    # why does not follow informed-by, about follows each relation
    assert run(root, "why", "doc/notes/e", "--depth", "1").out.splitlines()[1] == ("└─ e 'needs' f")
    about = run(root, "about", "doc/notes/e", "--depth", "1").out
    assert "f (cut off" not in about
    about = run(root, "about", "doc/notes/e", "--depth", "2").out.splitlines()
    assert "       └─ f 'informed by' g" in about


def test_node_with_cut_off_tree_shows_its_steps_again_on_smaller_level(project, run):
    run(project, "read")
    lines = run(project, "about", "A11Y/SPEC-02", "--depth", "3").out.splitlines()
    outgoing = lines[lines.index("  links to:") + 1 : lines.index("  linked from:")]
    # A11Y/FR-01 is cut off below on level 2, so it shows its steps again on level 1, and so
    # does A11Y/SR-01, cut off below on level 3, on level 2. A reached document also leads on
    # from its parts, and a part stands without title
    assert outgoing == [
        (
            "    ├─ A11Y/SPEC-02 'constrained by' A11Y/ADR-01 \"Native HTML form elements in the "
            'registration"'
        ),
        (
            "    │  ├─ A11Y/ADR-01 'exists because of' A11Y/FR-01 \"Registration form for screen "
            'readers"'
        ),
        "    │  │  ├─ A11Y/FR-01#quo-1 'cites' accessibility-concept#def-screen-reader",
        (
            "    │  │  ├─ A11Y/FR-01 'exists because of' A11Y/SR-01 \"Complete the registration "
            'with a screen reader" (cut off at depth 3)'
        ),
        "    │  │  ├─ A11Y/FR-01 'implements' A11Y/SR-01#ac-1",
        "    │  │  ├─ A11Y/FR-01 'implements' A11Y/SR-01#ac-2",
        "    │  │  └─ A11Y/FR-01 'implements' A11Y/SR-01#ac-3 (cut off at depth 3)",
        (
            "    │  └─ A11Y/ADR-01 'exists because of' A11Y/FR-02 \"Operate the registration fully "
            'with the keyboard"'
        ),
        (
            "    │     ├─ A11Y/FR-02 'exists because of' A11Y/SR-02 \"Operate the registration "
            'with the keyboard only" (cut off at depth 3)'
        ),
        "    │     ├─ A11Y/FR-02 'implements' A11Y/SR-02#ac-1",
        "    │     └─ A11Y/FR-02 'implements' A11Y/SR-02#ac-2",
        (
            "    └─ A11Y/SPEC-02 'describes solution for' A11Y/FR-01 \"Registration form for "
            'screen readers"'
        ),
        "       ├─ A11Y/FR-01#quo-1 'cites' accessibility-concept#def-screen-reader",
        (
            "       ├─ A11Y/FR-01 'exists because of' A11Y/SR-01 \"Complete the registration with "
            'a screen reader"'
        ),
        "       │  ├─ A11Y/SR-01#ac-3 'applies if' A11Y/SR-01#ac-2",
        (
            "       │  ├─ A11Y/SR-01 'exists because of' A11Y/BR-01 \"Make products accessible to "
            'people with disabilities" (cut off at depth 3)'
        ),
        "       │  └─ A11Y/SR-01#clm-1 'exists because of' accessibility-concept#clm-1",
        # A11Y/SR-01#ac-1 has no steps under A11Y/ADR-01, so it does not count as shown above
        "       ├─ A11Y/FR-01 'implements' A11Y/SR-01#ac-1",
        "       ├─ A11Y/FR-01 'implements' A11Y/SR-01#ac-2",
        "       └─ A11Y/FR-01 'implements' A11Y/SR-01#ac-3",
        "          └─ A11Y/SR-01#ac-3 'applies if' A11Y/SR-01#ac-2",
    ]


def test_see_above_on_cut_off_tree_counts_as_cut_off(tmp_path, run):
    # y shows its steps under b on level 3, where c is cut off. Under x on level 3, y has see
    # above; the tree below x is cut off through it, so x shows its steps again on level 1
    root = notes_with(
        tmp_path,
        r=needs("a", "x"),
        a=needs("b", "x"),
        b=needs("y"),
        x=needs("y"),
        y=needs("c"),
        c=needs("g"),
        g="",
    )
    run(root, "read")
    assert run(root, "why", "doc/notes/r", "--depth", "4").out.splitlines() == [
        "r",
        "├─ r 'needs' a",
        "│  ├─ a 'needs' b",
        "│  │  └─ b 'needs' y",
        "│  │     └─ y 'needs' c (cut off at depth 4)",
        "│  └─ a 'needs' x",
        "│     └─ x 'needs' y (see above)",
        "└─ r 'needs' x",
        "   └─ x 'needs' y",
        "      └─ y 'needs' c",
        "         └─ c 'needs' g",
    ]


def test_cut_off_tree_two_levels_below_node_shows_its_steps_again(tmp_path, run):
    # z is cut off under y, which x shows with its steps; x comes again on level 1
    root = notes_with(
        tmp_path, r=needs("a", "x"), a=needs("x"), x=needs("y"), y=needs("z"), z=needs("w"), w=""
    )
    run(root, "read")
    assert run(root, "why", "doc/notes/r", "--depth", "4").out.splitlines() == [
        "r",
        "├─ r 'needs' a",
        "│  └─ a 'needs' x",
        "│     └─ x 'needs' y",
        "│        └─ y 'needs' z (cut off at depth 4)",
        "└─ r 'needs' x",
        "   └─ x 'needs' y",
        "      └─ y 'needs' z",
        "         └─ z 'needs' w",
    ]


def test_cycle_below_node_without_cut_off_tree_ends_with_see_above(tmp_path, run):
    # y and z need each other below x. g is cut off under c, so the tree below x is searched for a
    # cut when x comes again on level 1; the search ends although it runs in a circle
    root = notes_with(
        tmp_path,
        r=needs("a", "c", "x"),
        a=needs("x"),
        x=needs("y"),
        y=needs("z"),
        z=needs("y"),
        c=needs("d"),
        d=needs("e"),
        e=needs("f"),
        f=needs("g"),
        g=needs("h"),
        h="",
    )
    run(root, "read")
    assert run(root, "why", "doc/notes/r", "--depth", "5").out.splitlines() == [
        "r",
        "├─ r 'needs' a",
        "│  └─ a 'needs' x",
        "│     └─ x 'needs' y",
        "│        └─ y 'needs' z",
        "│           └─ z 'needs' y (see above)",
        "├─ r 'needs' c",
        "│  └─ c 'needs' d",
        "│     └─ d 'needs' e",
        "│        └─ e 'needs' f",
        "│           └─ f 'needs' g (cut off at depth 5)",
        "└─ r 'needs' x (see above)",
    ]


def test_node_without_steps_does_not_count_as_shown_above(tmp_path, run):
    # b has no steps under a, so under c it appears again without see above
    root = notes_with(tmp_path, a=needs("b", "c"), b="", c=needs("b"))
    run(root, "read")
    assert run(root, "why", "doc/notes/a").out.splitlines() == [
        "a",
        "├─ a 'needs' b",
        "└─ a 'needs' c",
        "   └─ c 'needs' b",
    ]


def test_cut_below_asked_twice_gives_same_result_and_keeps_it_once_final():
    shown = views._Shown  # noqa: SLF001 - the showings whose kept results the test checks
    cut_below = views._cut_below  # noqa: SLF001 - as above
    # A tree with a cut: the tree below c is cut off, below a and b it is not, and b refers to the
    # showing of r, which is still open
    r = shown(0, [])
    c = shown(1, [], cut=True, finished=True)
    a = shown(2, [], below=[shown(3, [], finished=True)], finished=True)
    b = shown(2, [], below=[r], finished=True)
    above_a = shown(1, [], below=[a], finished=True)
    above_c = shown(1, [], below=[a, c], finished=True)
    assert [cut_below(above_a), cut_below(above_a)] == [False, False]
    assert (above_a.cut, a.cut) == (False, None)
    assert [cut_below(above_c), cut_below(above_c)] == [True, True]
    assert above_c.cut is True
    assert [cut_below(b), cut_below(b)] == [False, False]
    assert b.cut is None
    # A showing known as not cut off does not end the search in the other branches
    assert cut_below(shown(1, [], below=[c, above_a], finished=True)) is True


def distances(starts: dict[str, int], depth: int, following: Callable) -> dict[str, int]:
    """Each node at most depth steps away from the starts, with its number of steps.
    following(node, level) gives the next nodes of a node on a level."""
    found = dict(starts)
    for n in range(1, depth + 1):
        frontier = [node for node, k in found.items() if k == n - 1]
        reached = {m for node in frontier for m in following(node, n - 1)} - found.keys()
        found |= dict.fromkeys(reached, n)
    return found


def reached(root: str, steps: list[views.Step], *, to_source: bool) -> set[str]:
    """The root and each node that a step of a tree leads to."""
    found = {root}
    stack = list(steps)
    while stack:
        step = stack.pop()
        found.add(step.source if to_source else step.target)
        stack.extend(step.steps)
    return found


def graph_of(project: Path) -> views.Model:
    config = core.load_config(project)
    store, _index = state.current_graph(project, config)
    return views.Model(store, config)


def next_nodes(model: views.Model, allowed: Callable, *, to_source: bool) -> Callable:
    """The nodes one step away from a node, a relation in both directions also backwards."""
    outgoing, incoming = model.steps(allowed)
    if to_source:
        return lambda node, _level=0: [source for source, _relation in incoming[node]]
    return lambda node, _level=0: [target for _relation, target in outgoing[node]]


def answer_trees(model: views.Model):
    """Tree builder and the next nodes for why and what-if."""
    yield views.why, next_nodes(model, lambda r: r.why, to_source=False)
    yield views.what_if, next_nodes(model, lambda r: r.what_if, to_source=True)


def about_nodes(model: views.Model, node: str, depth: int, *, to_source: bool) -> set[str]:
    """The nodes of a tree of about, by breadth-first search over a node and the relationship
    that led to it.

    A node leads to the other end of each relationship of the node and, for a document, of its
    parts; one within the document only from the source to the target. From the second step on,
    a relation in both directions also leads backwards, from inside the document to outside. The
    relationship that led to a node does not lead back from it.
    """

    def ends(n: str, *, backwards: bool) -> list[tuple[views.Relationship, str]]:
        group = {n, *model.parts_of.get(n, ())} if model.is_document(n) else {n}
        found = []
        for x in model.relationships:
            near, far = (x.target, x.source) if to_source else (x.source, x.target)
            if near in group:
                if not (to_source and far in group):
                    found.append((x, far))
            elif backwards and x.relation.both_directions and far in group:
                found.append((x, near))
        return found

    nodes = {node}
    level: list[tuple[str, views.Relationship | None]] = [(node, None)]
    seen = set(level)
    for _step in range(depth):
        following = []
        for n, via in level:
            for x, other in ends(n, backwards=via is not None):
                if x != via and (other, x) not in seen:
                    seen.add((other, x))
                    following.append((other, x))
                    nodes.add(other)
        level = following
    return nodes


@pytest.mark.parametrize("example", ["demo", "household"])
def test_tree_with_depth_holds_each_node_at_most_depth_steps_away(example, request):
    model = graph_of(request.getfixturevalue(example))
    for depth in range(1, 9):
        follow = views.Follow(depth)
        for build, following in answer_trees(model):
            for node in sorted(model.document):
                tree = build(model, node, follow)
                expected = distances({node: 0}, depth, following).keys()
                found = reached(node, tree.steps, to_source=tree.to_source)
                assert found == expected, (build.__name__, model.short(node), depth)
                # A node of a tree of a part can refer to an earlier tree with see above, so
                # the trees together hold each node near one of their roots
                every = set().union(*(distances({t.root: 0}, depth, following) for t in tree.all()))
                found = set().union(
                    *(reached(t.root, t.steps, to_source=tree.to_source) for t in tree.all())
                )
                assert found == every, (build.__name__, model.short(node), depth)
                parts = model.parts_of.get(node, []) if model.is_document(node) else []
                with_steps = [p for p in parts if following(p)]
                assert [t.root for t in tree.parts] == with_steps
        for node in sorted(model.document):
            view = views.about(model, node, views.Follow(depth))
            for steps, to_source in ((view.outgoing, False), (view.incoming, True)):
                expected = about_nodes(model, node, depth, to_source=to_source)
                found = reached(node, steps, to_source=to_source)
                assert found == expected, ("about", model.short(node), depth, to_source)


@pytest.mark.parametrize("example", ["demo", "household"])
def test_visualize_with_depth_draws_each_document_at_most_depth_steps_away(example, request):
    model = graph_of(request.getfixturevalue(example))

    def expected(found: list[tuple[dict[str, int], Callable]], depth: int) -> tuple[set, set]:
        """Documents in the picture, and those of a node depth steps away with a step out of it."""
        documents = {model.document_of(n) for distance, _following in found for n in distance}
        cut_off = {
            model.document_of(n)
            for distance, following in found
            for n, k in distance.items()
            if k == depth and any(model.document_of(m) not in documents for m in following(n))
        }
        return documents, cut_off

    def trees_of(node: str, depth: int, following: Callable) -> list:
        """The distances of the tree of a node and, for a document, of its parts with steps."""
        parts = model.parts_of.get(node, []) if model.is_document(node) else []
        starts = [node, *(p for p in parts if following(p))]
        return [(distances({start: 0}, depth, following), following) for start in starts]

    why_next = next_nodes(model, lambda r: r.why, to_source=False)
    for depth in range(1, 9):
        follow = views.Follow(depth)
        for build, following in answer_trees(model):
            for node in sorted(model.document):
                tree = build(model, node, follow)
                picture = visualize.picture_tree(model, tree)
                found = trees_of(node, depth, following)
                assert (picture.documents, picture.cut_off) == expected(found, depth)
                if build is views.what_if:
                    picture = visualize.picture_with_bindings(model, tree, follow)
                    affected = {model.document_of(n) for distance, _f in found for n in distance}
                    for document in sorted(affected):
                        found += trees_of(document, depth, why_next)
                    assert (picture.documents, picture.cut_off) == expected(found, depth)


def test_visualize_with_depth_names_cut_off_document_in_language_of_project(german_project, run):
    run(german_project, "read")
    mermaid = run(german_project, "visualize", "--what-if", "A11Y/BR-01", "--depth", "1").out
    line = next(x for x in mermaid.splitlines() if "A11Y/SR-01<br/>" in x)
    assert line.endswith('<br/>#40;abgeschnitten bei Tiefe 1#41;"]')


# visualize with the options and filters as lists


def test_visualize_why_with_depth_draws_documents_of_tree(demo, run):
    data = json.loads(run(demo, "visualize", "--why", "A11Y/FR-04", "--depth", "1", "--json").out)
    assert data["documents"] == ["A11Y/FR-04", "A11Y/SR-01"]
    assert data["cut_off"] == ["A11Y/SR-01"]


def test_visualize_why_of_document_draws_trees_of_its_parts(household, run):
    data = json.loads(run(household, "visualize", "--why", DECISION, "--json").out)
    assert DECISION in data["documents"]
    assert len(data["documents"]) > 1
    assert all(part.startswith(DECISION + "#") or "#" in part for part in data["parts"])


def test_visualize_what_if_with_tag_of_other_document_draws_argument_with_note(demo, run):
    result = run(demo, "visualize", "--what-if", "A11Y/FR-04", "--tag", "release-1", "--json")
    assert json.loads(result.out)["documents"] == ["A11Y/FR-04"]
    assert result.err == "A11Y/FR-04 does not have the tag release-1.\n"


def test_visualize_filters_take_values_with_commas(demo, run):
    def documents(*args: str) -> list[str]:
        return json.loads(run(demo, "visualize", *args, "--json").out)["documents"]

    assert documents("--type", "business-requirement,specification") == documents(
        "--type", "business-requirement", "--type", "specification"
    )
    assert documents("--namespace", "doc/wiki,A11Y") == documents()
    assert documents("--tag", "release-1,x") == documents("--tag", "release-1")


# path


def test_path_names_two_paths_in_writing_direction(demo, run):
    assert run(demo, "path", "A11Y/SPEC-03", "A11Y/BR-01").out == (
        "A11Y/SPEC-03 'describes solution for' A11Y/FR-04 'exists because of' A11Y/SR-01 "
        "'exists because of' A11Y/BR-01\n"
        "A11Y/SPEC-03 'describes solution for' A11Y/FR-04 'succeeds' A11Y/FR-03 'exists because "
        "of' A11Y/SR-01 'exists because of' A11Y/BR-01\n"
    )


def test_path_found_like_what_if_starts_at_to(demo, run):
    lines = run(demo, "path", "A11Y/BR-01", "A11Y/SPEC-03").out.splitlines()
    assert all(line.startswith("A11Y/SPEC-03 ") and line.endswith(" A11Y/BR-01") for line in lines)


def test_path_in_household(household, run):
    assert run(household, "path", WASHING, FILTER).out == (
        "2026-03-14 Washing machine descaled 'performed per' Descale washing machine "
        "'prerequisite' Clean lint filter\n"
    )
    result = run(household, "path", DECISION, FILTER)
    assert (result.code, result.out) == (0, "No results.\n")
    assert run(household, "path", DECISION, FILTER, "--json").out == "[]\n"


def test_path_with_depth_and_tag(demo, run):
    assert (
        len(run(demo, "path", "A11Y/SPEC-03", "A11Y/BR-01", "--depth", "3").out.splitlines()) == 1
    )
    assert run(demo, "path", "A11Y/SPEC-03", "A11Y/BR-01", "--tag", "release-1").out == (
        "No results.\n"
    )


def test_path_with_unknown_node_ends_with_2(demo, run):
    result = run(demo, "path", "A11Y/SR-01", "A11Y/XX-99")
    assert (result.code, result.out) == (2, "")


def test_path_from_node_to_itself_has_no_results(demo, run):
    assert run(demo, "path", "A11Y/SR-01", "A11Y/SR-01").out == "No results.\n"


def notes_project(root: Path, notes: dict[str, list[str]]) -> Path:
    """Project of notes after read, each note deriving from the notes it names."""
    (root / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "relations: {derives-from: {field: needs}}\n",
        encoding="utf-8",
    )
    (root / "notes").mkdir()
    for name, needs in notes.items():
        front = "".join(f'  - "[[notes/{n}]]"\n' for n in needs)
        text = f"---\nneeds:\n{front}---\n# {name}\n" if needs else f"# {name}\n"
        (root / "notes" / f"{name}.md").write_text(text, encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(root)
        assert main(["read"]) == 0
    return root


def stacked(prefix: str, count: int) -> tuple[dict[str, list[str]], list[list[str]]]:
    """The note top and count layers of six notes, each deriving from every note above it."""
    notes: dict[str, list[str]] = {"top": []}
    above, layers = ["top"], []
    for layer in range(count):
        names = [f"{prefix}{layer}{i}" for i in range(6)]
        notes |= dict.fromkeys(names, above)
        layers.append(names)
        above = names
    return notes, layers


@pytest.fixture(scope="module")
def layers(tmp_path_factory):
    """Four layers of six notes, each note deriving from every note of the layer above.

    From a note of the last layer to the note at the top there are 6 * 6 * 6 = 216 paths, each
    with four steps.
    """
    return notes_project(tmp_path_factory.mktemp("layers"), stacked("n", 4)[0])


@pytest.fixture(scope="module")
def shortcuts(tmp_path_factory):
    """Paths of different length from start to top: 3 with two steps, 2 * 6 with three steps
    and 6 * 6 * 6 with four steps."""
    notes, layers = stacked("m", 3)
    notes["start"] = layers[2] + layers[1][:2] + layers[0][:3]
    return notes_project(tmp_path_factory.mktemp("shortcuts"), notes)


def test_path_beyond_limit_prints_first_paths_and_note(layers, run, monkeypatch):
    monkeypatch.setattr(views, "MAX_PATHS", 100)
    result = run(layers, "path", "doc/notes/n30", "doc/notes/top")
    lines = result.out.splitlines()
    assert len(lines) == 100
    assert lines == sorted(lines, key=lambda line: (line.count("'needs'"), line))
    assert result.err == (
        "There are more than 100 paths, `path` shows the first 100. --depth and --tag narrow the "
        "search.\n"
    )


@pytest.mark.parametrize(
    ("source", "target"),
    [("doc/notes/start", "doc/notes/top"), ("doc/notes/top", "doc/notes/start")],
    ids=["along-writing-direction", "against-writing-direction"],
)
def test_path_beyond_limit_prints_all_shorter_paths_in_sorted_order(
    shortcuts, run, monkeypatch, source, target
):
    # Among the paths of the length at the limit, the search chooses which ones it returns
    every = run(shortcuts, "path", source, target).out.splitlines()
    assert len(every) == 3 + 2 * 6 + 6 * 6 * 6
    shorter = [line for line in every if line.count("'needs'") < 4]
    assert len(shorter) == 3 + 2 * 6
    monkeypatch.setattr(views, "MAX_PATHS", 100)
    result = run(shortcuts, "path", source, target)
    lines = result.out.splitlines()
    assert len(lines) == 100
    assert set(lines) <= set(every)
    assert set(shorter) <= set(lines)
    assert lines == sorted(lines, key=lambda line: (line.count("'needs'"), line))
    assert result.err.startswith("There are more than 100 paths, `path` shows the first 100.")


def test_path_counts_all_paths_within_limit(layers, run, monkeypatch):
    # A limit equal to the number of paths prints all of them without the note
    monkeypatch.setattr(views, "MAX_PATHS", 6 * 6 * 6)
    result = run(layers, "path", "doc/notes/n30", "doc/notes/top", "--json")
    assert len(json.loads(result.out)) == 6 * 6 * 6
    assert result.err == ""


def linked_notes(
    run, root, links: dict[str, list[str]], relations: str, tagged: tuple[str, ...] = ()
):
    """A project with one note per key of links that refers to the notes of its value; the
    tagged notes have the tag web."""
    (root / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        f"relations: {relations}\n",
        encoding="utf-8",
    )
    (root / "notes").mkdir()
    for name, targets in links.items():
        front = "tags: [web]\n" if name in tagged else ""
        if targets:
            front += "refers to:\n" + "".join(f'  - "[[notes/{n}]]"\n' for n in targets)
        text = f"---\n{front}---\n# {name}\n" if front else f"# {name}\n"
        (root / "notes" / f"{name}.md").write_text(text, encoding="utf-8")
    assert run(root, "read").code == 0
    return root


REFERS_TO = "{refers-to: {field: refers to, meaning: Refers to}}"


IN_BOTH_DIRECTIONS = "{refers-to: {field: refers to, meaning: Refers to, both_directions: true}}"


def test_path_through_many_cycles_names_the_one_path_with_few_searches(tmp_path, run, monkeypatch):
    """The number of searches depends on the method of Yen in views._Search: one breadth-first
    search for the first walk and one at each node of each walk found, at most 1 plus the
    lengths of the walks. A search that followed each cycle would need many times more.
    Another method needs another count."""
    # C1 to C10 refer to each other and to H, H to E and S to H: the only path from S to E
    # leads over H, and each walk into the C leads back to H
    circle = [f"C{i}" for i in range(1, 11)]
    links = {c: [*(o for o in circle if o != c), "H"] for c in circle}
    links |= {"H": ["E"], "S": ["H"], "E": []}
    project = linked_notes(run, tmp_path, links, IN_BOTH_DIRECTIONS)
    searches = []
    shortest = views._Search._shortest  # noqa: SLF001 - the search whose calls the test counts

    def counted(self, *args):
        searches.append(args[0])
        return shortest(self, *args)

    monkeypatch.setattr(views._Search, "_shortest", counted)  # noqa: SLF001 - as above
    result = run(project, "path", "doc/notes/S", "doc/notes/E")
    assert (result.code, result.err) == (0, "")
    assert result.out == "E 'refers to' H 'refers to' S\n"
    assert 0 < len(searches) <= 1 + 2


def test_path_in_complete_graph_gives_all_shorter_paths_and_first_of_limit_length(tmp_path, run):
    # Between two of eight notes that refer to each other there are 1 + 6 + 30 + 120 + 360
    # paths with one to five relationships and 720 each with six and seven
    names = [f"K{i}" for i in range(8)]
    links = {n: [o for o in names if o != n] for n in names}
    project = linked_notes(run, tmp_path, links, IN_BOTH_DIRECTIONS)
    result = run(project, "path", "doc/notes/K0", "doc/notes/K1", "--json")
    found = json.loads(result.out)
    lengths = Counter(len(p["steps"]) for p in found)
    assert lengths == {1: 1, 2: 6, 3: 30, 4: 120, 5: 360, 6: 483}
    assert len({json.dumps(p) for p in found}) == len(found)
    assert result.err.startswith("There are more than 1000 paths")


def test_path_over_two_relations_between_same_nodes_counts_twice(tmp_path, run):
    relations = (
        "{refers-to: {field: refers to, meaning: Refers to}, "
        "derives-from: {field: refers to again}}"
    )
    project = linked_notes(run, tmp_path, {"A": ["B"], "B": []}, relations)
    text = (project / "notes" / "A.md").read_text(encoding="utf-8")
    text = text.replace("---\n# A", 'refers to again: "[[notes/B]]"\n---\n# A')
    (project / "notes" / "A.md").write_text(text, encoding="utf-8")
    run(project, "read")
    # A space sorts before the apostrophe
    assert run(project, "path", "doc/notes/A", "doc/notes/B").out == (
        "A 'refers to again' B\nA 'refers to' B\n"
    )


def test_path_with_tag_needs_the_tag_on_each_document_also_on_from_and_to(tmp_path, run):
    links = {"a": ["b", "e"], "b": ["c"], "c": [], "d": ["b"], "e": []}
    project = linked_notes(run, tmp_path, links, REFERS_TO, tagged=("a", "b", "c"))

    def path(start: str, end: str, *tags: str) -> str:
        args = [a for t in tags for a in ("--tag", t)]
        return run(project, "path", f"doc/notes/{start}", f"doc/notes/{end}", *args).out

    found = "a 'refers to' b 'refers to' c\n"
    assert path("a", "c", "web") == found
    assert path("a", "c", "web", "other") == found
    assert path("a", "e", "web") == "No results.\n"
    assert path("d", "c", "web") == "No results.\n"


def test_path_with_depth_leaves_out_longer_paths(tmp_path, run):
    # The second path from S to E leads over X, L, Z, Z1 and Z2 and has six relationships
    links = {
        "S": ["X"],
        "X": ["E", "L"],
        "L": ["S", "Z"],
        "Z": ["Z1"],
        "Z1": ["Z2"],
        "Z2": ["E"],
        "E": [],
    }
    project = linked_notes(run, tmp_path, links, REFERS_TO)
    assert len(run(project, "path", "doc/notes/S", "doc/notes/E").out.splitlines()) == 2
    assert run(project, "path", "doc/notes/S", "doc/notes/E", "--depth", "5").out == (
        "S 'refers to' X 'refers to' E\n"
    )


# MCP


def test_tools_take_options_and_return_json_of_the_commands(demo, run):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    cases = [
        ("why", {"id": "A11Y/FR-04", "depth": 1}, ["why", "A11Y/FR-04", "--depth", "1"]),
        (
            "what-if",
            {"id": "A11Y/BR-01", "tag": ["release-1"]},
            ["what-if", "A11Y/BR-01", "--tag", "release-1"],
        ),
        (
            "about",
            {"id": "A11Y/SR-*", "depth": 2, "relation": ["derives-from"], "tag": ["release-1"]},
            [
                "about",
                "A11Y/SR-*",
                "--depth",
                "2",
                "--relation",
                "derives-from",
                "--tag",
                "release-1",
            ],
        ),
        ("about", {"id": "A11Y/BR-01", "depth": 2}, ["about", "A11Y/BR-01", "--depth", "2"]),
        (
            "path",
            {"from": "A11Y/SPEC-03", "to": "A11Y/BR-01", "depth": 4},
            ["path", "A11Y/SPEC-03", "A11Y/BR-01", "--depth", "4"],
        ),
        ("visualize", {"why": "A11Y/FR-04", "namespace": ["A11Y"]}, None),
        (
            "visualize",
            {"namespace": ["A11Y"], "type": ["specification"], "tag": ["release-1"]},
            ["visualize", "--namespace", "A11Y", "--type", "specification", "--tag", "release-1"],
        ),
        (
            "visualize",
            {"why": "A11Y/FR-04", "depth": 1},
            ["visualize", "--why", "A11Y/FR-04", "--depth", "1"],
        ),
        (
            "visualize",
            {"id": "A11Y/BR-01", "depth": 2, "relation": ["derives-from"]},
            ["visualize", "A11Y/BR-01", "--depth", "2", "--relation", "derives-from"],
        ),
    ]
    for tool, arguments, args in cases:
        result = call(demo, tool, arguments)
        if args is None:
            assert result.is_error is True
            continue
        expected = run(demo, *args, "--json")
        warnings = [expected.err.strip()] if expected.err else []
        # The sentence on the levels of the text output comes before the result
        if tool == "what-if":
            warnings.append(LEVELS)
        assert texts(result) == [*warnings, expected.out]


@pytest.mark.parametrize("name", ["relation", "all_relations"])
def test_tool_why_with_relation_gives_error_result(demo, name):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    value = ["derives-from"] if name == "relation" else True
    result = call(demo, "why", {"id": "A11Y/FR-01", name: value})
    assert (result.is_error, texts(result)) == (True, [f"why has no argument {name}."])


def test_tool_with_tag_of_other_document_gives_note_before_result(demo):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    note = "A11Y/FR-04 does not have the tag release-1."
    result = call(demo, "why", {"id": "A11Y/FR-04", "tag": ["release-1"]})
    assert texts(result)[0] == note
    result = call(demo, "visualize", {"why": "A11Y/FR-04", "tag": ["release-1"]})
    assert texts(result)[0] == note


def test_tool_path_beyond_limit_gives_note_before_result(layers, monkeypatch):
    # The tool runs in the query process; run_tool runs it here, where the limit is changed
    from tests.test_mcp import tool_job  # noqa: PLC0415 - the client of mcp starts slowly

    monkeypatch.setattr(views, "MAX_PATHS", 100)
    job = tool_job(layers, "path", {"from": "doc/notes/n30", "to": "doc/notes/top"})
    outcome, texts = query_process.run_tool(job)
    assert outcome == {"error": None}
    assert texts[0] == core.too_many_paths_message()
    assert len(json.loads(texts[1])) == 100


# Order of the steps and mentions: the names b, ca and ä sort differently from their
# short forms doc/notes/b, ca and doc/notes/ä, the field names differently from the keys, and the
# short forms of b c and b! differently from their encoded IRIs.
ORDERED = {
    "root": '---\nid: root\nz based on:\n  - "[[b]]"\n  - "[[ca]]"\na solves: "[[ä]]"\n---\n'
    "# Root\n\nSee [[b]] and [[ca]].\n\n- Point (z based on:: [[b]]) ^p-1\n",
    "b": '---\nz based on: "[[ca]]"\ntags: [t]\n---\n# B\n\nSee [[zz]].\n',
    "ca": "---\nid: ca\n---\nText of ca.\n",
    "ä": '---\nreplaces:\n  - "[[old]]"\n  - "[[zz]]"\n---\n# Ä\n\nSee [[zz]].\n',
    "b c": '---\nreplaces: "[[old]]"\n---\n# BC\n',
    "b!": '---\nreplaces: "[[old]]"\n---\n# BX\n',
    "old": "---\nid: old\ntags: [u]\n---\n# Old\n",
    "zz": "# ZZ\n\n- Plain ^p-2\n- Undeclared abbreviation ^q-1\n",
    "y": "---\nid: aa\n---\n# Y\n\nSee [[zz]].\n",
}


@pytest.fixture(scope="module")
def ordered(tmp_path_factory):
    root = tmp_path_factory.mktemp("ordered")
    (root / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {claim: {abbreviation: p, label: Point}}\n"
        "relations:\n"
        "  derives-from: {field: z based on}\n"
        "  resolves: {field: a solves}\n"
        "  supersedes: {field: replaces}\n",
        encoding="utf-8",
    )
    (root / "notes").mkdir()
    for name, text in ORDERED.items():
        (root / "notes" / f"{name}.md").write_text(text, encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(root)
        assert main(["read"]) == 0
    return root


def test_why_text_sorts_steps_by_field_name_and_name_json_by_field_name_and_short_form(
    ordered, run
):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    assert run(ordered, "why", "root", "--depth", "1").out.splitlines() == [
        "root",
        "├─ root 'a solves' ä",
        "├─ root 'z based on' b (cut off at depth 1)",
        "└─ root 'z based on' ca",
        "",
        "root#p-1",
        "└─ root#p-1 'z based on' b (cut off at depth 1)",
    ]
    text = run(ordered, "why", "root", "--depth", "1", "--json").out
    assert [s["target"] for s in json.loads(text)["steps"]] == ["doc/notes/ä", "ca", "doc/notes/b"]
    assert texts(call(ordered, "why", {"id": "root", "depth": 1})) == [text]


def test_about_text_sorts_by_field_name_and_name_json_by_key_and_short_form(ordered, run):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    lines = run(ordered, "about", "root").out.splitlines()
    assert lines[lines.index("  links to:") + 1 : lines.index("  linked from:")] == [
        "    ├─ root 'a solves' ä \"Ä\"",
        "    ├─ root 'z based on' b \"B\"",
        "    ├─ root 'z based on' ca",
        "    └─ root#p-1 'z based on' b \"B\"",
    ]
    assert lines[lines.index("  mentions:") + 1 : lines.index("  mentioned in:")] == [
        "    ├─ root mentions b",
        "    └─ root mentions ca",
    ]
    lines = run(ordered, "about", "zz").out.splitlines()
    assert lines[lines.index("  mentioned in:") + 1 :] == [
        "    ├─ aa mentions zz",
        "    ├─ b mentions zz",
        "    └─ ä mentions zz",
    ]
    text = run(ordered, "about", "root", "--json").out
    data = json.loads(text)
    assert [(s["relation"], s["target"]) for s in data["outgoing"]] == [
        ("derives-from", "ca"),
        ("derives-from", "doc/notes/b"),
        ("derives-from", "doc/notes/b"),
        ("resolves", "doc/notes/ä"),
    ]
    assert [m["target"] for m in data["mentions"]] == ["ca", "doc/notes/b"]
    assert texts(call(ordered, "about", {"id": "root"})) == [text]


def test_about_with_tag_lists_only_mentions_from_documents_with_tag(ordered, run):
    lines = run(ordered, "about", "zz", "--tag", "t").out.splitlines()
    assert lines[lines.index("  mentioned in:") + 1 :] == ["    └─ b mentions zz"]


def test_successors_sort_by_short_form_and_replaced_documents_by_name(ordered, run):
    data = json.loads(run(ordered, "about", "old", "--json").out)
    assert data["replaced_by"] == ["doc/notes/b c", "doc/notes/b!", "doc/notes/ä"]
    lines = run(ordered, "status", "--show", "replaced").out.splitlines()
    assert lines[lines.index("## Replaced documents") :] == [
        "## Replaced documents",
        "",
        "Documents that another document refers to with 'replaces', with these successors.",
        "",
        "| id | type | title | replaced by |",
        "|---|---|---|---|",
        "| old | Note | old | b c, b!, ä |",
        "| zz | Note | ZZ | ä |",
    ]
    lines = run(ordered, "status", "--show", "replaced", "--tag", "u").out.splitlines()
    assert lines[-1:] == ["| old | Note | old | b c, b!, ä |"]


def test_status_section_without_rows_has_title_paragraph_and_no_results(ordered, run):
    lines = run(ordered, "status", "--show", "replaced", "--tag", "t").out.splitlines()
    assert lines[lines.index("## Replaced documents") :] == [
        "## Replaced documents",
        "",
        "Documents that another document refers to with 'replaces', with these successors.",
        "",
        "No results.",
    ]


def test_about_with_star_lists_documents_whose_short_form_starts_with_text_before_it(ordered, run):
    lines = run(ordered, "about", "doc/notes/b*").out.splitlines()
    assert [line for line in lines if line and not line.startswith(" ")] == ["b", "b c", "b!"]


@pytest.mark.parametrize("command", ["why", "what-if"])
@pytest.mark.parametrize("part", ["section", "block"])
def test_why_and_what_if_of_part_without_steps_name_the_kind_of_part(ordered, run, command, part):
    node = "zz#zz" if part == "section" else "zz#p-2"
    sentence = (
        f"The {part} refers to nothing with 'z based on' or 'a solves'."
        if command == "why"
        else f"Nothing refers to the {part} with 'z based on' or 'a solves'."
    )
    assert run(ordered, command, node).out.splitlines()[:2] == [f"{node} (replaced by ä)", sentence]


def test_about_block_with_undeclared_abbreviation_has_text_and_no_block_type(ordered, run):
    data = json.loads(run(ordered, "about", "zz#q-1", "--json").out)
    assert (data["block_type"], data["text"]) == (None, "Undeclared abbreviation")
    lines = run(ordered, "about", "zz#q-1").out.splitlines()
    assert "  text: Undeclared abbreviation" in lines
    assert not any(line.startswith("  block type:") for line in lines)


def test_why_of_document_without_sections_and_blocks_names_fields_it_does_not_use(ordered, run):
    assert run(ordered, "why", "ca").out.splitlines()[:2] == [
        "ca",
        "The document refers to nothing with 'z based on' or 'a solves'.",
    ]


def test_path_hint_names_part_of_first_line_of_about_text_with_order_by_field_name(
    ordered, tmp_path, run
):
    # The key derives-from sorts before resolves, the field name 'a solves' before 'z based on'
    shutil.copy(ordered / "understander.yml", tmp_path)
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "s.md").write_text(
        '---\nz based on: "[[e#^p-1]]"\na solves: "[[e#^p-2]]"\n---\n# S\n', encoding="utf-8"
    )
    (tmp_path / "notes" / "e.md").write_text("# E\n\n- One ^p-1\n- Two ^p-2\n", encoding="utf-8")
    assert run(tmp_path, "read").code == 0
    result = run(tmp_path, "path", "s", "e")
    hint = (
        "`about` also follows the relationships of sections and blocks and shows e#p-2 with "
        "depth 1:\n  understander about s"
    )
    assert (result.code, result.out, result.err) == (0, "No results.\n", f"\n{hint}\n")
