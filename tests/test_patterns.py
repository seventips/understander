"""Regular expressions that read Markdown, with input that causes backtracking."""

import re

import pytest

from tests.conftest import in_child
from understander import extract

N = 50_000
# A regex that backtracks needs at least quadratic time on these inputs and does not end in
# practice at this size, a linear one ends at once

CASES = {
    "FRONT_MATTER_RE": [
        ("match", "---\n" + ("\n---" + " " * 100 + "x") * (N // 100)),
    ],
    "FENCE_RE": [("match", " " * N + "x"), ("match", " " * N + "`" * N + " " * N + "x\n")],
    "HEADING_RE": [
        ("match", "# " + " \t" * N + "x" + " " * N + "\x00"),
        ("match", "#" + " " * N + "x"),
    ],
    "LIST_ITEM_RE": [("match", " " * N + "1" * N + "x")],
    "BLOCK_ID_RE": [("search", (" ^a" + " " * 100 + "!") * (N // 100))],
    "STANDALONE_ID_RE": [("match", "^" + "a" * N + " " * N + "!")],
    "TABLE_ID_RE": [
        ("findall", (" ^a" + " " * 100 + "!") * (N // 100)),
        ("findall", " ^" + "a" * N + " " * N + "x"),
    ],
    "CHECKBOX_RE": [("match", " " * N + "-" + " " * N + "[x]" + " " * N)],
    "CODE_SPAN_RE": [("findall", "`" + "a" * N), ("findall", "`a" * N)],
    "LINK_RE": [("findall", "[[" + "a" * N), ("findall", "[[" * N)],
    "WRAPPED_RE": [
        ("findall", "(a::" + " " * N + "x"),
        ("findall", "(a" + " " * N + "x"),
        ("findall", "(a " * N),
        ("findall", "[a:: " + "[[b]] " * (N // 6) + "["),
    ],
    "LINE_FIELD_RE": [
        ("match", "a" + " " * N + "x"),
        ("match", " " * N + "- " + "a " * N + "x"),
        ("match", "a::" + " " * N + "x"),
    ],
    "DIGITS_RE": [("fullmatch", "1" * N + "x")],
    "HEADING_PUNCTUATION_RE": [("findall", ":" * N)],
    "JS_WHITESPACE_RE": [("findall", " " * N + "x"), ("findall", " x" * N)],
}


def test_patterns_of_extract_all_have_a_case():
    names = {name for name, value in vars(extract).items() if isinstance(value, re.Pattern)}
    assert names == set(CASES)


@pytest.mark.parametrize(
    ("name", "method", "text"),
    [(name, method, text) for name, cases in CASES.items() for method, text in cases],
    ids=[f"{name}-{i}" for name, cases in CASES.items() for i in range(len(cases))],
)
def test_pattern_with_backtracking_input_ends(name, method, text):
    # The 60 seconds of in_child are only an emergency stop, so that the run fails instead of
    # hanging if the expression does not end
    code = (
        "import sys\nfrom understander import extract\n"
        "text = sys.stdin.buffer.read().decode('utf-8')\n"
        "getattr(getattr(extract, sys.argv[1]), sys.argv[2])(text)\nprint('ended')"
    )
    assert in_child(code, name, method, data=text) == "ended\n"


def test_document_with_backtracking_lines_is_read(demo_project, tmp_path):
    """Covers the lines of a whole document and key_line, whose pattern comes from the key."""
    folder = tmp_path / "discovery" / "features"
    folder.mkdir(parents=True)
    lines = [
        "---",
        "id: A11Y/FR-99",
        "type: functional-requirement",
        "---",
        "# " + " " * N + "x",
        "(applies if::" + " " * N + "x",
        "applies if" + " " * N + "x ^ac-1",
    ]
    (folder / "FR-99.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # The 60 seconds of in_child are only an emergency stop, so that the run fails instead of
    # hanging if an expression does not end
    code = (
        "import sys\nfrom pathlib import Path\nfrom understander import extract\n"
        "from understander.config import load\n"
        "found = extract.extract(Path(sys.argv[1]), load(Path(sys.argv[2])))\n"
        "print(*(d.file for d in found.documents))\n"
        "print(extract.key_line([sys.stdin.read()], 'exists because of'))"
    )
    data = "exists because of" + " " * N + "x"
    output = in_child(code, str(tmp_path), str(demo_project), data=data)
    assert output == "discovery/features/FR-99.md\n1\n"


@pytest.mark.parametrize("text", ["!" * N + "a", "a!" * N, " \t" * N + "x"])
def test_word_gap_pattern_of_index_with_backtracking_input_ends(text):
    # The comparison form of each line of a document in the index. The 60 seconds of
    # in_child are only an emergency stop.
    code = (
        "import sys\nfrom understander import cache\n"
        "text = sys.stdin.buffer.read().decode('utf-8')\n"
        "cache.WORD_GAP_RE.sub(' ', text)\nprint('ended')"
    )
    assert in_child(code, data=text) == "ended\n"
