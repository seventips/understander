"""Warnings in check."""

import json

import pytest

HEAD = "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
TYPES = """\
document_types:
  # Notes of the team
  note: {label: Note, path: notes, prefix: NT, description: Short notes.}
  "log":
    label: Log
    path: logs
  memo: {label: Memo, path: memos, prefix: nt}
"""


@pytest.fixture
def project(tmp_path):
    def write(config: str):
        (tmp_path / "understander.yml").write_text(HEAD + config, encoding="utf-8")
        return tmp_path

    return write


def check(run, root, *args: str):
    assert run(root, "read").code == 0
    return run(root, "check", *args)


# Warnings in check


def test_check_without_warnings_key_prints_no_warning(project, run):
    result = check(run, project(TYPES))
    assert (result.code, result.out) == (0, "No findings.\n")


def test_check_prints_switched_on_warnings_after_findings_with_line_of_type(project, run):
    root = project("warnings: [description, description]\n" + TYPES)
    result = check(run, root)
    assert result.code == 0
    assert result.out.splitlines() == [
        "No findings.",
        "W-DESCRIPTION-MISSING understander.yml:6 The document type 'log' has no description.",
        "W-DESCRIPTION-MISSING understander.yml:9 The document type 'memo' has no description.",
    ]


def test_warnings_leave_exit_code_of_findings_and_have_severity_in_json(project, run):
    root = project("warnings: [description]\n" + TYPES)
    (root / "notes").mkdir()
    (root / "notes/a.md").write_text("---\nid: X-1\n---\n", encoding="utf-8")
    result = check(run, root)
    assert result.code == 1
    assert [line.split()[0] for line in result.out.splitlines()] == [
        "E-ID-PREFIX",
        "W-DESCRIPTION-MISSING",
        "W-DESCRIPTION-MISSING",
    ]
    data = json.loads(run(root, "check", "--json").out)
    assert [(d["code"], d["severity"]) for d in data] == [
        ("E-ID-PREFIX", "error"),
        ("W-DESCRIPTION-MISSING", "warning"),
        ("W-DESCRIPTION-MISSING", "warning"),
    ]


@pytest.mark.parametrize(
    ("config", "line"),
    [
        (HEAD + "warnings: [description]\n\ndocument_types: {log: {label: Log, path: logs}}\n", 4),
        (
            (
                "{iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}, "
                "warnings: [description], document_types: {log: {label: Log, path: logs}}}\n"
            ),
            1,
        ),
    ],
    ids=["document-types-on-one-line", "file-on-one-line"],
)
def test_warning_in_flow_mapping_names_line_of_document_types(tmp_path, run, config, line):
    (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
    out = check(run, tmp_path).out.splitlines()
    assert out[1].startswith(f"W-DESCRIPTION-MISSING understander.yml:{line} ")


@pytest.mark.parametrize("between", ["", "# Logs"], ids=["blank-line", "comment"])
def test_warning_after_blank_line_or_comment_in_document_types_names_line_of_type(
    project, run, between
):
    root = project(
        "warnings: [description]\ndocument_types:\n"
        "  note: {label: Note, path: notes, description: Short notes.}\n"
        f"{between}\n  log: {{label: Log, path: logs}}\n"
    )
    assert check(run, root).out.splitlines()[1:] == [
        "W-DESCRIPTION-MISSING understander.yml:6 The document type 'log' has no description."
    ]


@pytest.mark.parametrize(
    ("config", "lines"),
    [
        (
            HEAD
            + 'warnings: [description]\n"document_types":\n'
            + "  log: {label: Log, path: logs}\n  'memo': {label: Memo, path: memos}\n",
            [4, 5],
        ),
        (
            (
                "{iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'},\n"
                " warnings: [description],\n document_types: {log: {label: Log, path: logs},\n"
                "   memo: {label: Memo, path: memos}}}\n"
            ),
            [3, 4],
        ),
        (
            HEAD
            + "warnings: [description]\ndocument_types:\n  log: {label: Log, path: logs}\n"
            + "  <<:\n    memo: {label: Memo, path: memos}\n",
            [4, 6],
        ),
        (
            HEAD
            + "warnings: [description]\ndocument_types:\n  log: {label: Log, path: logs}\n"
            + "  memo: {label: Memo, path: memos}\n  <<: {memo: {label: Alt, path: alt}}\n",
            [4, 5],
        ),
        (
            HEAD
            + "warnings: [description]\n<<:\n  document_types:\n"
            + "    log: {label: Log, path: logs}\n    memo: {label: Memo, path: memos}\n",
            [5, 6],
        ),
    ],
    ids=[
        "key-in-quotes",
        "file-as-flow-mapping-over-lines",
        "merge-key-in-document-types",
        "own-key-before-merge-key",
        "merge-key-at-top-level",
    ],
)
def test_warning_names_line_of_type_where_yaml_has_it(tmp_path, run, config, lines):
    # The lines come from the nodes of PyYAML, so each form that load reads has its line
    (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
    out = check(run, tmp_path).out.splitlines()[1:]
    assert [line.split(" ", 2)[1] for line in out] == [f"understander.yml:{n}" for n in lines]


def test_warning_in_import_mode_names_imported_file_and_its_line(tmp_path, run):
    (tmp_path / "onto").mkdir()
    (tmp_path / "onto/types.yml").write_text(
        "iri: {vocabulary: 'https://e.org/o#'}\n\ndocument_types:\n  log: {label: Log}\n",
        encoding="utf-8",
    )
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/'}\nwarnings: [description]\n"
        "import: {ontology: onto/types.yml}\npaths: {log: logs}\n",
        encoding="utf-8",
    )
    out = check(run, tmp_path).out.splitlines()
    assert out[1] == (
        "W-DESCRIPTION-MISSING onto/types.yml:4 The document type 'log' has no description."
    )


def test_warnings_without_document_types_give_no_warning(project, run):
    assert check(run, project("warnings: [description]\n")).out == "No findings.\n"


# type-docs is an unknown value under warnings
@pytest.mark.parametrize("value", ["descriptions", "type-docs"])
def test_warnings_with_unknown_value_stop_loading(project, run, value):
    result = run(project(f"warnings: [{value}]\n" + TYPES), "read")
    assert result.code == 2
    assert f"warnings names '{value}'. Allowed are: description." in result.err


def test_explain_json_names_warnings(project, run):
    root = project("warnings: [description]\n" + TYPES)
    assert json.loads(run(root, "explain", "--json").out)["warnings"] == ["description"]
    assert json.loads(run(project(TYPES), "explain", "--json").out)["warnings"] == []


def test_tool_check_returns_warnings_with_severity(project):
    from tests.test_mcp import call  # noqa: PLC0415 - the client of mcp starts slowly
    from understander.cli import main  # noqa: PLC0415

    root = project("warnings: [description]\n" + TYPES)
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(root)
        assert main(["read"]) == 0
    data = json.loads(call(root, "check").content[0].text)
    assert {d["severity"] for d in data} == {"warning"}
