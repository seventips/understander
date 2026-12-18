"""understander read."""

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pyoxigraph as ox
import pytest
import yaml

from tests.conftest import (
    CASES,
    EXPECTED,
    TESTSUITE,
    apply_changes,
    household_with_shared_folder,
    index_rows,
    load_case,
    triples,
)
from tests.test_views import CONFIG as NOTES_CONFIG
from understander import cache
from understander.extract import heading_fragment

LOCAL = Path(".understander/local")
HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"
U_TITLE = ox.NamedNode("https://example.org/understander#title")

# Codes that read reports; the others come from the rules in check
READ_CODES = {
    "E-ENCODING",
    "E-FRONT-MATTER",
    "E-TYPE-UNKNOWN",
    "E-TYPE-AMBIGUOUS",
    "E-ID-DUPLICATE",
    "E-ID-MISSING",
    "E-ID-PREFIX",
    "E-METADATA-MISSING",
    "E-NAMESPACE-UNKNOWN",
    "E-OWNER-UNKNOWN",
    "E-TAG-UNKNOWN",
    "E-TAG-FORMAT",
    "E-TAG-DUPLICATE",
    "E-FRAGMENT-DUPLICATE",
    "E-FIELD-UNKNOWN",
    "E-FIELD-NO-LINK",
    "E-FIELD-NO-BLOCK",
    "E-FIELD-IN-HEADING",
    "E-BLOCK-TYPE",
    "E-BLOCK-ID-POSITION",
    "E-LINK-TARGET",
    "E-RELATION-LEVEL",
}


def test_read_demo_project_matches_reference_graph(project, run):
    # The reference graph has the meanings of the reserved relations in English, the language
    # of the demo project
    result = run(project, "read")
    assert result.code == 0
    assert result.out.splitlines() == [
        "18 documents, 48 sections, 32 blocks, 39 relationships, 0 links without a field name",
        "Check the documents with: `understander check`",
    ]
    assert triples(project / LOCAL / "graph.ttl") == triples(EXPECTED / "graph.ttl")
    # graph.ttl declares the prefixes u:, o:, rdfs: and xsd:
    text = (project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    for prefix in ("u", "o", "rdfs", "xsd"):
        assert f"@prefix {prefix}: <" in text


def test_read_with_crlf_and_bom_gives_same_triples(project, run):
    for path in project.rglob("*.md"):
        text = path.read_text(encoding="utf-8-sig")
        path.write_text(text, encoding="utf-8-sig", newline="\r\n")
    assert run(project, "read").code == 0
    assert triples(project / LOCAL / "graph.ttl") == triples(EXPECTED / "graph.ttl")


def test_read_with_language_en_writes_meaning_of_reserved_relation_in_english(project, run):
    run(project, "read")
    meaning = '"The source exists because the target exists."'
    graph = (project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    assert f"o:derives-from u:meaning {meaning}" in graph


def test_read_with_language_de_writes_meaning_of_reserved_relation_in_german(german_project, run):
    result = run(german_project, "read")
    assert result.out.splitlines() == [
        "18 Dokumente, 48 Abschnitte, 32 Blöcke, 39 Beziehungen, 0 Links ohne Feldname",
        "Dokumente prüfen mit: `understander check`",
    ]
    meaning = '"Die Quelle existiert, weil das Ziel existiert."'
    graph = (german_project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    assert f"o:derives-from u:meaning {meaning}" in graph


def test_read_file_outside_paths_is_not_in_graph(project, run):
    (project / "notes").mkdir()
    (project / "notes" / "A11Y-X-01.md").write_text(
        "---\nid: A11Y/X-01\ntype: specification\n---\n# X\n", encoding="utf-8"
    )
    result = run(project, "read")
    assert result.out.splitlines()[-1] == "Check the documents with: `understander check`"
    graph = (project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    assert "A11Y-X-01" not in graph
    assert "notes/A11Y-X-01.md" not in [f["path"] for f in index_rows(project, "files")]


def test_read_file_without_id_under_type_path_is_in_graph_with_path(project, run):
    (project / "wiki" / "concepts" / "raw" / "Überblick.md").write_text(
        "# Überblick\n\nIdeen für später.\n", encoding="utf-8"
    )
    run(project, "read")
    store = ox.Store()
    store.load(path=str(project / LOCAL / "graph.ttl"), format=ox.RdfFormat.TURTLE)
    document = ox.NamedNode("https://example.org/simulation/doc/wiki/concepts/raw/Überblick")
    assert ox.Quad(document, U_TITLE, ox.Literal("Überblick")) in store
    assert run(project, "check").code == 0


def test_read_file_without_id_of_type_with_id_required_reports_id_missing(project, run):
    (project / "discovery" / "features" / "Überblick.md").write_text(
        '---\nexists because of: "[[A11Y/SR-01]]"\n---\n# Überblick\n', encoding="utf-8"
    )
    result = run(project, "read")
    assert result.out.splitlines()[-1] == (
        "1 finding while reading. `understander check` lists it with the violations of the rules."
    )
    check = run(project, "check")
    assert check.out.splitlines() == [
        (
            "E-ID-MISSING discovery/features/Überblick.md:1 The document has no id in the front "
            "matter. It is required for Functional requirement."
        )
    ]
    graph = (project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    assert "doc/discovery/features/Überblick" in graph


def test_read_writes_graph_under_temporary_name_then_index(project, run, monkeypatch):
    calls = []
    replace = os.replace
    copy = cache.copy_index

    def record(src, dst):
        calls.append((Path(src), Path(dst)))
        replace(src, dst)

    def record_index(source, path):
        # graph.ttl is complete when the index is written
        calls.append((None, path))
        assert sorted(p.name for p in path.parent.iterdir()) == [".gitignore", "graph.ttl"]
        copy(source, path)

    monkeypatch.setattr(os, "replace", record)
    monkeypatch.setattr(cache, "copy_index", record_index)
    run(project, "read")
    assert [dst.name for _, dst in calls] == [".gitignore", "graph.ttl", "index.sqlite"]
    for src, dst in calls[:2]:
        assert src.parent == dst.parent
        assert src.name != dst.name
    written = [".gitignore", "graph.ttl", "index.sqlite"]
    assert sorted(p.name for p in (project / LOCAL).iterdir()) == written


# read counts the findings from reading, check reports all
@pytest.mark.parametrize(
    ("case", "last", "findings"),
    [
        ("05-required", "Check the documents with: `understander check`", 0),
        (
            "12-link-target",
            (
                "1 finding while reading. `understander check` lists it with the violations of "
                "the rules."
            ),
            1,
        ),
    ],
)
def test_read_counts_only_findings_from_reading(project, run, case, last, findings):
    [path] = [p for p in CASES if p.stem.startswith(case[:3])]
    apply_changes(project, load_case(path)["changes"])
    result = run(project, "read")
    assert result.code == 0
    assert result.out.splitlines()[-1] == last
    assert json.loads(run(project, "read", "--json").out)["findings"] == findings
    assert run(project, "check").code == 1


# The summary of read and the message of read without documents


def test_read_in_household_names_links_without_field_name_and_no_triples(tmp_path, run):
    household = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, household, ignore=shutil.ignore_patterns("local"))
    assert run(household, "read").out.splitlines() == [
        "9 documents, 17 sections, 23 blocks, 13 relationships, 1 link without a field name",
        "Check the documents with: `understander check`",
    ]
    counts = json.loads(run(household, "read", "--json").out)
    assert (counts["mentions"], counts["triples"] > 0) == (1, True)


def test_read_without_documents_names_folders_it_reads(tmp_path, run):
    assert run(tmp_path, "join").code == 0
    result = run(tmp_path, "read")
    assert (result.code, result.err) == (0, "")
    assert result.out == (
        "No documents found. understander reads the .md files in the folders under path in "
        "understander.yml: notes\n"
    )
    config = tmp_path / "understander.yml"
    text = config.read_text(encoding="utf-8")
    log = "  log:\n    label: Log\n    path: logs\n"
    config.write_text(text.replace("document_types:\n", "document_types:\n" + log), "utf-8")
    assert run(tmp_path, "read").out.endswith(": logs, notes\n")


@pytest.mark.parametrize("types", ["", "document_types: {}\n"])
def test_read_without_document_types_says_no_type_has_path(tmp_path, run, types):
    head = "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
    (tmp_path / "understander.yml").write_text(head + types, encoding="utf-8")
    result = run(tmp_path, "read")
    assert (result.code, result.out) == (
        0,
        "No documents found. No document type in understander.yml has the key path.\n",
    )


@pytest.mark.parametrize(
    ("paths", "line"),
    [
        (
            {"functional-requirement": "empty"},
            (
                "understander reads the .md files in the folders under paths in "
                "understander.yml: empty"
            ),
        ),
        ({}, "No document type has an entry under paths in understander.yml."),
    ],
)
def test_read_without_documents_in_import_mode_names_paths(project, run, paths, line):
    from tests.test_import import split  # noqa: PLC0415 - one helper of another test file

    data = split(project)
    data["paths"] = paths
    (project / "understander.yml").write_text(
        yaml.safe_dump(data, allow_unicode=True), encoding="utf-8"
    )
    result = run(project, "read")
    assert (result.code, result.out) == (0, f"No documents found. {line}\n")


def test_read_with_json_prints_counts(project, run):
    result = run(project, "read", "--json")
    assert json.loads(result.out) == {
        "documents": 18,
        "sections": 48,
        "blocks": 32,
        "relationships": 39,
        "mentions": 0,
        "triples": 793,
        "findings": 0,
    }


def test_read_file_not_in_utf8_reports_encoding_finding(project, run):
    path = project / "discovery" / "features" / "A11Y" / "FR-09.md"
    text = "---\nid: A11Y/FR-09\ntype: functional-requirement\ntitle: Größe\n---\n"
    path.write_bytes(text.encode("latin-1"))
    data = json.loads(run(project, "read", "--json").out)
    assert data["documents"] == 18
    assert data["findings"] == 1
    [finding] = index_rows(project, "findings")
    assert finding["code"] == "E-ENCODING"
    assert finding["file"] == "discovery/features/A11Y/FR-09.md"
    assert finding["line"] == 1
    assert "line 4" in finding["message"]


def test_read_writes_index_with_state_files_relationships_and_lines(project, run):
    run(project, "read")
    path = project / LOCAL / "index.sqlite"
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA user_version").fetchone() == (3,)
    [reading] = index_rows(project, "reading")
    config = (project / "understander.yml").read_bytes()
    assert reading["config_sha256"] == hashlib.sha256(config).hexdigest()
    graph_ttl = (project / LOCAL / "graph.ttl").read_bytes()
    assert reading["graph_sha256"] == hashlib.sha256(graph_ttl).hexdigest()
    assert reading["ontology_sha256"] is None
    assert datetime.fromisoformat(reading["read_at"]).utcoffset() == timedelta(0)
    # The counts as with --json
    counts = json.loads(run(project, "read", "--json").out)
    [reading] = index_rows(project, "reading")
    assert {key: reading[key] for key in counts} == counts
    files = index_rows(project, "files")
    assert len(files) == 18
    for file in files:
        status = (project / file["path"]).stat()
        content = (project / file["path"]).read_bytes()
        assert file["sha256"] == hashlib.sha256(content).hexdigest()
        assert (file["size"], file["mtime_ns"]) == (status.st_size, status.st_mtime_ns)
    locations = index_rows(project, "locations")
    assert len({(r["source"], r["relation"], r["target"]) for r in locations}) == 39
    base = "https://example.org/simulation/"
    [relation] = [
        r
        for r in locations
        if r["source"] == base + "A11Y/FR-04" and r["target"] == base + "A11Y/FR-03"
    ]
    assert relation["relation"] == "https://example.org/simulation/onto#supersedes"
    assert (relation["file"], relation["line"]) == ("discovery/features/A11Y/FR-04.md", 11)
    assert {r["front_matter_id"] for r in locations} == {""}
    assert index_rows(project, "findings") == []


def test_read_writes_each_link_with_field_name_without_target_to_index(project, run):
    path = project / "discovery/features/A11Y/FR-01.md"
    text = path.read_text(encoding="utf-8")
    # A link with a field name to a missing file, and a mention of a missing file
    text = text.replace('  - "[[A11Y/SR-01]]"\n', '  - "[[A11Y/SR-1]]"\n', 1)
    path.write_text(text + "\nSiehe [[A11Y/SR-1]].\n", encoding="utf-8")
    run(project, "read")
    base = "https://example.org/simulation/"
    assert index_rows(project, "unresolved") == [
        {
            "source": base + "A11Y/FR-01",
            "relation": base + "onto#derives-from",
            "file": "discovery/features/A11Y/FR-01.md",
            "line": 9,
        }
    ]


def test_read_writes_lines_after_front_matter_with_comparison_form(project, run):
    path = project / "discovery" / "features" / "A11Y" / "FR-09.md"
    path.write_text(
        "---\nid: A11Y/FR-09\ntype: functional-requirement\n---\n"
        "# Straße\n\nDas ATS-Modul, Größe_1 (siehe NS/2).\n",
        encoding="utf-8",
    )
    run(project, "read")
    lines = [
        r for r in index_rows(project, "lines") if r["file"] == path.relative_to(project).as_posix()
    ]
    assert [(r["number"], r["text"], r["form"]) for r in lines] == [
        (5, "# Straße", " strasse"),
        (6, "", ""),
        (7, "Das ATS-Modul, Größe_1 (siehe NS/2).", "das ats modul grösse_1 siehe ns 2 "),
        (8, "", ""),
    ]


def test_read_with_invalid_config_ends_with_2(project, run):
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("field: describes solution for", "field: exists because of"), encoding="utf-8"
    )
    result = run(project, "read")
    assert result.code == 2
    assert "Relation 'resolves'" in result.err
    assert not (project / LOCAL).exists()


def test_read_without_config_ends_with_2(tmp_path, run):
    result = run(tmp_path, "read")
    assert result.code == 2
    assert "understander.yml not found" in result.err
    assert tmp_path.name in result.err


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.stem)
def test_read_cases_give_expected_findings_of_reading(project, run, case):
    data = load_case(case)
    apply_changes(project, data["changes"])
    run(project, "read")
    found = [{k: f[k] for k in ("code", "file", "line")} for f in index_rows(project, "findings")]
    expected = [f for f in data["expect"]["findings"] if f["code"] in READ_CODES]
    assert found == expected


def test_read_with_config_not_in_utf8_ends_with_2(project, run):
    path = project / "understander.yml"
    # A comment with umlauts and quotation marks that Windows-1252 also has
    text = "# Größe „Überblick“\n" + path.read_text(encoding="utf-8")
    path.write_bytes(text.encode("cp1252"))
    result = run(project, "read")
    assert result.code == 2
    assert "understander.yml is not saved as UTF-8" in result.err


def test_read_with_file_error_ends_with_2(project, run, monkeypatch):
    def locked(*_args):
        message = "The file is used by another process"
        raise PermissionError(13, message)

    monkeypatch.setattr("understander.cache.write_atomic", locked)
    result = run(project, "read")
    assert result.code == 2
    assert "used by another process" in result.err


def test_read_with_error_before_temporary_file_names_that_error(project, run, monkeypatch):
    # As in a folder without write permission: the temporary file is never created
    def denied(*_args, dir, **_kwargs):  # noqa: A002 — the keyword of tempfile.mkstemp
        raise PermissionError(13, "Permission denied", str(dir))

    monkeypatch.setattr("understander.cache.tempfile.mkstemp", denied)
    result = run(project, "read")
    assert result.code == 2
    assert "Permission denied" in result.err


def test_read_links_in_same_document_and_after_missing_target_are_mentions(project, run):
    (project / "wiki/concepts/raw/links.md").write_text(
        "# Titel\n\n## Abschnitt\n\n"
        "Siehe [[#Titel#Abschnitt]], [[fehlt]] und [[accessibility-concept]].\n",
        encoding="utf-8",
    )
    assert json.loads(run(project, "read", "--json").out)["mentions"] == 2
    result = run(project, "ask", "SELECT ?t WHERE { ?s u:mentions ?t } ORDER BY ?t")
    assert result.out.splitlines()[2:] == [
        "| doc/wiki/concepts/raw/accessibility-concept |",
        "| doc/wiki/concepts/raw/links#abschnitt |",
    ]


@pytest.mark.parametrize("link", ["[[A11Y/SR-01#^ac-9]]", "[[A11Y/SR-01#Fehlt]]"])
def test_read_link_to_missing_block_or_heading_names_target_and_file(project, run, link):
    last = '  - "[[A11Y/SR-01#^ac-3|AC3 of A11Y/SR-01]]"\n'
    change = {
        "file": "discovery/features/A11Y/FR-01.md",
        "replace": last,
        "with": f'{last}  - "{link}"\n',
    }
    apply_changes(project, [change])
    run(project, "read")
    [line] = [x for x in run(project, "check").out.splitlines() if x.startswith("E-LINK-TARGET")]
    assert line.startswith("E-LINK-TARGET discovery/features/A11Y/FR-01.md:14 ")
    assert "discovery/needs/A11Y/SR-01.md" in line
    # The block appears in the link and in the reason
    assert line.count("ac-9") == (2 if "^" in link else 0)


def test_read_without_gitignore_writes_one_with_star(project, run):
    run(project, "read")
    text = (project / ".understander" / "local" / ".gitignore").read_text(encoding="utf-8")
    assert text.splitlines()[-1] == "*"


def test_read_with_existing_gitignore_keeps_it(project, run):
    path = project / ".understander" / "local" / ".gitignore"
    path.parent.mkdir(parents=True)
    path.write_text("# kept\n*\n", encoding="utf-8")
    run(project, "read")
    assert path.read_text(encoding="utf-8") == "# kept\n*\n"


def git_starts() -> bool:
    """Whether git is on PATH and starts.

    Under Rosetta, /usr/bin/git of macOS starts as x86_64 and fails when the Command Line Tools
    hold only arm64.
    """
    if shutil.which("git") is None:
        return False
    # fixed git call; the result decides only whether the test runs
    return subprocess.run(["git", "--version"], capture_output=True, check=False).returncode == 0  # noqa: S607


@pytest.mark.skipif(
    not git_starts(),
    reason="git is missing or does not start (under Rosetta the xcrun shim of git does not start)",
)
def test_read_in_git_repository_leaves_no_untracked_local_file(project, run):
    subprocess.run(["git", "init", "-q", str(project)], check=True)  # noqa: S603, S607 - fixed git call on a test folder
    run(project, "read")
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],  # noqa: S607 - git from PATH, the test is skipped without it
        cwd=project,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert status
    assert ".understander/local" not in status


def test_read_empty_markdown_file_under_type_path_is_a_document(project, run):
    (project / "discovery" / "features" / "A11Y" / "leer.md").write_bytes(b"")
    data = json.loads(run(project, "read", "--json").out)
    assert data["documents"] == 19
    findings = json.loads(run(project, "check", "--json").out)
    assert [(f["code"], f["file"]) for f in findings] == [
        ("E-ID-MISSING", "discovery/features/A11Y/leer.md"),
        ("E-REL-REQUIRED", "discovery/features/A11Y/leer.md"),
    ]


def test_read_unicode_in_heading_and_id_resolves_link(project, run):
    needs = project / "discovery" / "needs" / "A11Y"
    features = project / "discovery" / "features" / "A11Y"
    (needs / "SR-Ü1.md").write_text(
        "---\nid: A11Y/SR-Ü1\ntype: stakeholder-requirement\n"
        'exists because of: "[[A11Y/BR-01]]"\n---\n# Größe\n\n## Größe ✓\n\nText.\n',
        encoding="utf-8",
    )
    (features / "FR-Ü1.md").write_text(
        "---\nid: A11Y/FR-Ü1\ntype: functional-requirement\n"
        'exists because of: "[[A11Y/SR-Ü1#Größe ✓]]"\n---\n# Größe prüfen\n',
        encoding="utf-8",
    )
    run(project, "read")
    codes = [f["code"] for f in json.loads(run(project, "check", "--json").out)]
    assert "E-LINK-TARGET" not in codes
    result = run(project, "ask", "SELECT ?o WHERE { <A11Y/FR-Ü1> o:derives-from ?o }")
    assert result.out.splitlines()[2] == f"| A11Y/SR-Ü1#{heading_fragment('Größe ✓')} |"


# Links to headings as in Obsidian. Each case: headings after the line
# with the link, the link and the heading it reaches, None without one.
HEADING_LINKS = {
    "colon": ("## Ziel: Barrierefreiheit\n", "#Ziel Barrierefreiheit", "Ziel: Barrierefreiheit"),
    "hash": ("## C# Grundlagen\n", "#C Grundlagen", "C# Grundlagen"),
    "subchapter": ("## Kapitel\n\n### Unterkapitel\n", "#Kapitel#Unterkapitel", "Unterkapitel"),
    "subchapter-before": ("### Unterkapitel\n\n## Kapitel\n", "#Kapitel#Unterkapitel", None),
    "subchapter-same-level": ("## Kapitel\n\n## Unterkapitel\n", "#Kapitel#Unterkapitel", None),
    "first-of-same-form": ("## Ziel?\n\n## Ziel!\n", "#ziel", "Ziel?"),
    "lower-case-of-javascript": ("## Maßstab\n", "#MASSSTAB", None),
    "whitespace-of-javascript": ("## Größe\ufeffKlasse\n", "#Größe Klasse", "Größe\ufeffKlasse"),
    "no-whitespace-in-javascript": ("## Wert\x1fNeu\n", "#Wert Neu", None),
    "no-whitespace-in-javascript-at-end": ("## K\n\n### B\n", "#K\x1f#B", None),
    "upper-case-at-start": ("## Xylophon\n", "#xylophon", "Xylophon"),
    "subchapter-with-block-id": (
        "## Kapitel\n\n### Unterkapitel ^clm-2\n",
        "#Kapitel#Unterkapitel ^clm-2",
        "Unterkapitel ^clm-2",
    ),
    "only-hashes": ("## Kapitel\n", "##", None),
}


@pytest.mark.parametrize(
    ("headings", "link", "heading"), list(HEADING_LINKS.values()), ids=list(HEADING_LINKS)
)
def test_read_link_to_heading_reaches_heading_as_in_obsidian(
    tmp_path, run, headings, link, heading
):
    (tmp_path / "understander.yml").write_text(NOTES_CONFIG, encoding="utf-8")
    (tmp_path / "notes").mkdir()
    text = f"# A\n\nText (needs:: [[{link}]]) ^clm-1\n\n{headings}"
    (tmp_path / "notes" / "a.md").write_text(text, encoding="utf-8")
    run(tmp_path, "read")
    query = "SELECT ?h WHERE { ?s o:derives-from ?o . ?o u:heading ?h }"
    rows = json.loads(run(tmp_path, "ask", query, "--json").out)["results"]["bindings"]
    assert [row["h"]["value"] for row in rows] == ([heading] if heading else [])
    findings = json.loads(run(tmp_path, "check", "--json").out)
    expected = [] if heading else [("E-LINK-TARGET", 3, "heading is missing in notes/a.md.")]
    assert [(f["code"], f["line"], f["message"].split(": ", 1)[1]) for f in findings] == expected


def test_read_link_to_heading_without_section_names_its_line(tmp_path, run):
    # A-B and A B have the same fragment, so the second heading forms no section
    (tmp_path / "understander.yml").write_text(NOTES_CONFIG, encoding="utf-8")
    (tmp_path / "notes").mkdir()
    text = "# A\n\nText (needs:: [[#A B]]) ^clm-1\n\n## A-B\n\n## A B\n"
    (tmp_path / "notes" / "a.md").write_text(text, encoding="utf-8")
    run(tmp_path, "read")
    findings = json.loads(run(tmp_path, "check", "--json").out)
    assert [(f["code"], f["line"]) for f in findings] == [
        ("E-LINK-TARGET", 3),
        ("E-FRAGMENT-DUPLICATE", 7),
    ]
    assert findings[0]["message"] == (
        "Link target [[#A B]]: heading in line 7 of notes/a.md forms no section."
    )


LEVEL_CONFIG = (
    "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
    "document_types: {note: {label: Note, path: notes}}\n"
    "block_types: {claim: {abbreviation: clm, label: Claim}}\n"
    "relations:\n"
    "  supersedes: {field: replaces}\n"
    "  supports: {field: for}\n"
    "  opposes: {field: against}\n"
    "  refers-to: {field: refers to, meaning: Mentions it.}\n"
)
PART_TARGET = (
    "'{f}' points to the part [[{l}]]. The target of '{f}' is a whole document, linked without #."
)
FROM_DOCUMENT = (
    "'{f}' stands in the front matter and so starts at the whole document. '{f}' connects parts: "
    "write it as an inline field in a block with a block ID."
)
TO_DOCUMENT = (
    "'{f}' points to the whole document [[{l}]]. The target of '{f}' is a part, linked with #^ "
    "and a block ID or with # and a heading."
)
# The sentence after a link to the ID after the front matter
FRONT_MATTER_NOTE = (
    "The link points to ^{block_id}, which stands right after the front matter and names the "
    "whole document. An ID stands after its block, at the end of its last line or in its own "
    "line with a blank line after it."
)


def level_findings(
    root: Path, run, relationship: tuple[str, str, str], b_start: str = ""
) -> list[tuple]:
    """Findings of check for a relationship, given as place, field and link, in the front matter
    or in a block of notes/a.md, on line 3 in both places. b_start comes before the text of
    notes/b.md."""
    place, field, link = relationship
    (root / "understander.yml").write_text(LEVEL_CONFIG, encoding="utf-8")
    (root / "notes").mkdir()
    if place == "front":
        text = f'---\n{field}:\n  - "[[{link}]]"\n---\n# A\n\nText ^clm-1\n'
    else:
        text = f"# A\n\nText ({field}:: [[{link}]]) ^clm-1\n"
    (root / "notes" / "a.md").write_text(text, encoding="utf-8")
    b_text = b_start + "# B\n\n## Heading\n\nClaim ^clm-1\n"
    (root / "notes" / "b.md").write_text(b_text, encoding="utf-8")
    run(root, "read")
    return [
        (f["code"], f["line"], f["message"]) for f in json.loads(run(root, "check", "--json").out)
    ]


@pytest.mark.parametrize(
    ("relationship", "messages"),
    [
        (("front", "replaces", "b"), []),
        (("block", "replaces", "b"), []),
        (("front", "replaces", "b#^clm-1"), [PART_TARGET]),
        (("block", "replaces", "b#Heading"), [PART_TARGET]),
        (("block", "for", "b#^clm-1"), []),
        (("block", "against", "b#Heading"), []),
        (("front", "for", "b#^clm-1"), [FROM_DOCUMENT]),
        (("block", "against", "b"), [TO_DOCUMENT]),
        (("front", "against", "b"), [FROM_DOCUMENT, TO_DOCUMENT]),
        (("front", "refers to", "b"), []),
        (("block", "refers to", "b#^clm-1"), []),
    ],
    ids=lambda x: "-".join(x) if isinstance(x, tuple) else None,
)
def test_check_relationship_on_level_its_reserved_relation_does_not_allow_is_finding(
    tmp_path, run, relationship, messages
):
    # The relation supersedes points to a whole document, supports and opposes connect parts
    _place, field, link = relationship
    expected = [("E-RELATION-LEVEL", 3, m.format(f=field, l=link)) for m in messages]
    assert level_findings(tmp_path, run, relationship) == expected


@pytest.mark.parametrize(
    ("relationship", "messages"),
    [
        (("front", "replaces", "b#^fm-1"), []),
        (("block", "replaces", "b#^FM-1"), []),
        (("block", "against", "b#^fm-1"), [f"{TO_DOCUMENT} {FRONT_MATTER_NOTE}"]),
        (("block", "refers to", "b#^fm-1"), []),
    ],
    ids=lambda x: "-".join(x) if isinstance(x, tuple) else None,
)
def test_check_link_to_id_after_front_matter_counts_as_link_to_document(
    tmp_path, run, relationship, messages
):
    # The ID after the front matter names it, a link to it finds the document
    _place, field, link = relationship
    expected = [
        ("E-RELATION-LEVEL", 3, m.format(f=field, l=link, block_id="fm-1")) for m in messages
    ]
    b_start = "---\ntitle: B\n---\n\n^fm-1\n\n"
    assert level_findings(tmp_path, run, relationship, b_start) == expected


def test_check_link_to_earlier_id_after_front_matter_finds_no_block(tmp_path, run):
    b_start = "---\ntitle: B\n---\n^fm-1\n\n^fm-2\n\n"
    findings = level_findings(tmp_path, run, ("front", "replaces", "b#^fm-1"), b_start)
    # notes/a.md comes before notes/b.md
    assert [(code, line) for code, line, _ in findings] == [
        ("E-LINK-TARGET", 3),
        ("E-BLOCK-ID-POSITION", 4),
    ]


def test_check_relationship_without_target_gives_only_link_target(tmp_path, run):
    findings = level_findings(tmp_path, run, ("front", "for", "c"))
    assert [(code, line) for code, line, _ in findings] == [("E-LINK-TARGET", 3)]


def write_config(project: Path, base: str, path: str) -> None:
    data = {
        "iri": {"base": base, "vocabulary": "https://example.org/x/o#"},
        "document_types": {"note": {"label": "Note", "path": path}},
    }
    text = yaml.safe_dump(data, allow_unicode=True)
    (project / "understander.yml").write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("path", "folder"),
    [
        ("./notes/", "notes"),
        ("notes\\private", "notes/private"),
        ("notes//private/.", "notes/private"),
        (".", "notes"),
        ("./", ""),
    ],
)
def test_read_with_path_to_normalize_gives_document_with_type(tmp_path, run, path, folder):
    write_config(tmp_path, "https://example.org/x/", path)
    (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    (tmp_path / folder / "a.md").write_text("# A\n", encoding="utf-8")
    result = run(tmp_path, "read", "--json")
    assert result.code == 0
    assert json.loads(result.out)["documents"] == 1
    assert json.loads(run(tmp_path, "check", "--json").out) == []


@pytest.mark.parametrize(
    ("base", "path", "message"),
    [
        ("https://example.org/x#", "notes", "iri: 'base' must end with /"),
        ("https://example.org/doc/?v=/", "notes", "must not contain ? or #"),
        ("https://example.org/x", "notes", "iri: 'base' must end with /"),
        ("https://example.org/x/", "/notes", "path '/notes' must be relative"),
        ("https://example.org/x/", "../notes", "path '../notes' must be relative"),
    ],
)
def test_read_with_invalid_base_or_path_ends_with_2_without_traceback(
    tmp_path, run, base, path, message
):
    write_config(tmp_path, base, path)
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("# A\n", encoding="utf-8")
    result = run(tmp_path, "read")
    assert result.code == 2
    assert message in result.err
    assert "Traceback" not in result.err
    assert not (tmp_path / LOCAL).exists()


def write_files(project: Path, *rels: str) -> None:
    for rel in rels:
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# X\n", encoding="utf-8")


def read_files(project: Path) -> list[str]:
    return [f["path"] for f in index_rows(project, "files")]


def test_read_whole_project_skips_files_and_folders_with_dot(tmp_path, run):
    write_config(tmp_path, "https://example.org/x/", ".")
    write_files(
        tmp_path,
        ".trash/alt.md",
        ".obsidian/x.md",
        ".git/notes.md",
        "notes/.vorlage.md",
        "notes/sub/.alt/y.md",
        "README.md",
    )
    assert run(tmp_path, "read").code == 0
    assert read_files(tmp_path) == ["README.md"]


def test_read_path_with_dot_reads_files_in_it(tmp_path, run):
    write_config(tmp_path, "https://example.org/x/", ".entwürfe")
    write_files(
        tmp_path, ".entwürfe/a.md", ".entwürfe/.b.md", ".entwürfe/.alt/c.md", ".entwürfe/d/e.md"
    )
    assert run(tmp_path, "read").code == 0
    assert read_files(tmp_path) == [".entwürfe/a.md", ".entwürfe/d/e.md"]


def test_check_after_change_in_folder_with_dot_gives_no_warning(tmp_path, run):
    write_config(tmp_path, "https://example.org/x/", ".")
    write_files(tmp_path, "README.md", ".trash/alt.md")
    assert run(tmp_path, "read").code == 0
    (tmp_path / ".trash" / "alt.md").write_text("# Changed\n\nMore text.\n", encoding="utf-8")
    write_files(tmp_path, ".trash/new.md")
    result = run(tmp_path, "check")
    assert (result.code, result.err) == (0, "")


def test_read_folder_that_cannot_be_listed_skips_only_that_folder(tmp_path, run, monkeypatch):
    write_config(tmp_path, "https://example.org/x/", "notes")
    write_files(
        tmp_path, "notes/x/a.md", "notes/x/locked/c.md", "notes/y/b.md", "notes/y/locked/d.md"
    )
    # Whichever of x and y the walk lists first, its folder locked comes next, while the other
    # folder still waits
    scandir = os.scandir

    def denied(path):
        if Path(path).name == "locked":
            raise PermissionError(13, "Permission denied", str(path))
        return scandir(path)

    monkeypatch.setattr("understander.extract.os.scandir", denied)
    assert run(tmp_path, "read").code == 0
    assert read_files(tmp_path) == ["notes/x/a.md", "notes/y/b.md"]


@pytest.mark.skipif(sys.platform == "win32", reason="chmod does not remove access there")
def test_read_file_in_folder_without_search_permission_ends_with_2(tmp_path, run):
    write_config(tmp_path, "https://example.org/x/", "notes")
    write_files(tmp_path, "notes/locked/a.md")
    locked = tmp_path / "notes" / "locked"
    # The folder can be listed, but its files cannot be opened
    locked.chmod(0o444)
    try:
        result = run(tmp_path, "read")
    finally:
        locked.chmod(0o755)
    assert result.code == 2
    assert "Permission denied" in result.err


def hide(path: Path) -> None:
    """Set the hidden attribute of the file system. The name keeps no dot at the start."""
    if sys.platform == "win32":
        subprocess.run(["attrib", "+h", str(path)], check=True)  # noqa: S603, S607 - fixed attrib call on a test folder
    elif hasattr(os, "chflags") and hasattr(stat, "UF_HIDDEN"):
        os.chflags(path, stat.UF_HIDDEN)
    else:
        pytest.skip("The file system has no hidden attribute.")


def test_read_folder_with_hidden_attribute_and_without_dot_is_read(tmp_path, run):
    write_config(tmp_path, "https://example.org/x/", ".")
    write_files(tmp_path, "archive/a.md")
    hide(tmp_path / "archive")
    assert run(tmp_path, "read").code == 0
    assert read_files(tmp_path) == ["archive/a.md"]


# Values outside owners, namespaces and tags


@pytest.mark.parametrize(
    ("front_matter", "findings"),
    [
        ('id: N-09\nowner: business\ntags: "#release-1"', []),
        ('owner: ""\ntags:\n  - release-1\n  - x', [("E-TAG-UNKNOWN", 3, "x")]),
        (
            "id: A/B/N-09\nowner: legal",
            [("E-NAMESPACE-UNKNOWN", 2, "A/B"), ("E-OWNER-UNKNOWN", 3, "legal")],
        ),
    ],
)
def test_read_value_outside_section_names_value_and_line_of_key(
    project, run, front_matter, findings
):
    path = project / "wiki/concepts/raw/note.md"
    path.write_text(f"---\n{front_matter}\n---\n# Note\n", encoding="utf-8")
    run(project, "read")
    found = [
        (f["code"], f["line"], f["message"])
        for f in json.loads(run(project, "check", "--json").out)
        if f["file"] == "wiki/concepts/raw/note.md"
    ]
    assert [(code, line) for code, line, _ in found] == [(c, n) for c, n, _ in findings]
    assert all(
        f"'{value}'" in message
        for (_, _, message), (_, _, value) in zip(found, findings, strict=True)
    )
    # The message lists the allowed values of the section, sorted
    config = yaml.safe_load((project / "understander.yml").read_text(encoding="utf-8"))
    for code, _, message in found:
        section = {"E-NAMESPACE-UNKNOWN": "namespaces", "E-OWNER-UNKNOWN": "owners"}.get(
            code, "tags"
        )
        assert message.endswith(f" Allowed are: {', '.join(sorted(config[section]))}.")


def test_read_without_namespaces_section_checks_owner_and_tags(project, run):
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text[: text.index("\nnamespaces:")] + text[text.index("\ntags:") :], encoding="utf-8"
    )
    note = project / "wiki/concepts/raw/note.md"
    note.write_text("---\nid: A/N-09\nowner: legal\ntags: [x]\n---\n# Note\n", encoding="utf-8")
    run(project, "read")
    found = [
        (f["code"], f["line"])
        for f in json.loads(run(project, "check", "--json").out)
        if f["file"] == "wiki/concepts/raw/note.md"
    ]
    assert found == [("E-OWNER-UNKNOWN", 3), ("E-TAG-UNKNOWN", 4)]


@pytest.mark.parametrize("empty", ["", " {}"])
def test_read_with_sections_without_entries_checks_no_value(project, run, empty):
    """A section without entries counts as a missing section."""
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    sections = "".join(f"\n{name}:{empty}" for name in ("owners", "namespaces", "tags"))
    path.write_text(text[: text.index("\nowners:")] + sections + "\n", encoding="utf-8")
    other = project / "discovery/features/A11Y/FR-02.md"
    content = other.read_text(encoding="utf-8").replace("owner: business", "owner: legal")
    other.write_text(content.replace("id: A11Y/FR-02", "id: XY/FR-02"), encoding="utf-8")
    run(project, "read")
    out = run(project, "check").out
    assert not [code for code in ("NAMESPACE", "OWNER", "TAG") if f"E-{code}-UNKNOWN" in out]
    data = json.loads(run(project, "explain", "--json").out)
    assert (data["owners"], data["namespaces"], data["tags"]) == (None, None, None)


# Fields in headings and block IDs that name no block

HEADING_AND_IDS = """
## Werkzeug (prerequisite:: [[Descale washing machine]])

| Teil | Werkzeug |
|---|---|
| Sieb | Bürste ^step-13 |
| Dichtung | Tuch | ^step-14
| Klappe | Münze | ^step-8

^step-9
Das Sieb trocknet an der Luft.

Die Klappe schließen. ^step-5

^step-6

^step-10
- Den Deckel schließen.

## Trocknen
^step-11
Das Sieb liegt auf einem Tuch.

Das Sieb nach einer Stunde einsetzen.
^step-12
Danach die Klappe schließen.

Die Klappe muss einrasten. ^step-21
Sie klickt hörbar. ^step-22

## Prüfen (based on:: [[Tip from the plumber]]) ^step-15

Das Sieb sitzt fest.
"""


def test_household_with_field_in_heading_and_misplaced_ids_gives_findings(tmp_path, run):
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    steps = root / "instructions" / "Clean lint filter.md"
    steps.write_text(steps.read_text(encoding="utf-8") + HEADING_AND_IDS, encoding="utf-8")
    # a file without front matter
    other = root / "instructions" / "Bleed the heating.md"
    other.write_text("^step-7\n\n" + other.read_text(encoding="utf-8"), encoding="utf-8")
    run(root, "read")
    result = run(root, "check")
    steps_file = "instructions/Clean lint filter.md"
    after = (
        "An ID stands after its block, at the end of its last line or in its own line with a "
        "blank line after it."
    )

    def in_heading(line: int, field: str) -> str:
        return (
            f"E-FIELD-IN-HEADING {steps_file}:{line} The inline field '{field}' is in a heading. "
            "understander reads no fields in headings. A relationship of the whole document "
            "belongs in the front matter, a relationship of a part in a block with a block ID "
            "below the heading, such as a paragraph or a list item."
        )

    def in_table(line: int, block_id: str) -> str:
        return (
            f"E-BLOCK-ID-POSITION {steps_file}:{line} The block ID ^{block_id} names no block "
            "because the table has the ID ^step-8 further down. A table carries exactly one ID, "
            "the last one in it or after it."
        )

    assert result.out.splitlines() == [
        # instructions/Bleed the heating.md comes before instructions/Clean lint filter.md
        (
            "E-BLOCK-ID-POSITION instructions/Bleed the heating.md:1 The block ID ^step-7 is at "
            f"the start of the text and names no block. {after}"
        ),
        in_heading(11, "prerequisite"),
        # the table carries the ID of its last row, those at the end of a cell and of an inner
        # row name nothing
        in_table(15, "step-13"),
        in_table(16, "step-14"),
        (
            f"E-BLOCK-ID-POSITION {steps_file}:19 The block ID ^step-9 is directly before a line "
            f"of text and names no block. {after}"
        ),
        (
            f"E-BLOCK-ID-POSITION {steps_file}:22 The block ID ^step-5 names no block because the "
            "block gets the ID ^step-6 further down. A block carries exactly one ID, the last one."
        ),
        (
            f"E-BLOCK-ID-POSITION {steps_file}:30 The block ID ^step-11 is directly before a line "
            f"of text and names no block. {after}"
        ),
        (
            f"E-BLOCK-ID-POSITION {steps_file}:34 The block ID ^step-12 is directly before a line "
            f"of text and names no block. {after}"
        ),
        (
            f"E-BLOCK-ID-POSITION {steps_file}:37 The block ID ^step-21 is at the end of a line "
            "that is followed by more text of the same block without a blank line, and names no "
            f"block. {after}"
        ),
        # A heading with an ID gets the same message
        in_heading(40, "based on"),
    ]
    # The heading gives no relationship, the line with the ID before a list item stays a block
    # without text
    target = json.loads(run(root, "about", "Descale washing machine", "--json").out)
    assert {r["relation"] for r in target["incoming"]} == {"performed-per"}
    block = json.loads(run(root, "about", "Clean lint filter#^step-10", "--json").out)
    assert block["text"] == ""


TABLES = """
## Teile

Teil | Werkzeug
---|---
Klappe | Münze ^step-30

| Die Klappe klemmt im Winter. ^step-31

| Teil | Werkzeug |
|---|---|
| Sieb | Bürste | ^step-32
| Dichtung | Tuch | ^step-8
  ^observation-8
"""


def about_text(root: Path, run, node: str) -> str:
    return json.loads(run(root, "about", node, "--json").out)["text"]


def test_household_with_tables_like_obsidian_gives_blocks_and_findings(tmp_path, run):
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    steps = root / "instructions" / "Clean lint filter.md"
    steps.write_text(steps.read_text(encoding="utf-8") + TABLES, encoding="utf-8")
    run(root, "read")
    finding = (
        "E-BLOCK-ID-POSITION instructions/Clean lint filter.md:21 The block ID ^step-32 names no "
        "block because the table has the ID ^step-8 further down. A table carries exactly one "
        "ID, the last one in it or after it."
    )
    assert run(root, "check").out.splitlines() == [finding]
    name = "Clean lint filter#^"
    assert about_text(root, run, name + "step-30") == "Teil | Werkzeug ---|--- Klappe | Münze"
    assert about_text(root, run, name + "step-31") == "| Die Klappe klemmt im Winter."
    assert about_text(root, run, name + "step-8") == (
        "| Teil | Werkzeug | |---|---| | Sieb | Bürste | | Dichtung | Tuch |"
    )
    assert about_text(root, run, name + "observation-8") == ""


MORE_IDS = """
^step-40

Die Klappe schließen. ^step-5

^step-6

Das Sieb trocknet an der Luft.

  ^step-41
"""


def test_household_with_more_block_ids_like_obsidian_gives_blocks_and_findings(tmp_path, run):
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    steps = root / "instructions" / "Clean lint filter.md"
    steps.write_text(steps.read_text(encoding="utf-8") + MORE_IDS, encoding="utf-8")
    note = root / "notes" / "Tip from the plumber.md"
    text = note.read_text(encoding="utf-8")
    assert text.count("---\n\n# ") == 1
    note.write_text(text.replace("---\n\n# ", "---\n\n^step-7\n\n# "), encoding="utf-8")
    decision = root / "decisions" / "Buy new washing machine.md"
    link = '---\nbased on: "[[Tip from the plumber#^step-7]]"\n---\n'
    decision.write_text(link + decision.read_text(encoding="utf-8"), encoding="utf-8")
    run(root, "read")
    finding = (
        "E-BLOCK-ID-POSITION instructions/Clean lint filter.md:13 The block ID ^step-5 names no "
        "block because the block gets the ID ^step-6 further down. A block carries exactly one "
        "ID, the last one."
    )
    assert run(root, "check").out.splitlines() == [finding]
    name = "Clean lint filter#^"
    assert about_text(root, run, name + "step-6") == "Die Klappe schließen."
    # the list and its items are different blocks
    assert about_text(root, run, name + "step-40").startswith("Put a towel")
    assert about_text(root, run, name + "step-1").startswith("Put a towel")
    assert about_text(root, run, name + "step-41") == ""
    # the link to the ID after the front matter points to the document
    data = json.loads(run(root, "about", "Buy new washing machine", "--json").out)
    assert ("derives-from", "doc/notes/Tip from the plumber") in {
        (r["relation"], r["target"]) for r in data["outgoing"]
    }
    # The graph holds the ID in lowercase without ^
    query = "SELECT ?v WHERE { ?d u:frontMatterId ?v }"
    bindings = json.loads(run(root, "ask", query, "--json").out)["results"]["bindings"]
    assert [b["v"]["value"] for b in bindings] == ["step-7"]
    # An ID with it names the document, with or without ^ and in any case
    for node in (
        "Tip from the plumber#step-7",
        "Tip from the plumber#^STEP-7",
        "doc/notes/Tip from the plumber#^step-7",
    ):
        about = json.loads(run(root, "about", node, "--json").out)
        assert about["id"] == "doc/notes/Tip from the plumber"


LOG = "2026-11-02 Heating bled"


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (
            (f'---\ninformed by: "[[{LOG}#^observation-90]]"\n---\n', ""),
            (
                2,
                (
                    "'informed by' from doc/instructions/Bleed the heating to "
                    f"doc/logs/{LOG} is not allowed. From Instruction, 'informed by' may point "
                    "to: Observation in Maintenance log, Note."
                ),
            ),
        ),
        (
            ("", f" (based on:: [[{LOG}#^observation-90]]) ^step-20"),
            (
                3,
                (
                    "'based on' from doc/instructions/Bleed the heating#step-20 to "
                    f"doc/logs/{LOG} is not allowed. From Step in Instruction, 'based on' may "
                    "point to: Observation in Maintenance log, Note."
                ),
            ),
        ),
    ],
    ids=["front-matter", "inline-field"],
)
def test_household_with_link_to_id_after_front_matter_ends_rel_type_with_note(
    tmp_path, run, change: tuple[str, str], finding: tuple[int, str]
):
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    log = root / "logs" / f"{LOG}.md"
    text = log.read_text(encoding="utf-8")
    assert text.count("---\n\n# ") == 1
    log.write_text(text.replace("---\n\n# ", "---\n\n^observation-90\n\n# "), encoding="utf-8")
    steps = root / "instructions" / "Bleed the heating.md"
    text = steps.read_text(encoding="utf-8")
    sentence = "Once in autumn, before the heating season starts."
    assert text.count(sentence) == 1
    start, end = change
    steps.write_text(start + text.replace(sentence, sentence + end), encoding="utf-8")
    run(root, "read")
    line, message = finding
    # The sentence at the end of E-REL-TYPE after a link to the ID after the front matter
    note = FRONT_MATTER_NOTE.format(block_id="observation-90")
    assert run(root, "check").out.splitlines() == [
        f"E-REL-TYPE instructions/Bleed the heating.md:{line} {message} {note}"
    ]


def test_household_with_shared_folder_and_unquoted_links_gives_findings(tmp_path, run):
    root = household_with_shared_folder(tmp_path)
    decision = root / "decisions" / "Buy new washing machine.md"
    decision.write_text(
        "---\nbased on:\n  - [[Tip from the plumber]]\n---\n"
        + decision.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    result = run(root, "read")
    assert result.code == 0
    found = [(f["code"], f["file"], f["line"]) for f in index_rows(root, "findings")]
    logs = sorted(p.name for p in (root / "logs").glob("20*.md"))
    # A link to a log that is not read finds no document, until the log has type
    assert [f for f in found if f[0] != "E-LINK-TARGET"] == [
        ("E-FIELD-NO-LINK", "decisions/Buy new washing machine.md", 3),
        *(("E-TYPE-AMBIGUOUS", f"logs/{name}", 1) for name in logs),
    ]
    rows = index_rows(root, "findings")
    messages = {f["code"]: f["message"] for f in rows}
    assert messages["E-TYPE-AMBIGUOUS"] == (
        "The file lies in the folder logs of several document types. type: in the front matter "
        "names the type, `type: maintenance-log` for Maintenance log or `type: note` for Note."
    )
    # The link names the file and its finding and no similar names
    targets = {
        f["line"]: f["message"]
        for f in rows
        if f["code"] == "E-LINK-TARGET" and f["file"] == "decisions/Buy new washing machine.md"
    }
    assert targets[11] == (
        "Link target [[2026-09-20 Washing machine descaled#^observation-1]]: understander does "
        "not read the file logs/2026-09-20 Washing machine descaled.md because of the finding "
        "E-TYPE-AMBIGUOUS."
    )
    assert messages["E-FIELD-NO-LINK"] == (
        "The field 'based on' contains [[Tip from the plumber]] without quotation marks, and YAML "
        "reads it as a list in a list. In the front matter a wikilink stands in quotation marks, "
        'such as `"[[Tip from the plumber]]"`.'
    )
    # The logs are not read, the note in the same folder is
    listed = json.loads(run(root, "list", "--json").out)
    assert {d["type"] for d in listed} == {"decision", "instruction", "note"}
