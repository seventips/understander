"""visualize."""

import json
import shutil
import subprocess

import pytest

from tests.conftest import EXPECTED, TESTSUITE
from tests.test_views import CONFIG as NOTES_CONFIG

VIEWS = json.loads((EXPECTED / "visualize.json").read_text(encoding="utf-8"))


def arguments(request: dict) -> list[str]:
    """Arguments of visualize for a request of visualize.json."""
    view = request["view"]
    depth = ["--depth", str(request["depth"])] if "depth" in request else []
    if view == "about":
        options = [f"--relation={key}" for key in request.get("relation", [])]
        options += [f"--tag={tag}" for tag in request.get("tag", [])]
        return [request["id"], *depth, *options]
    if view in {"why", "what-if"}:
        bindings = ["--with-bindings"] if request.get("with_bindings") else []
        return [f"--{view}", request["id"], *bindings, *depth]
    args = ["--namespace", request["namespace"]] if "namespace" in request else []
    for key in request.get("types", []):
        args += ["--type", key]
    return args + (["--tag", request["tag"]] if "tag" in request else [])


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def test_json_of_each_view_matches_reference(read_project, run):
    for view in VIEWS:
        result = run(read_project, "visualize", *arguments(view["request"]), "--json")
        assert (result.code, result.err) == (0, ""), view["request"]
        expected = {k: v for k, v in view.items() if k != "request"}
        assert json.loads(result.out) == expected, view["request"]


DOT = shutil.which("dot")


@pytest.mark.skipif(DOT is None, reason="Graphviz is not installed")
@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--no-edge-labels"],
        ["A11Y/SR-01"],
        ["--why", "A11Y/SPEC-01"],
        ["--what-if", "A11Y/BR-01"],
    ],
)
def test_graphviz_draws_svg(read_project, run, args):
    result = run(read_project, "visualize", *args, "--format", "dot")
    svg = subprocess.run(  # noqa: S603 - Graphviz from PATH with the output of visualize
        [str(DOT), "-Tsvg"], input=result.out, capture_output=True, encoding="utf-8", check=False
    )
    assert (svg.returncode, svg.stderr) == (0, "")
    assert svg.stdout.rstrip().endswith("</svg>")


def test_several_relations_are_one_edge_with_all_field_names(read_project, run):
    # FR-01 refers to SR-01 itself with a second relation; the edge ends at the node of the
    # document in the frame of SR-01
    path = next(read_project.rglob("FR-01.md"))
    text = path.read_text(encoding="utf-8")
    link = '  - "[[A11Y/SR-01#^ac-1|AC1 of A11Y/SR-01]]"\n'
    implements = "implements:\n" + link
    assert text.count(implements) == 1
    path.write_text(
        text.replace(implements, 'implements:\n  - "[[A11Y/SR-01]]"\n' + link),
        encoding="utf-8",
    )
    run(read_project, "read")
    mermaid = run(read_project, "visualize", "--namespace", "A11Y").out.splitlines()
    names = {line.split('["')[0].strip(): line for line in mermaid if '["' in line}
    source = next(n for n, line in names.items() if '"A11Y/FR-01<br/>' in line)
    frame = next(n for n, line in names.items() if '"A11Y/SR-01<br/>' in line)
    target = frame.removeprefix("subgraph ").removesuffix("_frame")
    assert names[target] == f'    {target}["document"]'
    edge = f'  {source} -->|"exists because of, implements"| {target}'
    assert edge in mermaid
    assert mermaid[mermaid.index(edge) + 1].endswith(" stroke:#555555")
    dot = run(read_project, "visualize", "--namespace", "A11Y", "--format", "dot").out
    assert (
        f'  {source} -> {target} [color="#28a745:#9467bd", label="exists because of, implements", '
        'fontcolor="#555555"];\n'
    ) in dot


def test_edge_with_one_relation_has_color_of_its_relation(read_project, run):
    mermaid = run(read_project, "visualize", "A11Y/SR-01").out
    assert '  n1 -->|"exists because of"| n5\n  linkStyle 0 stroke:#28a745\n' in mermaid
    dot = run(read_project, "visualize", "A11Y/SR-01", "--format", "dot").out
    assert '  n1 -> n5 [color="#28a745", label="exists because of", fontcolor="#28a745"];\n' in dot


@pytest.mark.parametrize(
    ("output_format", "head", "tail"),
    [
        (
            "mermaid",
            ["flowchart BT"],
            ['  n10 -->|"exists because of"| n12', "  linkStyle 11 stroke:#28a745"],
        ),
        (
            "dot",
            [
                "digraph understander {",
                "  rankdir=BT; fontname=Helvetica;",
                "  node [shape=box, style=filled, fontname=Helvetica, fontsize=10];",
                "  edge [fontname=Helvetica, fontsize=8];",
            ],
            [
                '  n10 -> n12 [color="#28a745", label="exists because of", fontcolor="#28a745"];',
                "}",
            ],
        ),
    ],
)
def test_output_starts_with_head_of_format_and_ends_with_last_line(
    read_project, run, output_format, head, tail
):
    # The head sets the direction from bottom to top; the last line ends with \n
    out = run(read_project, "visualize", "A11Y/SR-01", "--format", output_format).out
    assert out.startswith("\n".join(head) + "\n")
    assert out.endswith("\n" + "\n".join(tail) + "\n")


def test_documents_parts_and_edges_are_in_order_of_short_form(tmp_path, run):
    # The IRI encodes { as %7B, which sorts before digits and letters; in the short form { sorts
    # after them. So {a} comes after b and the section {x} after the section 1 Intro.
    (tmp_path / "understander.yml").write_text(NOTES_CONFIG, encoding="utf-8")
    notes = tmp_path / "notes"
    notes.mkdir()
    front = '---\nrefers to: "[[target]]"\n---\n'
    block = "Text (refers to:: [[target#{x}]]) (refers to:: [[target#1 Intro]]) ^clm-1\n"
    (notes / "b.md").write_text(f"{front}# B\n\n{block}", encoding="utf-8")
    (notes / "{a}.md").write_text(f"{front}# A\n", encoding="utf-8")
    (notes / "target.md").write_text("# Target\n\n## {x}\n\nX\n\n## 1 Intro\n\nY\n", "utf-8")
    run(tmp_path, "read")
    view = json.loads(run(tmp_path, "visualize", "doc/notes/target", "--json").out)
    assert [(e["source"], e["target"]) for e in view["edges"]] == [
        ("doc/notes/b", "doc/notes/target"),
        ("doc/notes/b#clm-1", "doc/notes/target#1-intro"),
        ("doc/notes/b#clm-1", "doc/notes/target#{x}"),
        ("doc/notes/{a}", "doc/notes/target"),
    ]
    dot = run(tmp_path, "visualize", "doc/notes/target", "--format", "dot").out
    nodes = [line for line in dot.splitlines() if 'label="' in line and " -> " not in line]
    labels = [line.split('label="', 1)[1].split('"', 1)[0] for line in nodes]
    assert labels == ["B", "document", "^clm-1", "Target", "document", "#1 Intro", "#{x}", "A"]


# Labels and frames


def test_document_without_id_shows_title_and_part_its_heading(read_project, run):
    out = run(read_project, "visualize", "A11Y/NFR-01").out
    assert '_frame["Accessibility concept"]' in out
    assert '["#35;Standard"]' in out


def test_document_whose_title_is_its_id_shows_id_once(read_project, run):
    # Without title in the front matter the id is the title
    path = next(read_project.rglob("BR-01.md"))
    text = path.read_text(encoding="utf-8")
    title = "title: Make products accessible to people with disabilities\n"
    assert text.count(title) == 1
    path.write_text(text.replace(title, ""), encoding="utf-8")
    run(read_project, "read")
    assert '  n0["A11Y/BR-01"]\n' in run(read_project, "visualize", "A11Y/SR-03").out
    assert (
        '  n0 [label="A11Y/BR-01", '
        in run(read_project, "visualize", "A11Y/SR-03", "--format", "dot").out
    )


def test_document_with_edge_has_node_in_its_frame(read_project, run):
    out = run(read_project, "visualize", "A11Y/SR-01").out
    frame = out[out.index('_frame["A11Y/SR-01<br/>') :]
    assert frame.splitlines()[1:3] == ['    n5["document"]', "    style n5 fill:#ffe6cc"]
    dot = run(read_project, "visualize", "A11Y/SR-01", "--format", "dot").out
    assert 'subgraph cluster_n5 { label="A11Y/SR-01\\n' in dot
    assert '    n5 [label="document", fillcolor="#ffe6cc"];' in dot
    assert '    n6 [label="^ac-1", fillcolor="#ffffff", shape=note];' in dot


def test_frame_without_edge_of_document_has_only_parts(read_project, run):
    out = run(read_project, "visualize", "A11Y/NFR-01").out.splitlines()
    start = next(i for i, line in enumerate(out) if '_frame["Accessibility concept"]' in line)
    assert out[start + 1 : start + 4] == [
        '    n6["#35;Standard"]',
        "    style n6 fill:#ffffff",
        "  end",
    ]
    dot = run(read_project, "visualize", "A11Y/NFR-01", "--format", "dot").out.splitlines()
    start = next(i for i, line in enumerate(dot) if 'label="Accessibility concept"' in line)
    assert dot[start + 1 : start + 3] == [
        '    n6 [label="#Standard", fillcolor="#ffffff", shape=note];',
        "  }",
    ]


def test_document_label_with_language_de_is_german(german_project, run):
    run(german_project, "read")
    out = run(german_project, "visualize", "A11Y/SR-01").out
    assert '["Dokument"]' in out


def test_block_label_is_local_id_after_document_with_hash(tmp_path, run):
    # The short form decodes %23, so A#1#clm-1 is the block clm-1 of A#1 and doc/notes/c#1#clm-3
    # that of the file c#1.md. Only the view of a document draws parts, the others documents.
    (tmp_path / "understander.yml").write_text(NOTES_CONFIG, encoding="utf-8")
    (tmp_path / "notes").mkdir()
    a = "---\nid: 'A#1'\n---\n# A\n\nText ^clm-1\n"
    (tmp_path / "notes" / "a.md").write_text(a, encoding="utf-8")
    c = "# C\n\nOther (needs:: [[a#^clm-1]]) ^clm-3\n"
    (tmp_path / "notes" / "c#1.md").write_text(c, encoding="utf-8")
    run(tmp_path, "read")
    mermaid = run(tmp_path, "visualize", "A#1").out
    assert '    n1["^clm-1"]\n' in mermaid
    assert '    n3["^clm-3"]\n' in mermaid
    dot = run(tmp_path, "visualize", "A#1", "--format", "dot").out
    assert '    n1 [label="^clm-1", ' in dot
    assert '    n3 [label="^clm-3", ' in dot


def test_label_with_special_characters_is_escaped(read_project, run):
    # Letters such as ö and ß stay as they are
    path = next(read_project.rglob("BR-01.md"))
    text = path.read_text(encoding="utf-8")
    title = "title: Make products accessible to people with disabilities"
    assert text.count(title) == 1
    special = 'title: "Größe A \\"b\\" <c> #d; e\\\\f | g"'
    path.write_text(text.replace(title, special), encoding="utf-8")
    run(read_project, "read")
    mermaid = run(read_project, "visualize", "A11Y/SR-03").out
    assert '["A11Y/BR-01<br/>Größe A #34;b#34; #60;c#62; #35;d#59; e#92;f #124; g"]' in mermaid
    dot = run(read_project, "visualize", "A11Y/SR-03", "--format", "dot").out
    assert '[label="A11Y/BR-01\\nGröße A \\"b\\" <c> #d; e\\\\f | g", ' in dot


def test_line_break_in_title_is_space_in_dot_label(read_project, run):
    path = next(read_project.rglob("BR-01.md"))
    text = path.read_text(encoding="utf-8")
    title = "title: Make products accessible to people with disabilities"
    assert text.count(title) == 1
    path.write_text(text.replace(title, 'title: "Two  spaces\\nnext line"'), encoding="utf-8")
    run(read_project, "read")
    dot = run(read_project, "visualize", "A11Y/SR-03", "--format", "dot").out
    assert '  n0 [label="A11Y/BR-01\\nTwo  spaces next line", ' in dot


def test_color_with_three_hex_digits_is_six_digits_in_dot(project, run):
    # Graphviz reads #rgb only from version 9.0.0
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    assert text.count('color: "#fff2cc"') == 1
    path.write_text(text.replace('color: "#fff2cc"', 'color: "#Fe2"'), encoding="utf-8")
    run(project, "read")
    assert "  style n0 fill:#Fe2\n" in run(project, "visualize", "A11Y/SR-03").out
    dot = run(project, "visualize", "A11Y/SR-03", "--format", "dot").out
    assert 'fillcolor="#FFee22"];' in dot


# Formats and output


def test_markdown_is_mermaid_in_code_block(read_project, run):
    mermaid = run(read_project, "visualize", "A11Y/SR-03").out
    markdown = run(read_project, "visualize", "A11Y/SR-03", "--format", "markdown").out
    assert markdown == f"```mermaid\n{mermaid}```\n"


def test_no_edge_labels_draws_edges_without_field_names(read_project, run):
    mermaid = run(read_project, "visualize", "--no-edge-labels").out
    assert "-->|" not in mermaid
    assert "  n0 --> " in mermaid
    dot = run(read_project, "visualize", "--no-edge-labels", "--format", "dot").out
    assert "fontcolor" not in dot
    assert "label=" not in dot.split(" -> ", 1)[1]


def test_output_writes_file_and_prints_nothing(read_project, run, tmp_path):
    target = tmp_path / "graph.dot"
    result = run(read_project, "visualize", "--format", "dot", "--output", str(target))
    assert (result.code, result.out, result.err) == (0, "", "")
    expected = run(read_project, "visualize", "--format", "dot").out
    assert target.read_bytes() == expected.encode("utf-8")


def test_output_to_missing_folder_ends_with_2(read_project, run, tmp_path):
    result = run(read_project, "visualize", "--output", str(tmp_path / "missing" / "graph.mmd"))
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith("understander: ")


# Errors


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ["--why", "A11Y/SR-01", "--namespace", "A11Y"],
            "--namespace and --type apply only to the view without ID.",
        ),
        (
            ["--what-if", "A11Y/SR-01", "--type", "specification"],
            "--namespace and --type apply only to the view without ID.",
        ),
        (["--depth", "2"], "--depth applies only to the views with ID, --why and --what-if."),
        (["--relation", "derives-from"], "--relation applies only to the view with ID."),
        (
            ["--why", "A11Y/SR-01", "--relation", "derives-from"],
            "--relation applies only to the view with ID.",
        ),
        (
            ["A11Y/SR-01", "--relation", "unknown"],
            (
                "'unknown' is neither the key nor the field name of a relation in "
                "understander.yml. The relations: `understander explain --relations`"
            ),
        ),
        (
            ["--type", "unknown"],
            "The type 'unknown' is not a document type in understander.yml.",
        ),
        (
            ["A11Y/SR-01#ac-1"],
            (
                "A11Y/SR-01#ac-1 is a part of A11Y/SR-01. `understander visualize ID` shows a "
                "whole document, --why and --what-if also a part."
            ),
        ),
        (
            ["A11Y/XX-99"],
            (
                "No document has the ID or the name 'A11Y/XX-99'.\n"
                "Name a document with its ID or with the name of its file without .md, as in a "
                "link.\n"
                "`understander list` shows the IDs of all documents."
            ),
        ),
        (["--with-bindings"], "--with-bindings applies only to --what-if."),
        (["A11Y/SR-01", "--with-bindings"], "--with-bindings applies only to --what-if."),
        (["--why", "A11Y/SR-01", "--with-bindings"], "--with-bindings applies only to --what-if."),
    ],
)
def test_wrong_arguments_end_with_2(read_project, run, args, message):
    result = run(read_project, "visualize", *args)
    assert (result.code, result.out, result.err) == (2, "", message + "\n")


def test_why_and_what_if_of_part_draw_documents_of_its_way(read_project, run):
    # The way starts at the part, the relationships of its document are not on it
    concept = "doc/wiki/concepts/raw/accessibility-concept"
    for args in (("--why", "A11Y/SR-01#clm-1"), ("--what-if", f"{concept}#clm-1")):
        view = json.loads(run(read_project, "visualize", *args, "--json").out)
        assert view["documents"] == ["A11Y/SR-01", concept]


# --with-bindings adds the documents of the why trees of each document in the what-if tree


@pytest.mark.parametrize("options", [[], ["--depth", "1"], ["--tag", "release-1"]])
def test_with_bindings_adds_documents_of_why_of_each_affected_document(read_project, run, options):
    # The options apply to the tree of what-if and to each tree of why
    def documents(*args: str) -> set[str]:
        return set(json.loads(run(read_project, "visualize", *args, "--json").out)["documents"])

    affected = documents("--what-if", "A11Y/SR-01#ac-1", *options)
    expected = set(affected)
    for document in affected:
        expected |= documents("--why", document, *options)
    assert expected > affected
    assert documents("--what-if", "A11Y/SR-01#ac-1", "--with-bindings", *options) == expected


def test_reference_has_view_with_bindings_with_more_documents_than_what_if():
    sizes: dict[str, dict[bool, int]] = {}
    for view in VIEWS:
        request = view["request"]
        if request["view"] == "what-if":
            with_bindings = bool(request.get("with_bindings"))
            key = (request["id"], request.get("depth"))
            sizes.setdefault(key, {})[with_bindings] = len(view["documents"])
    assert any(size[True] > size[False] for size in sizes.values())


# Depth 20 without --depth and the note on a document where a tree is cut off


def test_document_with_cut_off_tree_has_note_line_in_mermaid_and_dot(read_project, run):
    args = ["visualize", "--what-if", "A11Y/BR-01", "--depth", "1"]
    mermaid = run(read_project, *args).out.splitlines()
    assert next(x for x in mermaid if "A11Y/SR-01<br/>" in x).endswith(
        '<br/>#40;cut off at depth 1#41;"]'
    )
    assert "cut off" not in next(x for x in mermaid if "A11Y/SR-03<br/>" in x)
    dot = run(read_project, *args, "--format", "dot").out.splitlines()
    # SR-01 is a frame here, and the note stands in its title
    assert '\\n(cut off at depth 1)"; ' in next(x for x in dot if 'label="A11Y/SR-01\\n' in x)
    assert "cut off" not in next(x for x in dot if 'label="A11Y/SR-03\\n' in x)
    data = json.loads(run(read_project, *args, "--json").out)
    assert data["cut_off"] == ["A11Y/SR-01", "A11Y/SR-02"]


def test_picture_of_about_names_depth_in_note(read_project, run):
    mermaid = run(read_project, "visualize", "A11Y/BR-02", "--depth", "2").out.splitlines()
    assert next(x for x in mermaid if "A11Y/NFR-02<br/>" in x).endswith(
        '<br/>#40;cut off at depth 2#41;"]'
    )


def test_view_with_bindings_names_depth_in_note(read_project, run):
    args = ["visualize", "--what-if", "A11Y/BR-01", "--with-bindings", "--depth", "1"]
    notes = [x for x in run(read_project, *args).out.splitlines() if "cut off" in x]
    assert [x.split('"')[1].split("<br/>")[0] for x in notes] == ["A11Y/SR-01", "A11Y/SR-02"]
    assert all(x.endswith('<br/>#40;cut off at depth 1#41;"]') for x in notes)


def test_document_cut_off_with_each_further_step_in_picture_has_no_note(read_project, run):
    lines = run(read_project, "about", "A11Y/FR-04", "--depth", "2").out.splitlines()
    # BR-01 is cut off below A11Y/SR-01, its further step leads to the concept, which is in the
    # picture through A11Y/SR-01#clm-1
    cut = [line.split("'")[2].split('"')[0].strip() for line in lines if "cut off" in line]
    assert cut == ["A11Y/BR-01"]
    picture = json.loads(run(read_project, "visualize", "A11Y/FR-04", "--depth", "2", "--json").out)
    assert "doc/wiki/concepts/raw/accessibility-concept" in picture["documents"]
    assert picture["cut_off"] == []


def test_wrong_option_all_relations_ends_with_2(read_project, run, capsys):
    with pytest.raises(SystemExit) as info:
        run(read_project, "visualize", "--why", "A11Y/SR-01", "--all-relations")
    assert info.value.code == 2
    assert "--all-relations" in capsys.readouterr().err


def test_format_outside_choices_ends_with_2(read_project, run, capsys):
    with pytest.raises(SystemExit) as info:
        run(read_project, "visualize", "--format", "svg")
    assert info.value.code == 2
    assert "invalid choice: 'svg'" in capsys.readouterr().err


# Each relationship at the document, section or block where it starts and ends

DECISION = "doc/decisions/Buy new washing machine"
LOG = "doc/logs/2026-03-14 Washing machine descaled"


@pytest.fixture(scope="module")
def household(tmp_path_factory):
    root = tmp_path_factory.mktemp("household") / "documentation"
    source = TESTSUITE / "examples" / "household" / "documentation"
    shutil.copytree(source, root, ignore=shutil.ignore_patterns("local"))
    return root


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--why", DECISION + "#reason-1"],
        ["--what-if", LOG + "#observation-2"],
        ["--what-if", LOG + "#observation-2", "--with-bindings"],
    ],
    ids=["all", "why", "what-if", "with-bindings"],
)
def test_relationship_from_part_starts_and_ends_at_its_parts(household, run, args):
    run(household, "read")
    data = json.loads(run(household, "visualize", *args, "--json").out)
    edges = {(e["source"], e["target"]): e["relations"] for e in data["edges"]}
    assert edges[(DECISION + "#reason-1", LOG + "#observation-2")] == ["derives-from"]
    assert {DECISION + "#reason-1", LOG + "#observation-2"} <= set(data["parts"])
    assert (DECISION, LOG) not in edges
    # A relationship inside a document, from a block to a section
    section = DECISION + "#buy-new-washing-machine"
    assert edges[(DECISION + "#reason-3", section)] == ["supports"]
    assert section in data["parts"]
