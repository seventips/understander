"""join."""

import json
import re

import pytest

from tests.test_links import symlink
from understander.config import RESERVED, RESERVED_BLOCK_TYPES

# A commented-out reserved entry of the scaffold, such as "  # decision: { ... }"
RESERVED_ENTRY_RE = re.compile(r"  # [a-z-]+: \{ .* \}")
# The output of join with the next step
CREATED = (
    "created: understander.yml\n"
    "Next: adapt understander.yml to the documents, check it with `understander explain`, create "
    "the folders with `understander create-folders` and read the documents with "
    "`understander read`.\n"
)
EXISTS = (
    "understander.yml exists and stays unchanged. `understander join --force` replaces it with "
    "the scaffold.\n"
)


def test_join_in_empty_folder_creates_only_configuration(tmp_path, run):
    result = run(tmp_path, "join")
    assert (result.code, result.out, result.err) == (0, CREATED, "")
    assert [p.name for p in tmp_path.iterdir()] == ["understander.yml"]


def test_scaffold_loads_without_message(tmp_path, run):
    run(tmp_path, "join")
    result = run(tmp_path, "explain", "--json")
    assert (result.code, result.err) == (0, "")
    data = json.loads(result.out)
    assert list(data["document_types"]) == ["note"]
    assert list(data["block_types"]) == ["point"]
    assert list(data["relations"]) == ["refers-to"]


# The scaffold has the reserved block types and relations as commented-out lines with their
# meaning


def test_scaffold_has_reserved_entries_as_comments_with_meaning(tmp_path, run):
    run(tmp_path, "join")
    lines = (tmp_path / "understander.yml").read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if RESERVED_ENTRY_RE.fullmatch(line)]
    keys = [line.split(":")[0].removeprefix("  # ") for line in entries]
    assert keys == [*RESERVED_BLOCK_TYPES, *RESERVED]
    assert lines[lines.index(entries[0]) - 1] == "  # A decision that has been made."
    assert "  # decision: { abbreviation: decision }" in entries
    assert "  # out-of-scope: { abbreviation: outofscope }" in entries
    assert "  # derives-from: { field: derives from }" in entries
    derives = lines.index("  # derives-from: { field: derives from }")
    assert lines[derives - 1] == (
        "  # why: yes, what-if: yes. The source exists because the target exists."
    )
    supersedes = lines.index("  # supersedes: { field: supersedes }")
    assert lines[supersedes - 1] == (
        "  # why: no, what-if: no, target only a whole document. The source takes the place of the "
        "target."
    )
    opposes = lines.index("  # opposes: { field: opposes }")
    assert lines[opposes - 2 : opposes] == [
        (
            "  # why: no, what-if: yes, only between parts. The source is an argument against the "
            "statement in"
        ),
        "  # the target.",
    ]


def test_scaffold_lines_stay_below_100_characters(tmp_path, run):
    run(tmp_path, "join")
    lines = (tmp_path / "understander.yml").read_text(encoding="utf-8").splitlines()
    assert max(len(line) for line in lines) < 100


def test_scaffold_without_comment_marks_of_reserved_entries_uses_them_all(tmp_path, run):
    run(tmp_path, "join")
    path = tmp_path / "understander.yml"
    text = path.read_text(encoding="utf-8")
    lines = [
        line.replace("  # ", "  ", 1) if RESERVED_ENTRY_RE.fullmatch(line) else line
        for line in text.splitlines()
    ]
    assert sum(a != b for a, b in zip(text.splitlines(), lines, strict=True)) == 19
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = run(tmp_path, "explain")
    assert (result.code, result.err) == (0, "")
    assert "Reserved" not in result.out
    data = json.loads(run(tmp_path, "explain", "--json").out)
    assert list(data["block_types"]) == [*RESERVED_BLOCK_TYPES, "point"]
    assert list(data["relations"]) == [*RESERVED, "refers-to"]
    assert (data["unused_reserved_block_types"], data["unused_reserved_relations"]) == ({}, {})
    assert run(tmp_path, "read").err == ""
    assert run(tmp_path, "check").out == "No findings.\n"


# A document written after the example in the scaffold is found after read, through the CLI;
# through the MCP server in tests/test_mcp.py


def test_document_after_example_of_scaffold_is_read_and_found(tmp_path, run):
    run(tmp_path, "join")
    notes = tmp_path / "notes" / "TEAM"
    notes.mkdir(parents=True)
    (notes / "N-01.md").write_text(
        "---\nid: TEAM/N-01\ntitle: First note\n---\n\nA point. ^pt-1\n", encoding="utf-8"
    )
    (notes / "N-02.md").write_text(
        '---\nid: TEAM/N-02\nrefers to:\n  - "[[TEAM/N-01]]"\n---\n\n'
        "Another point. (refers to:: [[TEAM/N-01#^pt-1]]) ^pt-1\n",
        encoding="utf-8",
    )
    assert run(tmp_path, "read").code == 0
    assert run(tmp_path, "check").out == "No findings.\n"
    query = "SELECT ?t WHERE { <TEAM/N-02> o:refers-to ?t } ORDER BY ?t"
    assert run(tmp_path, "ask", query).out == "| t |\n|---|\n| TEAM/N-01 |\n"


def test_existing_configuration_stays_unchanged(tmp_path, run):
    config = tmp_path / "understander.yml"
    config.write_bytes(b"# own configuration\r\nlanguage: en\r\n")
    result = run(tmp_path, "join")
    # The output names `understander join --force`, with exit code 0
    assert (result.code, result.out, result.err) == (0, EXISTS, "")
    assert config.read_bytes() == b"# own configuration\r\nlanguage: en\r\n"


@pytest.mark.parametrize(
    "content",
    [
        b'\xef\xbb\xbf{\r\n    "mcpServers": {}\r\n}\r\n',
        b'{"mcpServers": {"other": {"command": "other-mcp"}}}',
        b"{",
        b"\xff\xfe{}",
    ],
    ids=["bom-crlf", "other-server", "broken", "not-utf-8"],
)
def test_existing_mcp_json_stays_byte_identical(tmp_path, run, content):
    """The team sets up the MCP server itself."""
    (tmp_path / ".mcp.json").write_bytes(content)
    result = run(tmp_path, "join")
    assert (result.code, result.out, result.err) == (0, CREATED, "")
    assert (tmp_path / ".mcp.json").read_bytes() == content


def test_second_join_says_that_file_stays_and_changes_nothing(tmp_path, run):
    run(tmp_path, "join")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    result = run(tmp_path, "join")
    assert (result.code, result.out, result.err) == (0, EXISTS, "")
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


# Errors


def test_configuration_outside_project_ends_with_2_and_changes_no_file(tmp_path, run):
    project, outside = tmp_path / "project", tmp_path / "outside.yml"
    project.mkdir()
    outside.write_text("language: en\n", encoding="utf-8")
    symlink(project / "understander.yml", outside)
    result = run(project, "join")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith("understander.yml leads to ")
    assert "outside the project folder" in result.err
    assert outside.read_text(encoding="utf-8") == "language: en\n"
    assert [p.name for p in project.iterdir()] == ["understander.yml"]


def test_read_without_configuration_points_to_join_and_ends_with_2(tmp_path, run):
    result = run(tmp_path, "read")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        f"understander.yml not found in {tmp_path}. Run understander in the project folder. "
        "For a new project, start with `understander join`.\n"
    )
