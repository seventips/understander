"""Text in Unicode normalization form C (NFC).

Files with a name in NFD are created only in tmp_path. Git on macOS can change the form of a
name when it adds a file, so testsuite/ has none.
"""

import unicodedata
from pathlib import Path

import pytest

from tests.conftest import index_rows
from tests.test_extract import BASE, write
from understander.config import parse
from understander.extract import extract, heading_fragment, markdown_files

LOCAL = Path(".understander/local")
RAW = "wiki/concepts/raw"


def nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


@pytest.fixture
def config():
    return parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {"page": {"path": "wiki", "label": "Page"}},
        }
    )


def test_nfd_differs_from_nfc():
    assert nfd("Kühlschrank") != "Kühlschrank"


def test_markdown_files_with_nfd_name_give_nfc_path_and_name_from_file_system(tmp_path, config):
    write(tmp_path, nfd("wiki/Kühl.md"), "Text\n")
    write(tmp_path, "wiki/Kz.md", "Text\n")
    files = markdown_files(tmp_path, config)
    # In NFC ü comes after z, in NFD the u before it
    assert [rel for rel, _path in files] == ["wiki/Kz.md", "wiki/Kühl.md"]
    assert files[1][1].read_text(encoding="utf-8") == "Text\n"


def test_document_from_nfd_name_has_nfc_identifier_and_title(tmp_path, config):
    write(tmp_path, nfd("wiki/Kühlschrank.md"), "Text\n")
    [document] = extract(tmp_path, config).documents
    assert (document.file, document.iri, document.title) == (
        "wiki/Kühlschrank.md",
        BASE + "doc/wiki/Kühlschrank",
        "Kühlschrank",
    )


@pytest.mark.parametrize(
    ("name", "identifier"),
    [
        (nfd("Kühlschrank.md"), "doc/wiki/notes/Kühlschrank"),
        ("Kühlschrank.md", nfd("doc/wiki/notes/Kühlschrank")),
    ],
)
def test_id_and_path_in_different_forms_report_id_duplicate(tmp_path, config, name, identifier):
    write(tmp_path, "wiki/notes/" + name, "# Kühlschrank\n")
    write(tmp_path, "wiki/zettel.md", f"---\nid: {identifier}\n---\n")
    result = extract(tmp_path, config)
    assert [d.file for d in result.documents] == ["wiki/notes/Kühlschrank.md"]
    [finding] = result.findings
    assert (finding.code, finding.file, finding.message) == (
        "E-ID-DUPLICATE",
        "wiki/zettel.md",
        "The identifier doc/wiki/notes/Kühlschrank also belongs to wiki/notes/Kühlschrank.md.",
    )


def test_two_names_in_different_forms_report_id_duplicate_for_second(tmp_path, config):
    write(tmp_path, "wiki/Kühlschrank.md", "Text\n")
    write(tmp_path, nfd("wiki/Kühlschrank.md"), "Text\n")
    if len(list((tmp_path / "wiki").iterdir())) == 1:
        pytest.skip("the file system treats both forms of a name as the same file")
    files = markdown_files(tmp_path, config)
    assert [rel for rel, _path in files] == ["wiki/Kühlschrank.md", "wiki/Kühlschrank.md"]
    result = extract(tmp_path, config)
    assert len(result.documents) == 1
    [finding] = result.findings
    assert (finding.code, finding.file) == ("E-ID-DUPLICATE", "wiki/Kühlschrank.md")


def test_heading_in_nfd_gives_nfc_fragment(tmp_path, config):
    write(tmp_path, "wiki/a.md", nfd("# A\n\n## Maßnahme für Kühlung\n"))
    [document] = extract(tmp_path, config).documents
    section = document.sections[-1]
    assert section.heading == "Maßnahme für Kühlung"
    assert section.iri == BASE + "doc/wiki/a#" + heading_fragment("Maßnahme für Kühlung")
    assert section.iri.endswith("#maßnahme-für-kühlung")


@pytest.fixture
def nfd_project(project):
    """Demo project with a file whose name is in NFD and a mention of it in NFC."""
    write(project, nfd(f"{RAW}/Kühlschrank.md"), nfd("# Kühlschrank\n\n## Maßnahme für Kühlung\n"))
    concept = project / RAW / "accessibility-concept.md"
    text = concept.read_text(encoding="utf-8")
    concept.write_text(text + "\nSiehe [[Kühlschrank#Maßnahme für Kühlung]].\n", encoding="utf-8")
    return project


def test_read_mention_in_nfc_finds_file_with_nfd_name_and_heading(nfd_project, run):
    assert run(nfd_project, "read").code == 0
    query = (
        f"ASK {{ <doc/{RAW}/accessibility-concept> u:mentions "
        f"<doc/{RAW}/Kühlschrank#maßnahme-für-kühlung> }}"
    )
    assert run(nfd_project, "ask", query).out == "true\n"


def test_read_writes_nfc_path_to_index_and_check_sees_no_change(nfd_project, run):
    run(nfd_project, "read")
    assert f"{RAW}/Kühlschrank.md" in [f["path"] for f in index_rows(nfd_project, "files")]
    result = run(nfd_project, "check")
    assert (result.code, result.err) == (0, "")


@pytest.mark.parametrize("where", ["document", "config"])
def test_field_name_in_nfd_matches_relation(project, run, where):
    field = "describes solution for"
    path = project / (
        "solution/specifications/A11Y/SPEC-02.md" if where == "document" else "understander.yml"
    )
    text = path.read_text(encoding="utf-8")
    assert text.count(field) == 1
    path.write_text(text.replace(field, nfd(field)), encoding="utf-8")
    run(project, "read")
    assert run(project, "check").code == 0
    assert run(project, "ask", "ASK { <A11Y/SPEC-02> o:resolves <A11Y/FR-01> }").out == "true\n"


def test_ask_with_query_in_nfd_finds_nfc_text(nfd_project, run):
    run(nfd_project, "read")
    query = nfd(f'ASK {{ <doc/{RAW}/Kühlschrank> u:title "Kühlschrank" }}')
    assert run(nfd_project, "ask", query).out == "true\n"
    file = nfd_project / "query.rq"
    file.write_text(query, encoding="utf-8")
    assert run(nfd_project, "ask", "--file", str(file)).out == "true\n"
