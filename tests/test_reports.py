"""list, tags, search and stats."""

import json
import os
import shutil
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime

import pytest

from tests.conftest import DOCUMENTATION, EXPECTED, TESTSUITE, in_child, index_rows, request_id
from understander import cache
from understander.cli import main

LIST = json.loads((EXPECTED / "list.json").read_text(encoding="utf-8"))
TAGS = json.loads((EXPECTED / "tags.json").read_text(encoding="utf-8"))
SEARCH = json.loads((EXPECTED / "search.json").read_text(encoding="utf-8"))
STATS = json.loads((EXPECTED / "stats.json").read_text(encoding="utf-8"))
HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"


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


def notes_project(folder, files, label="Note"):
    """Project with the document type note under notes/ and the files, by name and text."""
    (folder / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        f"document_types: {{note: {{label: {label}, path: notes}}}}\n",
        encoding="utf-8",
    )
    (folder / "notes").mkdir()
    for name, text in files.items():
        (folder / "notes" / name).write_text(text, encoding="utf-8")
    return folder


def options(request: dict) -> list[str]:
    """Options of a request in the reference files, each list value as repeated option."""
    args = []
    for key, value in request.items():
        if key in {"term", "pattern"}:
            continue
        option = "--" + key.replace("_", "-")
        for item in value if isinstance(value, list) else [value]:
            args += [option, item]
    return args


# Reference data under testsuite/examples/requirements/expected/


@pytest.mark.parametrize("case", LIST, ids=lambda c: request_id(c["request"]))
def test_list_json_matches_reference(demo, run, case):
    result = run(demo, "list", *options(case["request"]), "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == case["result"]


def test_tags_json_matches_reference(demo, run):
    assert json.loads(run(demo, "tags", "--json").out) == TAGS


@pytest.mark.parametrize("case", SEARCH, ids=lambda c: request_id(c["request"]))
def test_search_json_matches_reference(demo, run, case):
    request = case["request"]
    result = run(demo, "search", request["term"], *options(request), "--json")
    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == case["result"]


@pytest.mark.parametrize("case", STATS, ids=lambda c: request_id(c["request"]))
def test_stats_json_matches_reference_and_names_time_of_read(demo, run, case):
    data = json.loads(run(demo, "stats", *options(case["request"]), "--json").out)
    [reading] = index_rows(demo, "reading")
    assert data.pop("read_at") == reading["read_at"]
    assert data == case["result"]
    # The keys under by_... stand in the order of the text, types and block types by label
    for key, value in case["result"].items():
        if isinstance(value, dict):
            assert list(data[key]) == list(value), key


# list and tags in the household


def test_list_with_type_and_tag_names_the_two_logs_of_the_washing_machine(household, run):
    result = run(household, "list", "--type", "maintenance-log", "--tag", "washing-machine")
    # Documents without id appear with their names
    assert [line.split(" | ")[0] for line in result.out.splitlines()[2:]] == [
        "| 2026-03-14 Washing machine descaled",
        "| 2026-09-20 Washing machine descaled",
    ]


def test_list_values_with_comma_are_the_same_as_repeated_option(household, run):
    with_comma = run(household, "list", "--tag", "heating,washing-machine", "--json").out
    repeated = run(household, "list", "--tag", "heating", "--tag", " washing-machine", "--json").out
    assert with_comma == repeated
    assert len(json.loads(with_comma)) == 3


def test_list_different_options_apply_together(household, run):
    result = run(household, "list", "--type", "instruction", "--tag", "heating", "--json")
    assert (result.code, json.loads(result.out)) == (0, [])


def test_list_group_by_tag_names_document_with_two_tags_in_both_groups(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("---\ntags: [x, y]\n---\n# A\n", encoding="utf-8")
    (tmp_path / "notes" / "b.md").write_text("# B\n", encoding="utf-8")
    run(tmp_path, "read")
    groups = json.loads(run(tmp_path, "list", "--group-by", "tag", "--json").out)
    assert [(g["group"], [d["id"] for d in g["documents"]]) for g in groups] == [
        ("x", ["doc/notes/a"]),
        ("y", ["doc/notes/a"]),
        (None, ["doc/notes/b"]),
    ]
    assert run(tmp_path, "list", "--group-by", "tag").out.splitlines()[:3] == [
        "## x (1)",
        "",
        # No document has an owner, and tag is no column
        "| id | type | title |",
    ]
    assert "## (none) (1)" in run(tmp_path, "list", "--group-by", "tag").out.splitlines()


# Columns, groups and messages of list and tags


def test_list_in_household_leaves_out_owner_and_column_of_groups(household, run):
    assert run(household, "list").out.splitlines()[0] == "| id | type | title |"
    lines = run(household, "list", "--group-by", "type").out.splitlines()
    assert lines[:3] == ["## Decision (1)", "", "| id | title |"]
    assert all(line in ("| id | title |", "") for line in lines if "id" in line)
    documents = json.loads(run(household, "list", "--json").out)
    assert all({"type", "owner"} <= set(document) for document in documents)
    groups = json.loads(run(household, "list", "--group-by", "type", "--json").out)
    assert all("type" in document for group in groups for document in group["documents"])


@pytest.mark.parametrize(
    ("by", "header"),
    [
        ("owner", "| id | type | title |"),
        ("type", "| id | title | owner |"),
        # Each table has the same columns, also the group without owner
        ("namespace", "| id | type | title | owner |"),
    ],
)
def test_list_group_by_gives_each_table_the_same_columns(demo, run, by, header):
    lines = run(demo, "list", "--group-by", by).out.splitlines()
    headers = {line for line in lines if line.startswith("| id")}
    assert headers == {header}


def test_list_group_by_type_sorts_groups_by_label(demo, run):
    groups = json.loads(run(demo, "list", "--group-by", "type", "--json").out)
    labels = [g["documents"][0]["type_label"] for g in groups]
    assert labels == sorted(labels)


@pytest.mark.parametrize("terminal", [False, True])
def test_list_group_by_type_text_names_label_and_count_above_each_table(
    demo, run, monkeypatch, terminal
):
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: terminal)
    result = run(demo, "list", "--group-by", "type")
    assert (result.code, result.err) == (0, "")
    lines = result.out.splitlines()
    # In a terminal the heading stands right above the header of the table, in a pipe as
    # Markdown heading with an empty line between
    above = 1 if terminal else 2
    headings = [
        lines[i - above].removeprefix("## ")
        for i, line in enumerate(lines)
        # Without the column type, which the list is split by
        if line.replace("|", " ").split() == ["id", "title", "owner"]
    ]
    assert headings == [
        "Architecture decision (1)",
        "Business goal (2)",
        "Concept (1)",
        "Functional requirement (4)",
        "Non-functional requirement (2)",
        "Specification (4)",
        "Stakeholder requirement (4)",
    ]


def test_list_group_by_outside_choices_ends_with_2(demo, run, capsys):
    with pytest.raises(SystemExit) as info:
        run(demo, "list", "--group-by", "file")
    assert info.value.code == 2
    assert "'file'" in capsys.readouterr().err


def test_tag_equal_to_type_key_is_shown_and_sorted_as_tag(tmp_path, run):
    # The type note has the label Zettel, which sorts before m; the tag note stays note
    notes_project(
        tmp_path,
        {
            "a.md": "---\ntags: [m]\n---\n# A\n",
            "b.md": "---\ntags: [note]\n---\n# B\n",
            "c.md": "# C\n",
        },
        label="Zettel",
    )
    run(tmp_path, "read")
    groups = json.loads(run(tmp_path, "list", "--group-by", "tag", "--json").out)
    assert [g["group"] for g in groups] == ["m", "note", None]
    lines = run(tmp_path, "list", "--group-by", "tag").out.splitlines()
    assert [line for line in lines if line.startswith("## ")] == [
        "## m (1)",
        "## note (1)",
        "## (none) (1)",
    ]
    assert list(json.loads(run(tmp_path, "stats", "--json").out)["by_tag"]) == ["m", "note"]
    out = run(tmp_path, "stats").out
    tag_table = out[out.index("## Documents by tag") :].splitlines()
    assert tag_table[2:6] == ["| tag | documents |", "|---|---|", "| m | 1 |", "| note | 1 |"]


def test_namespace_of_id_with_two_slashes_is_part_before_last_slash(tmp_path, run):
    notes_project(tmp_path, {"a.md": "---\nid: TEAM/sub/N-01\n---\n# A\n", "b.md": "# B\n"})
    run(tmp_path, "read")
    groups = json.loads(run(tmp_path, "list", "--group-by", "namespace", "--json").out)
    assert [(g["group"], len(g["documents"])) for g in groups] == [("TEAM/sub", 1), (None, 1)]
    assert json.loads(run(tmp_path, "stats", "--json").out)["by_namespace"] == {"TEAM/sub": 1}


def test_tags_in_household_counts_each_tag_and_documents_without_tag(household, run):
    assert run(household, "tags").out == (
        "| tag | documents |\n|---|---|\n| heating | 1 |\n| washing-machine | 2 |\n| (none) | 6 |\n"
    )
    assert json.loads(run(household, "tags", "--json").out) == {
        "tags": [{"tag": "heating", "documents": 1}, {"tag": "washing-machine", "documents": 2}],
        "untagged": 6,
    }


@pytest.mark.parametrize("command", ["list", "search"])
def test_unknown_type_ends_with_2(demo, run, command):
    args = ["error"] if command == "search" else []
    result = run(demo, command, *args, "--type", "functional-requirement,unknown")
    assert (result.code, result.out) == (2, "")
    assert result.err == "The type 'unknown' is not a document type in understander.yml.\n"


@pytest.mark.parametrize(("command", "args"), [("list", ["--tag", "x"]), ("search", ["nowhere"])])
def test_empty_result_says_no_results_and_json_is_empty_list(demo, run, command, args):
    result = run(demo, command, *args)
    assert (result.code, result.out) == (0, "No results.\n")
    assert json.loads(run(demo, command, *args, "--json").out) == []


def test_list_in_terminal_prints_aligned_columns(demo, run, monkeypatch):
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    lines = run(demo, "list", "--namespace", "doc/wiki").out.splitlines()
    # The concept has no owner, so the column is left out
    assert lines[0].split() == ["id", "type", "title"]
    assert lines[2].split() == [
        "accessibility-concept",
        "Concept",
        "Accessibility",
        "concept",
    ]


def test_list_without_id_has_no_namespace(demo, run):
    groups = json.loads(run(demo, "list", "--group-by", "namespace", "--json").out)
    assert [(g["group"], len(g["documents"])) for g in groups] == [("A11Y", 17), (None, 1)]


# search


def test_search_in_household_finds_log_and_decision_with_lines(household, run):
    # Sorted by name; a title equal to the name is left out
    assert run(household, "search", "Seal").out == (
        '2026-09-20 Washing machine descaled "Washing machine descaled on 2026-09-20"\n'
        "  12: - The door seal is torn at one spot at the top. ^observation-2\n"
        "Buy new washing machine\n"
        "  8: - The door seal would have to be replaced as well. "
        "(based on:: [[2026-09-20 Washing machine descaled#^observation-2]]) "
        "(speaks for:: [[#Buy new washing machine]]) ^reason-2\n"
    )


@pytest.fixture(params=[True, False], ids=["full-text-index", "every-line"])
def found_by_search(request, tmp_path, run, monkeypatch) -> Callable[[str, str], bool]:
    """Whether search finds the term in a document with the text, with and without the
    full-text index. The full-text index finds only whole words; without it the word rule
    decides alone."""
    if not request.param:
        monkeypatch.setattr(cache, "FTS_TABLE", "CREATE VIRTUAL TABLE lines_fts USING missing(f)")

    def found(text: str, term: str) -> bool:
        notes_project(tmp_path, {"a.md": text})
        run(tmp_path, "read")
        # -- ends the options, so that a word may start with a hyphen
        return bool(json.loads(run(tmp_path, "search", "--json", "--", term).out))

    return found


WORDS = "# A\n\nDas ATS-Modul und recruiting-ats.\n\nMandatsannahme in NS/x an der Straße.\n"


@pytest.mark.parametrize(
    ("text", "term", "found"),
    [
        (WORDS, "ATS", True),
        (WORDS, "ats-modul", True),
        (WORDS, "modul", True),
        (WORDS, "Mandat", False),
        (WORDS, "Mandatsannahme", True),
        (WORDS, "recruiting", True),
        (WORDS, "-ats", True),
        (WORDS, "NS/", True),
        (WORDS, "strasse", True),
        # An end of the term that is no word character needs no boundary
        ("# A\n\nSiehe NS/\n", "NS/", True),
        # _ is a word character, so _x does not start a word inside a_x
        ("# A\n\na_x\n", "_x", False),
        # Each boundary depends on the character at its own end of the term
        ("# A\n\nbox-ray\n", "x-ray", False),
        ("# A\n\nBR-12\n", "BR-1", False),
        # With * at the end also words that begin like this, but no word that only contains it
        (WORDS, "Mandat*", True),
        (WORDS, "mandatsannahme*", True),
        (WORDS, "datsannahme*", False),
        (WORDS, "recruit*", True),
        (WORDS, "ATS-M*", True),
        (WORDS, "stras*", True),
        ("# A\n\nBR-12\n", "BR-1*", True),
        ("# A\n\nDie Waschmaschine entkalken\n", "maschine entk*", False),
        ("# A\n\nDie Waschmaschine entkalken\n", "waschmaschine entk*", True),
    ],
)
def test_search_finds_whole_words_in_any_case(found_by_search, text, term, found):
    assert found_by_search(text, term) is found


@pytest.mark.parametrize(
    ("term", "found"), [("Zielbild", True), ("N-12", True), ("Ziel", False), ("N-1", False)]
)
def test_search_finds_term_in_title_or_short_form_outside_text(tmp_path, run, term, found):
    notes_project(tmp_path, {"a.md": "---\nid: N-12\ntitle: Zielbild\n---\nText\n"})
    run(tmp_path, "read")
    hits = json.loads(run(tmp_path, "search", "--json", term).out)
    assert [(h["id"], h["matches"]) for h in hits] == ([("N-12", [])] if found else [])


def test_search_of_document_whose_title_is_its_id_names_id_once(tmp_path, run):
    notes_project(tmp_path, {"a.md": "---\nid: N-1\n---\nein wort\n"})
    run(tmp_path, "read")
    assert run(tmp_path, "search", "wort").out == "N-1\n  4: ein wort\n"


def test_search_reads_text_outside_blocks_and_not_front_matter(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_bytes(
        "﻿---\r\ntags: [Wort]\r\n---\r\n# Ä\r\n\r\nEin Wort im Text.\r\n".encode()
    )
    run(tmp_path, "read")
    hits = json.loads(run(tmp_path, "search", "wort", "--json").out)
    assert hits == [
        {
            "id": "doc/notes/a",
            "title": "Ä",
            "type": "note",
            "file": "notes/a.md",
            "matches": [{"line": 6, "text": "Ein Wort im Text."}],
        }
    ]
    assert json.loads(run(tmp_path, "search", "ä", "--json").out)[0]["matches"] == [
        {"line": 4, "text": "# Ä"}
    ]


def test_search_after_file_changed_or_deleted_finds_text_of_last_read(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    path = tmp_path / "notes" / "a.md"
    path.write_text("# Apfel\n\nApfel im Text.\n", encoding="utf-8")
    run(tmp_path, "read")
    matches = [{"line": 1, "text": "# Apfel"}, {"line": 3, "text": "Apfel im Text."}]
    path.write_bytes(b"# Birne\n\nBirne \xff\n")
    result = run(tmp_path, "search", "apfel", "--json")
    assert json.loads(result.out)[0]["matches"] == matches
    assert "changed: notes/a.md" in result.err
    path.unlink()
    result = run(tmp_path, "search", "apfel", "--json")
    assert json.loads(result.out)[0]["matches"] == matches
    assert "deleted: notes/a.md" in result.err


@pytest.mark.parametrize("term", [" ", "*", " * "])
def test_search_with_empty_word_ends_with_2(demo, run, term):
    result = run(demo, "search", term)
    assert (result.code, result.err) == (2, "The word to find is empty.\n")


# search with a star and the hint after no results


def test_search_with_star_in_household_finds_words_that_begin_like_this(household, run):
    result = run(household, "search", "descal*", "--json")
    assert (result.code, result.err) == (0, "")
    # The decision has the word in the text of a link to the log
    assert [hit["id"] for hit in json.loads(result.out)] == [
        "doc/decisions/Buy new washing machine",
        "doc/instructions/Descale washing machine",
        "doc/logs/2026-03-14 Washing machine descaled",
        "doc/logs/2026-09-20 Washing machine descaled",
    ]


def test_search_without_results_names_word_with_star_on_stderr(household, run):
    result = run(household, "search", "descal")
    assert (result.code, result.out) == (0, "No results.\n")
    # The hint stands after an empty line, like the hints of why
    assert result.err == (
        "\n`search` finds whole words. "
        '`understander search "descal*"` finds words that begin like this.\n'
    )
    # stdout of --json stays the same
    result = run(household, "search", "descal", "--json")
    assert (result.code, result.out) == (0, "[]\n")
    assert "descal*" in result.err


@pytest.mark.parametrize(
    ("term", "args"),
    [
        # Words that begin like this are found already, or the end of the word has no boundary
        ("descal*", ["--tag", "heating"]),
        ("NS/", []),
        ("Kühlschrank-", []),
        # A hit
        ("descale", []),
    ],
)
def test_search_hint_only_without_results_and_with_boundary_at_end(household, run, term, args):
    result = run(household, "search", term, *args)
    assert (result.code, result.err) == (0, "")


@pytest.mark.parametrize(("term", "hint"), [("descal", True), ("descal*", False)])
def test_search_tool_without_results_gives_hint_before_result(household, run, term, hint):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    result = call(household, "search", {"term": term, "tag": ["heating"]})
    expected = run(household, "search", term, "--tag", "heating", "--json")
    assert texts(result) == [expected.err.strip()] * hint + [expected.out]
    assert ("descal*" in texts(result)[0]) is hint


def test_word_pattern_with_long_input_ends_without_match():
    # The 60 seconds of in_child are only an emergency stop, so that the run fails instead of
    # hanging if the expression does not end
    code = (
        "import sys\nfrom understander import reports\n"
        "text = sys.stdin.buffer.read().decode('utf-8')\n"
        "print(reports.word_pattern(sys.argv[1]).search(text))"
    )
    assert in_child(code, "a" * 50 + "b", data=("a" * 50 + " ") * 2000) == "None\n"


# stats


def test_stats_in_household_counts_documents_by_type(household, run):
    data = json.loads(run(household, "stats", "--json").out)
    assert data["by_type"] == {
        "decision": 1,
        "instruction": 4,
        "maintenance-log": 3,
        "note": 1,
    }
    assert (data["documents"], data["untagged"], data["by_namespace"]) == (9, 6, {})


def test_stats_text_has_counts_groups_and_time_of_read(household, run):
    out = run(household, "stats").out
    for line in (
        "documents: 9",
        "## Documents by type",
        "| Instruction | 4 |",
        "## Documents by namespace",
        "## Documents by tag",
        "| (none) | 6 |",
        "## Blocks by block type",
        "| Observation | 6 |",
        "## Relationships by relation",
        "| performed-per | performed per | 3 |",
    ):
        assert line in out.splitlines()
    assert out.splitlines()[-1].startswith("read at: 20")


@pytest.mark.parametrize("terminal", [False, True])
def test_stats_text_of_demo_has_counts_and_header_of_each_table(demo, run, monkeypatch, terminal):
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: terminal)
    result = run(demo, "stats")
    assert (result.code, result.err) == (0, "")
    # The words of each line, the same for the Markdown table and the aligned columns
    lines = [line.replace("|", " ").split() for line in result.out.splitlines()]
    assert lines[:3] == [["documents:", "18"], ["blocks:", "32"], ["relationships:", "39"]]
    for words in (
        ["type", "documents"],
        ["namespace", "documents"],
        ["A11Y", "17"],
        ["owner", "documents"],
        ["business", "10"],
        ["tag", "documents"],
        ["block", "type", "blocks"],
        ["relation", "field", "relationships"],
    ):
        assert words in lines


# Blocks, tags and the time of the last read in stats


def test_stats_names_blocks_after_documents_and_time_of_read_in_local_time(household, run):
    lines = run(household, "stats").out.splitlines()
    assert lines[:3] == ["documents: 9", "blocks: 23", "relationships: 13"]
    data = json.loads(run(household, "stats", "--json").out)
    assert list(data)[:3] == ["documents", "blocks", "relationships"]
    assert data["blocks"] == 23
    # --json keeps UTC, the text shows the same moment in local time with its offset
    utc = datetime.fromisoformat(data["read_at"])
    assert utc.utcoffset().total_seconds() == 0
    shown = datetime.fromisoformat(lines[-1].removeprefix("read at: "))
    assert shown == utc
    assert shown.utcoffset() == utc.astimezone().utcoffset()
    assert lines[-1] == "read at: " + utc.astimezone().isoformat(timespec="seconds")


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset exists only on Unix")
def test_stats_shows_time_of_read_with_offset_of_local_time_zone(household, run):
    # A time zone three hours east of UTC, in the POSIX form with the sign reversed
    before = os.environ.get("TZ")
    os.environ["TZ"] = "XYZ-3"
    time.tzset()
    try:
        line = run(household, "stats").out.splitlines()[-1]
    finally:
        if before is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = before
        time.tzset()
    assert line.endswith("+03:00")


def test_stats_counts_blocks_also_without_block_type_and_with_tag_only_those_of_tagged(
    tmp_path, run
):
    notes_project(
        tmp_path,
        {
            "a.md": "---\ntags: [x]\n---\n# A\n\nOne ^a-1\n\nTwo ^a-2\n",
            "b.md": "# B\n\nThree ^b-1\n",
        },
    )
    run(tmp_path, "read")
    data = json.loads(run(tmp_path, "stats", "--json").out)
    # The project has no block type, so by_block_type counts none of the blocks
    assert (data["blocks"], data["by_block_type"]) == (3, {})
    assert json.loads(run(tmp_path, "stats", "--tag", "x", "--json").out)["blocks"] == 2


def test_stats_with_tag_counts_relationship_with_both_ends_tagged(household, run):
    data = json.loads(run(household, "stats", "--tag", "washing-machine", "--json").out)
    # The two logs follow an instruction without tag, so no relationship counts
    assert (data["documents"], data["blocks"], data["relationships"], data["by_block_type"]) == (
        2,
        4,
        0,
        {"claim": 4},
    )


# MCP


def test_tools_return_json_of_the_commands(demo, run):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    for tool, arguments, args in (
        (
            "list",
            {"type": ["specification"], "group_by": "tag"},
            ["list", "--type", "specification", "--group-by", "tag"],
        ),
        ("tags", {}, ["tags"]),
        (
            "search",
            {"term": "error", "namespace": ["A11Y"]},
            ["search", "error", "--namespace", "A11Y"],
        ),
    ):
        assert texts(call(demo, tool, arguments)) == [run(demo, *args, "--json").out]
    stats = json.loads(texts(call(demo, "stats", {"tag": ["release-1"]}))[0])
    assert stats == json.loads(run(demo, "stats", "--tag", "release-1", "--json").out)


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        (
            "list",
            {"group_by": "file"},
            "The argument group_by of list must be one of: type, namespace, owner, tag.",
        ),
        ("search", {"term": ""}, "The word to find is empty."),
        ("list", {"type": ["x"]}, "The type 'x' is not a document type in understander.yml."),
    ],
)
def test_tool_with_invalid_argument_gives_error_result(demo, tool, arguments, message):
    from tests.test_mcp import call, texts  # noqa: PLC0415 - the client of mcp starts slowly

    result = call(demo, tool, arguments)
    assert (result.is_error, texts(result)) == (True, [message])


# Lines with word boundaries of several kinds, for the preselection by the full-text index
TRICKY = (
    "Das ATS-Modul läuft.\n"
    "recruiting-ats und Mandatsannahme\n"
    "Kurzform NS/2, dazu NS/ allein\n"
    "Die Straße ist breit. STRASSE\n"
    "Größe_1 und größe, aber nicht größe_2\n"
    "Pfad a/b/c und -modul\n"
    "x \U0001e922\U0001e923 y und Ünïcödé\n"
    'AND OR NOT NEAR "zitiert"\n'
    "  ...  \n"
)
TERMS = [
    "ATS",
    "ats-modul",
    "NS/",
    "-modul",
    "strasse",
    "Straße",
    "größe_1",
    "größe",
    "/",
    "b/c",
    "\U0001e922\U0001e923",
    "ünïcödé",
    "...",
    "modul läuft",
    "Kurzform  NS",
    "NOT",
    "near",
    '"zitiert"',
    "a*",
    "Mandat*",
    "Straß*",
    "größe_*",
    "ATS-*",
    "NS/*",
    "modul l*",
    "fehlt",
]


def search_all(folder, run) -> dict[str, list]:
    return {term: json.loads(run(folder, "search", "--json", "--", term).out) for term in TERMS}


def lines_found(hits: list) -> list[int]:
    return [m["line"] for hit in hits for m in hit["matches"]]


def test_search_with_full_text_index_finds_same_lines_as_check_of_every_line(tmp_path, run):
    notes_project(tmp_path, {"a.md": TRICKY})
    run(tmp_path, "read")
    with_index = search_all(tmp_path, run)
    assert lines_found(with_index["ATS"]) == [1, 2]
    assert lines_found(with_index["strasse"]) == [4]
    assert lines_found(with_index["größe"]) == [5]
    assert lines_found(with_index["NOT"]) == [8]
    assert lines_found(with_index["fehlt"]) == []
    # With * the full-text index searches the last word as a prefix
    assert lines_found(with_index["Mandat*"]) == [2]
    assert lines_found(with_index["Straß*"]) == [4]
    assert lines_found(with_index["größe_*"]) == [5]
    assert lines_found(with_index["ATS-*"]) == [1]
    assert lines_found(with_index["modul l*"]) == [1]
    with closing(sqlite3.connect(tmp_path / ".understander/local/index.sqlite")) as con:
        con.execute("DROP TABLE lines_fts")
    assert search_all(tmp_path, run) == with_index


def test_search_in_index_written_without_fts5_finds_same_lines(tmp_path, run, monkeypatch):
    notes_project(tmp_path, {"a.md": TRICKY})
    run(tmp_path, "read")
    with_index = search_all(tmp_path, run)
    monkeypatch.setattr(cache, "FTS_TABLE", "CREATE VIRTUAL TABLE lines_fts USING missing(form)")
    run(tmp_path, "read")
    with closing(sqlite3.connect(tmp_path / ".understander/local/index.sqlite")) as con:
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master")}
    assert "lines_fts" not in tables
    assert search_all(tmp_path, run) == with_index


@pytest.fixture(scope="module")
def labelled(tmp_path_factory):
    """Document types and block types whose labels sort otherwise than their keys."""
    root = tmp_path_factory.mktemp("labelled")
    (root / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types:\n"
        "  a: {label: Zed, path: a}\n"
        "  b: {label: Alpha, path: b}\n"
        "block_types:\n"
        "  aa: {abbreviation: aa, label: Zeta}\n"
        "  zz: {abbreviation: zz, label: Beta}\n",
        encoding="utf-8",
    )
    for name, text in {
        "a/one": "---\nowner: Kim\n---\n# One\n\n- x.y text ^aa-1\n- Two ^zz-1\n",
        "b/two": "# Two\n\n- Three ^zz-2\n",
    }.items():
        path = root / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(root)
        assert main(["read"]) == 0
    return root


def test_list_by_type_sorts_groups_by_label_and_leaves_missing_owner_empty(labelled, run):
    assert run(labelled, "list", "--group", "type").out == (
        "## Alpha (1)\n\n| id | title | owner |\n|---|---|---|\n| two | Two |  |\n\n"
        "## Zed (1)\n\n| id | title | owner |\n|---|---|---|\n| one | One | Kim |\n"
    )


def test_stats_sorts_types_and_block_types_by_label(labelled, run):
    data = json.loads(run(labelled, "stats", "--json").out)
    assert (list(data["by_type"]), list(data["by_block_type"])) == (["b", "a"], ["zz", "aa"])
    out = run(labelled, "stats").out
    assert "| type | documents |\n|---|---|\n| Alpha | 1 |\n| Zed | 1 |\n" in out
    assert "| block type | blocks |\n|---|---|\n| Beta | 2 |\n| Zeta | 1 |\n" in out


@pytest.mark.parametrize(
    ("term", "hint"),
    [("q.y", True), ("zq_", True), ("zq.", False)],
    ids=["letter-at-end", "underscore-at-end", "boundary-at-end"],
)
def test_search_without_results_gives_hint_only_if_term_ends_in_word(labelled, run, term, hint):
    result = run(labelled, "search", term)
    words = (
        f'\n`search` finds whole words. `understander search "{term}*"` finds words that begin '
        "like this.\n"
    )
    assert (result.code, result.out, result.err) == (0, "No results.\n", words if hint else "")
