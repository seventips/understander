import pytest
import yaml

from understander.config import parse
from understander.extract import (
    FRONT_MATTER_RE,
    body_start,
    extract,
    heading_fragment,
    iri_escape,
    markdown_files,
)

BASE = "https://example.org/p/"


@pytest.fixture
def config():
    return parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {"page": {"path": "wiki", "label": "Page"}},
            "block_types": {"open-question": {"abbreviation": "oq", "label": "Open question"}},
        }
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A11Y/FR 01", "A11Y/FR%2001"),
        ("maßstab", "maßstab"),
        ("a#b", "a%23b"),
        ("x`y`", "x%60y%60"),
        ("a&b=c", "a&b=c"),
        # first and last character of the range %xA0-D7FF of ucschar in RFC 3987
        (chr(0xA0), chr(0xA0)),
        (chr(0xD7FF), chr(0xD7FF)),
        # private use, allowed in RFC 3987 only in the query
        ("x" + chr(0xE000), "x%EE%80%80"),
    ],
)
def test_iri_escape_with_special_characters_encodes_them(text, expected):
    assert iri_escape(text) == expected


def test_heading_fragment_with_code_and_spaces_is_encoded():
    assert heading_fragment("Befehl `read`") == "befehl-%60read%60"
    assert heading_fragment("Offene  Fragen") == "offene-fragen"


# A path is encoded like an id, umlauts and ß stay


@pytest.mark.parametrize(
    ("name", "short"),
    [
        ("Maßstab.md", "doc/wiki/Maßstab"),
        ("Kühlschrank.md", "doc/wiki/Kühlschrank"),
        ("Mein Plan.md", "doc/wiki/Mein%20Plan"),
        ("Notiz #1 `neu`.md", "doc/wiki/Notiz%20%231%20%60neu%60"),
    ],
)
def test_document_iri_from_path_encodes_only_characters_not_allowed_in_iri(
    tmp_path, config, name, short
):
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / name).write_text("Text\n", encoding="utf-8")
    [document] = extract(tmp_path, config).documents
    assert document.iri == BASE + short
    assert document.title == name.removesuffix(".md")


def test_markdown_files_with_mixed_case_are_sorted_by_code_point(tmp_path, config):
    (tmp_path / "wiki").mkdir()
    for name in ("b.md", "B.md", "a.md", "c.MD", "d.txt"):
        (tmp_path / "wiki" / name).write_text("Text\n", encoding="utf-8")
    names = [rel for rel, _path in markdown_files(tmp_path, config)]
    # On a case-insensitive file system b.md and B.md are the same file
    assert names in (["wiki/B.md", "wiki/a.md", "wiki/b.md"], ["wiki/a.md", "wiki/b.md"])


def test_front_matter_at_end_of_file_is_read(tmp_path, config):
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / "a.md").write_text("---\ntags: [x]\n---", encoding="utf-8")
    [document] = extract(tmp_path, config).documents
    assert document.tags == ["x"]
    assert document.blocks == []


def test_blocks_under_duplicate_heading_have_no_section(tmp_path, config):
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / "a.md").write_text(
        "## Offene Fragen\n\n- Erste ^oq-1\n\n## Offene  fragen\n\n- Zweite ^oq-2\n",
        encoding="utf-8",
    )
    result = extract(tmp_path, config)
    [document] = result.documents
    assert [s.heading for s in document.sections] == ["Offene Fragen"]
    first, second = document.blocks
    assert first.section == document.iri + "#offene-fragen"
    assert second.text == "Zweite"
    assert second.section is None
    [finding] = result.findings
    assert (finding.code, finding.line) == ("E-FRAGMENT-DUPLICATE", 5)


def test_block_text_with_checkbox_and_list_marker_drops_them(tmp_path, config):
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / "a.md").write_text(
        "- [ ] Offen? ^oq-1\n- [x] Erledigt? ^oq-2\n1. Nummeriert? ^oq-3\n", encoding="utf-8"
    )
    [document] = extract(tmp_path, config).documents
    assert [b.text for b in document.blocks] == ["Offen?", "Erledigt?", "Nummeriert?"]


# ID from id or the path, type from type or the folder


@pytest.fixture
def two_types():
    return parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {
                "page": {"path": "wiki", "label": "Page"},
                "record": {"path": "records", "label": "Record", "id_required": True},
            },
        }
    )


def write(project, rel: str, text: str) -> None:
    path = project / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_document_with_id_and_without_type_takes_type_of_folder(tmp_path, two_types):
    write(tmp_path, "records/r1.md", "---\nid: R/1\n---\n# Erster Eintrag\n")
    result = extract(tmp_path, two_types)
    [document] = result.documents
    assert (document.iri, document.type, document.title) == (BASE + "R/1", "record", "R/1")
    assert result.findings == []


def test_document_with_type_in_front_matter_overrides_folder(tmp_path, two_types):
    write(tmp_path, "wiki/r2.md", "---\nid: R/2\ntype: record\ntitle: Zweiter\n---\n")
    [document] = extract(tmp_path, two_types).documents
    assert (document.type, document.title) == ("record", "Zweiter")


AMBIGUOUS = (
    "The file lies in the folder {folder} of several document types. type: in the front matter "
    "names the type, {options}."
)


@pytest.mark.parametrize(
    ("paths", "file", "folder", "options"),
    [
        (
            {"page": "wiki", "record": "wiki"},
            "wiki/a.md",
            "wiki",
            "`type: page` for Page or `type: record` for Record",
        ),
        (
            {"c": "wiki", "a": "wiki", "b": "wiki"},
            "wiki/sub/a.md",
            "wiki",
            "`type: a` for A, `type: b` for B or `type: c` for C",
        ),
        # the project folder is named .
        (
            {"page": ".", "record": "./"},
            "a.md",
            ".",
            "`type: page` for Page or `type: record` for Record",
        ),
    ],
    ids=["two-types", "three-types-in-subfolder", "project-folder"],
)
def test_document_without_type_in_shared_folder_gives_type_ambiguous(
    tmp_path, paths, file, folder, options
):
    # The file names no type and is not read, like with E-TYPE-UNKNOWN
    config = parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {k: {"path": v, "label": k.title()} for k, v in paths.items()},
        }
    )
    write(tmp_path, file, "---\ntitle: A\n---\n# A\n")
    first = min(paths)
    write(tmp_path, file.replace("a.md", "b.md"), f"---\ntype: {first}\n---\n# B\n")
    write(tmp_path, file.replace("a.md", "c.md"), "---\ntype:\n---\n# C\n")
    result = extract(tmp_path, config)
    assert [d.type for d in result.documents] == [first]
    # understander cannot know which type is meant, so the message names each
    message = AMBIGUOUS.format(folder=folder, options=options)
    # An empty type counts as a missing one
    assert [(f.code, f.file, f.line, f.message) for f in result.findings] == [
        ("E-TYPE-AMBIGUOUS", file, 1, message),
        ("E-TYPE-AMBIGUOUS", file.replace("a.md", "c.md"), 1, message),
    ]


@pytest.mark.parametrize("front_matter", ["type: recipe", "id: X/1\ntype: recipe", "type: 5"])
def test_document_with_unknown_type_reports_type_unknown(tmp_path, two_types, front_matter):
    write(tmp_path, "wiki/a.md", f"---\n{front_matter}\n---\n")
    result = extract(tmp_path, two_types)
    assert result.documents == []
    [finding] = result.findings
    assert (finding.code, finding.file, finding.line) == ("E-TYPE-UNKNOWN", "wiki/a.md", 1)


def test_document_without_id_of_type_with_id_required_reports_id_missing(tmp_path, two_types):
    write(tmp_path, "records/Ärger.md", "# Ärger mit dem Zähler\n")
    result = extract(tmp_path, two_types)
    [document] = result.documents
    assert document.iri == BASE + "doc/records/Ärger"
    assert document.title == "Ärger mit dem Zähler"
    [finding] = result.findings
    assert (finding.code, finding.file, finding.line) == ("E-ID-MISSING", "records/Ärger.md", 1)
    assert finding.message == (
        "The document has no id in the front matter. It is required for Record."
    )


def test_document_without_id_of_type_without_id_required_reports_nothing(tmp_path, two_types):
    write(tmp_path, "wiki/notiz.md", "---\ntype: page\ntitle: Notiz zum Einkauf\n---\nText\n")
    result = extract(tmp_path, two_types)
    [document] = result.documents
    assert (document.iri, document.title) == (BASE + "doc/wiki/notiz", "Notiz zum Einkauf")
    assert result.findings == []


def test_document_without_id_and_without_h1_has_file_name_as_title(tmp_path, two_types):
    write(tmp_path, "wiki/einkauf.md", "## Liste\n\n```\n# kein Titel\n```\n")
    [document] = extract(tmp_path, two_types).documents
    assert document.title == "einkauf"


def test_document_with_type_of_id_required_in_other_folder_reports_id_missing(tmp_path, two_types):
    write(tmp_path, "wiki/r3.md", "---\ntype: record\n---\n")
    [finding] = extract(tmp_path, two_types).findings
    assert finding.code == "E-ID-MISSING"


def test_same_id_in_two_files_reports_id_duplicate_for_second(tmp_path, two_types):
    write(tmp_path, "records/b.md", "---\nid: R/1\n---\n")
    write(tmp_path, "records/a.md", "---\nid: R/1\n---\n")
    result = extract(tmp_path, two_types)
    assert [d.file for d in result.documents] == ["records/a.md"]
    [finding] = result.findings
    assert (finding.code, finding.file, finding.line) == ("E-ID-DUPLICATE", "records/b.md", 1)
    assert finding.message == "The identifier R/1 also belongs to records/a.md."


# An id and the path of a file without id give the same identifier


@pytest.mark.parametrize(
    ("with_id", "without_id"), [("wiki/z.md", "wiki/a.md"), ("wiki/a.md", "wiki/b.md")]
)
def test_id_equal_to_path_of_other_file_reports_id_duplicate_for_second_path(
    tmp_path, two_types, with_id, without_id
):
    first, second = sorted([with_id, without_id])
    identifier = "doc/" + without_id.removesuffix(".md")
    write(tmp_path, with_id, f"---\nid: {identifier}\n---\n")
    write(tmp_path, without_id, "# Notiz\n")
    result = extract(tmp_path, two_types)
    assert [d.file for d in result.documents] == [first]
    [finding] = result.findings
    assert (finding.code, finding.file, finding.line) == ("E-ID-DUPLICATE", second, 1)
    assert finding.message == f"The identifier {identifier} also belongs to {first}."


def test_id_with_umlaut_equal_to_path_reports_id_duplicate(tmp_path, two_types):
    write(tmp_path, "wiki/notes/Kühlschrank.md", "# Kühlschrank\n")
    write(tmp_path, "wiki/zettel.md", "---\nid: doc/wiki/notes/Kühlschrank\n---\n")
    result = extract(tmp_path, two_types)
    assert [d.file for d in result.documents] == ["wiki/notes/Kühlschrank.md"]
    [finding] = result.findings
    assert (finding.code, finding.file) == ("E-ID-DUPLICATE", "wiki/zettel.md")


# An empty value of id or type counts as a missing key


@pytest.mark.parametrize("value", ["", " ''", ' "  "', " ~", " null"])
def test_document_with_empty_id_takes_path_and_reports_id_missing(tmp_path, two_types, value):
    write(tmp_path, "records/vorlage.md", f"---\nid:{value}\n---\n# Vorlage\n")
    result = extract(tmp_path, two_types)
    [document] = result.documents
    assert (document.iri, document.title) == (BASE + "doc/records/vorlage", "Vorlage")
    assert [f.code for f in result.findings] == ["E-ID-MISSING"]


def test_two_documents_with_empty_id_report_no_duplicate(tmp_path, two_types):
    write(tmp_path, "wiki/a.md", "---\nid:\n---\n")
    write(tmp_path, "wiki/b.md", "---\nid:\n---\n")
    result = extract(tmp_path, two_types)
    assert [d.iri for d in result.documents] == [BASE + "doc/wiki/a", BASE + "doc/wiki/b"]
    assert result.findings == []


@pytest.mark.parametrize("value", ["", " ''", ' "\t"'])
def test_document_with_empty_type_takes_type_of_folder(tmp_path, two_types, value):
    write(tmp_path, "records/r4.md", f"---\nid: R/4\ntype:{value}\n---\n")
    result = extract(tmp_path, two_types)
    [document] = result.documents
    assert document.type == "record"
    assert result.findings == []


# Code fences, code spans and field lines


@pytest.fixture
def related():
    return parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {"page": {"path": "wiki", "label": "Page"}},
            "block_types": {"claim": {"abbreviation": "clm", "label": "Claim"}},
            "relations": {
                "based-on": {"field": "based on", "meaning": "Rests on the target."},
                "refines": {"field": "refines", "meaning": "Makes the target more precise."},
            },
        }
    )


def markers_of(document) -> list[tuple[str | None, str]]:
    return [(m.relation.key if m.relation else None, m.link.raw) for m in document.markers]


@pytest.mark.parametrize(
    "fenced",
    [
        "~~~markdown\n```\n## Inside\n~~~\n",
        "````\n```\n## Inside\n````\n",
        "```\n## Inside\n```python\n## Inside too\n```\n",
        "```\n## Inside\n`````\n",
        "  ~~~\n## Inside\n  ~~~~ \n",
        "~~~ info with ` and ~~~\n## Inside\n~~~\n",
        "```\n## Inside\n``` x ```\n## Inside too\n```\n",
    ],
)
def test_code_fence_closes_only_with_same_character_at_least_as_long(tmp_path, config, fenced):
    write(tmp_path, "wiki/a.md", f"# A\n\n{fenced}\n## After\n\nText ^oq-1\n")
    [document] = extract(tmp_path, config).documents
    assert [s.heading for s in document.sections] == ["A", "After"]
    assert [b.iri.rsplit("#", 1)[1] for b in document.blocks] == ["oq-1"]


def test_backticks_with_backtick_after_them_open_no_fence(tmp_path, related):
    write(tmp_path, "wiki/b.md", "# B\n")
    text = (
        "# A\n\n```make test``` runs the tests.\n\n## After\n\nClaim (based on:: [[b]]). ^clm-1\n"
    )
    write(tmp_path, "wiki/a.md", text)
    document = next(d for d in extract(tmp_path, related).documents if d.file == "wiki/a.md")
    assert [s.heading for s in document.sections] == ["A", "After"]
    assert [b.iri.rsplit("#", 1)[1] for b in document.blocks] == ["clm-1"]
    assert markers_of(document) == [("based-on", "b")]


def test_title_from_first_h1_skips_heading_in_fence_of_other_character(tmp_path, config):
    write(tmp_path, "wiki/a.md", "~~~\n```\n# Inside\n~~~\n# Title\n")
    [document] = extract(tmp_path, config).documents
    assert document.title == "Title"


def test_block_text_keeps_inline_field_in_code_span(tmp_path, related):
    write(tmp_path, "wiki/b.md", "# B\n")
    write(tmp_path, "wiki/a.md", "Text `(based on:: [[b]])` here. ^clm-1\n")
    document = extract(tmp_path, related).documents[0]
    assert [b.text for b in document.blocks] == ["Text `(based on:: [[b]])` here."]
    assert markers_of(document) == []


def test_block_text_drops_field_in_brackets_with_code_span_inside(tmp_path, related):
    write(tmp_path, "wiki/b.md", "# B\n")
    write(tmp_path, "wiki/a.md", "Text (based on:: [[b]] `x`) here. ^clm-1\n")
    document = extract(tmp_path, related).documents[0]
    assert [b.text for b in document.blocks] == ["Text here."]
    assert markers_of(document) == [("based-on", "b")]


def test_line_with_field_in_brackets_is_no_field_line_and_stays_in_text(tmp_path, related):
    write(tmp_path, "wiki/b.md", "Claim ^clm-2\n")
    write(tmp_path, "wiki/a.md", "based on:: [[b]] (refines:: [[b#^clm-2]]) ^clm-3\n")
    document = extract(tmp_path, related).documents[0]
    assert [b.text for b in document.blocks] == ["based on:: [[b]]"]
    assert sorted(markers_of(document), key=str) == [("refines", "b#^clm-2"), (None, "b")]


def test_field_line_without_field_in_brackets_is_dropped_from_text(tmp_path, related):
    write(tmp_path, "wiki/b.md", "# B\n")
    write(tmp_path, "wiki/a.md", "Claim\nbased on:: [[b]] ^clm-1\n")
    document = extract(tmp_path, related).documents[0]
    assert [b.text for b in document.blocks] == ["Claim"]


def test_field_line_with_code_span_before_field_name_is_field_line(tmp_path, related):
    # The code span is left out, so the field name starts after it
    write(tmp_path, "wiki/b.md", "# B\n")
    write(tmp_path, "wiki/a.md", "Claim\n`c` based on:: [[b]] ^clm-1\n")
    result = extract(tmp_path, related)
    document = next(d for d in result.documents if d.file == "wiki/a.md")
    assert [b.text for b in document.blocks] == ["Claim"]
    assert markers_of(document) == [("based-on", "b")]
    assert result.findings == []


def test_heading_with_spaces_at_end_has_text_without_them(tmp_path, config):
    write(tmp_path, "wiki/a.md", "# A\n\n## Goal  \n")
    [document] = extract(tmp_path, config).documents
    assert [s.heading for s in document.sections] == ["A", "Goal"]


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("---\ntitle: X\n---", 3),
        ("---\ntitle: X\n---\n# A\n", 3),
        ("# A\n", 0),
    ],
)
def test_body_start_is_index_of_first_line_after_front_matter(text, start):
    assert body_start(FRONT_MATTER_RE.match(text)) == start


def test_tags_drop_one_leading_hash(tmp_path, config):
    write(tmp_path, "wiki/a.md", "---\ntags: ['#a', '##b', c]\n---\n")
    [document] = extract(tmp_path, config).documents
    assert document.tags == ["a", "#b", "c"]


def test_front_matter_nested_too_deeply_reports_front_matter_finding(tmp_path, config):
    write(tmp_path, "wiki/a.md", "---\nx: " + "[" * 500 + "]" * 500 + "\n---\n")
    result = extract(tmp_path, config)
    assert result.documents == []
    [finding] = result.findings
    assert (finding.code, finding.file, finding.line, finding.message) == (
        "E-FRONT-MATTER",
        "wiki/a.md",
        1,
        "The front matter is nested too deeply.",
    )


@pytest.fixture
def related_config():
    return parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {"page": {"path": "wiki", "label": "Page"}},
            "block_types": {"open-question": {"abbreviation": "oq", "label": "Open question"}},
            "relations": {
                "depends-on": {"field": "depends on", "meaning": "Depends on"},
                "refines": {"field": "refines", "meaning": "Refines"},
            },
        }
    )


def yaml_problem(text: str) -> str:
    """The problem as PyYAML names it, the whole error where it has no problem of its own."""
    with pytest.raises(yaml.YAMLError) as info:
        yaml.safe_load(text)
    return getattr(info.value, "problem", None) or str(info.value)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("---\ndepends on: none\n---\n# A\n", ("E-FIELD-NO-LINK", 2, ["'depends on'"])),
        ("# A\n\nText (depends on:: none) ^oq-1\n", ("E-FIELD-NO-LINK", 3, ["'depends on'"])),
        # spaces before :: are not part of the field name
        ("# A\n\ndepends on :: none\n", ("E-FIELD-NO-LINK", 3, ["'depends on'"])),
        (
            "# A\n\nText (other :: [[B]]) ^oq-1\n",
            ("E-FIELD-UNKNOWN", 3, ["'other'", "understander.yml"]),
        ),
        ("# A\n\nText (depends on:: [[B]])\n", ("E-FIELD-NO-BLOCK", 3, ["'depends on'"])),
        ("---\n- a\n- b\n---\n# A\n", ("E-FRONT-MATTER", 1, [])),
        # the YAML reader marks the end after the last line of the front matter
        ("---\ntags: [a\n\n---\n# A\n", ("E-FRONT-MATTER", 1, ["line 3"])),
        (
            "---\na: 1\nb: [\n---\n# A\n",
            (
                "E-FRONT-MATTER",
                1,
                ["line 3", f": {yaml_problem('a: 1' + chr(10) + 'b: [' + chr(10))}."],
            ),
        ),
        # an error of the YAML reader without position
        (
            "---\na: x" + chr(7) + "\n---\n# A\n",
            ("E-FRONT-MATTER", 1, [f": {yaml_problem('a: x' + chr(7) + chr(10))}."]),
        ),
        ("---\ntype: other\n---\n# A\n", ("E-TYPE-UNKNOWN", 1, ["'other'"])),
        ("# A\n\n## B\n\n## B\n", ("E-FRAGMENT-DUPLICATE", 5, ["#b", "line 3"])),
        ("# A\n\nOne ^oq-1\n\nTwo ^oq-1\n", ("E-FRAGMENT-DUPLICATE", 5, ["#oq-1", "line 3"])),
        ("# A\n\nText ^xy-1\n", ("E-BLOCK-TYPE", 3, ["xy-1", "'xy'", "oq"])),
        ("# A ^xy-1\n", ("E-BLOCK-TYPE", 1, ["xy-1", "'xy'", "oq"])),
    ],
)
def test_finding_from_reading_names_file_line_and_values(tmp_path, related_config, text, expected):
    code, line, values = expected
    write(tmp_path, "wiki/a.md", text)
    [finding] = extract(tmp_path, related_config).findings
    assert (finding.code, finding.file, finding.line) == (code, "wiki/a.md", line)
    assert finding.message
    for value in values:
        assert value in finding.message


def test_front_matter_after_unknown_field_and_field_without_link_reads_later_fields(
    tmp_path, related_config
):
    write(tmp_path, "wiki/a.md", '---\nother: "[[B]]"\ndepends on: none\nrefines: "[[B]]"\n---\n')
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line) for f in result.findings] == [
        ("E-FIELD-UNKNOWN", 2),
        ("E-FIELD-NO-LINK", 3),
    ]
    [document] = result.documents
    assert [(m.line, m.relation.key, m.link.path) for m in document.markers] == [
        (4, "refines", "B")
    ]


@pytest.mark.parametrize(
    ("body", "blocks"),
    [
        ("| a | b |\n|---|---|\n| 1 | 2 |\n^oq-1\n", [("oq-1", 3, None)]),
        ("| a |\n|---|\n| 1 |\n^oq-1\n\nAfter ^oq-2\n", [("oq-1", 3, None), ("oq-2", 8, "After")]),
        ("  | a |\n  |---|\n^oq-1\n", [("oq-1", 3, None)]),
        ("  > quoted\n^oq-1\n", [("oq-1", 3, "quoted")]),
        # an ID of its own under a heading names the heading
        ("^oq-1\n", [("oq-1", 1, "A")]),
        ("> X-Ray\n> more\n^oq-1\n", [("oq-1", 3, "X-Ray more")]),
        ("Text\n\n^oq-1\n", [("oq-1", 3, "Text")]),
        (
            "- item\n  continued ^oq-1\n- next ^oq-2\n",
            [("oq-1", 3, "item continued"), ("oq-2", 5, "next")],
        ),
        ("Text ^oq-1\n```\ncode ^oq-3\n```\n", [("oq-1", 3, "Text")]),
        ("One ^oq-1\n\nTwo ^oq-1\n\nThree ^oq-2\n", [("oq-1", 3, "One"), ("oq-2", 7, "Three")]),
    ],
)
def test_blocks_of_tables_quotes_lists_and_fences_get_their_id(
    tmp_path, related_config, body, blocks
):
    write(tmp_path, "wiki/a.md", "# A\n\n" + body)
    [document] = extract(tmp_path, related_config).documents
    found = [(b.iri.rsplit("#", 1)[1], b.line, b.text) for b in document.blocks]
    assert [(i, n) for i, n, _text in found] == [(i, n) for i, n, _text in blocks]
    for (_i, _n, text), (_j, _m, expected) in zip(found, blocks, strict=True):
        assert expected is None or text == expected


@pytest.mark.parametrize(
    ("body", "markers"),
    [
        # the pipe of an alias in a table is escaped as \\|
        ("| a |\n|---|\n| [[B\\|Alias]] |\n^oq-1\n", [(5, None, "B")]),
        ("Text [[B|Alias|more]] ^oq-1\n", [(3, None, "B")]),
        # inline field as a line of its own, with a space before ::
        ("- depends on :: [[B]] ^oq-1\n", [(3, "depends-on", "B")]),
        # a link right after the bracket of an inline field is a mention
        ("Text (depends on:: [[B]])[[C]] ^oq-1\n", [(3, "depends-on", "B"), (3, None, "C")]),
    ],
)
def test_link_in_body_points_to_target(tmp_path, related_config, body, markers):
    write(tmp_path, "wiki/a.md", "# A\n\n" + body)
    [document] = extract(tmp_path, related_config).documents
    found = [(m.line, m.relation and m.relation.key, m.link.path) for m in document.markers]
    assert sorted(found, key=str) == sorted(markers, key=str)


def test_front_matter_at_end_of_file_without_line_break_is_not_read_as_body(
    tmp_path, related_config
):
    write(tmp_path, "wiki/a.md", '---\ndepends on: "[[B]]"\n---')
    [document] = extract(tmp_path, related_config).documents
    assert [(m.line, m.relation and m.relation.key) for m in document.markers] == [
        (2, "depends-on")
    ]


def test_block_id_of_its_own_at_start_of_body_names_no_block(tmp_path, related_config):
    write(tmp_path, "wiki/a.md", "^oq-1\n")
    [document] = extract(tmp_path, related_config).documents
    assert document.blocks == []


def test_link_in_front_matter_with_yaml_escape_is_on_line_of_field(tmp_path, related_config):
    escaped = "[[B" + chr(92) + "u00e4]]"
    write(tmp_path, "wiki/a.md", f'---\ndepends on: "{escaped}"\n---\n')
    [document] = extract(tmp_path, related_config).documents
    [marker] = document.markers
    assert (marker.line, marker.link.path) == (2, "B" + chr(0xE4))


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("# Title  \n", "Title"),
        # Obsidian case z03: the heading is a block, the title has no block ID
        ("# Title ^oq-1\n\nText\n", "Title"),
        ("# Title  ^oq-1\n", "Title"),
    ],
)
def test_title_from_first_heading_has_no_spaces_or_block_id_at_end(tmp_path, config, text, title):
    write(tmp_path, "wiki/a.md", text)
    [document] = extract(tmp_path, config).documents
    assert document.title == title


# Block IDs and their first lines in Obsidian 1.14.4, from app.metadataCache.getFileCache(file)
# with the fields blocks and sections, for the ways Markdown tools draw block boundaries
# differently. The test compares the first line, Obsidian also gives the last.
OBSIDIAN_BLOCKS = [
    (
        "p1a-tabelle-nach-listenpunkt",
        "- Punkt eins\n| a | b |\n|---|---|\n| 1 | 2 |\n^tab-1\n",
        {"tab-1": 1},
    ),
    ("p1b-zitat-nach-listenpunkt", "- Punkt eins\n> Zitat\n^quo-1\n", {"quo-1": 1}),
    (
        "p1c-text-nach-zitat",
        "> Ich habe die Registrierung abgebrochen.\nDas sagte eine Testperson. ^quo-1\n",
        {"quo-1": 1},
    ),
    ("p1d-text-nach-tabelle", "| a | b |\n|---|---|\n| 1 | 2 |\nText danach ^oq-1\n", {"oq-1": 4}),
    ("p2a-absatz-id-leerzeile", "Text des Absatzes\n\n^oq-1\n", {"oq-1": 1}),
    ("p2b-absatz-id-direkt", "Text des Absatzes\n^oq-1\n", {"oq-1": 1}),
    ("p3a-id-nach-ueberschrift", "# Titel\n^oq-1\n", {"oq-1": 1}),
    ("p3b-id-nach-ueberschrift-leerzeile", "# Titel\n\n^oq-1\n", {"oq-1": 1}),
    ("p3c-id-am-anfang", "^oq-1\n", {}),
    ("p4a-id-bindestrich-am-ende", "Text ^ac-\n", {"ac-": 1}),
    ("p4b-id-normal", "Text ^ac-1\n", {"ac-1": 1}),
    (
        "p5-feld-leerzeichen",
        (
            "- depends on :: [[r-zitat-id-direkt]] ^oq-1\n\n"
            "Text (depends on :: [[r-zitat-id-direkt]]) ^oq-2\n"
        ),
        {"oq-2": 3, "oq-1": 1},
    ),
    ("q01-absatz-vor-zitat", "Text\n> Zitat ^quo-1\n", {"quo-1": 2}),
    ("q02-absatz-vor-tabelle", "Text\n| a | b |\n|---|---|\n| 1 | 2 |\n\n^tab-1\n", {"tab-1": 1}),
    ("q03-absatz-vor-liste", "Text\n- Punkt ^oq-1\n", {"oq-1": 2}),
    ("q04-zitat-vor-liste", "> Zitat\n- Punkt ^oq-1\n", {"oq-1": 2}),
    ("q05-tabelle-vor-liste", "| a |\n|---|\n| 1 |\n- Punkt ^oq-1\n", {"oq-1": 4}),
    ("q06-tabelle-vor-zitat", "| a |\n|---|\n| 1 |\n> Zitat ^quo-1\n", {"quo-1": 4}),
    ("q07-liste-vor-absatz", "- Punkt\nText ^oq-1\n", {"oq-1": 1}),
    ("q08-zitat-vor-tabelle", "> Zitat\n| a |\n|---|\n| 1 |\n\n^tab-1\n", {"tab-1": 1}),
    ("q09-absatz-vor-ueberschrift", "Text ^oq-1\n## B\n", {"oq-1": 1}),
    ("q10-listenpunkt-eingerueckt", "- Punkt\n  weiter ^oq-1\n", {"oq-1": 1}),
    ("q11-liste-id-direkt", "- eins\n- zwei\n^li-1\n", {"li-1": 2}),
    ("q12-zitat-id-am-zeilenende", "> Zitat ^quo-1\n", {"quo-1": 1}),
    ("r-liste-id-leerzeile", "- eins\n- zwei\n\n^li-1\n", {"li-1": 1}),
    ("r-tabelle-id-direkt", "| a | b |\n|---|---|\n| 1 | 2 |\n^tab-1\n", {"tab-1": 1}),
    ("r-tabelle-id-leerzeile", "| a | b |\n|---|---|\n| 1 | 2 |\n\n^tab-1\n", {"tab-1": 1}),
    ("r-zitat-id-direkt", "> Zitat\n^quo-1\n", {"quo-1": 1}),
    ("r-zitat-id-leerzeile", "> Zitat\n\n^quo-1\n", {"quo-1": 1}),
    (
        "w-regelkonform",
        (
            "# Titel\n\nAbsatz mit einer Aussage. ^oq-1\n\n- AK1: Punkt eins ^ac-1\n"
            "- AK2: Punkt zwei ^ac-2\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n^tab-1\n\n"
            "> Zitat Zeile eins\n> Zitat Zeile zwei\n\n^quo-1\n\n## Abschnitt\n\n"
            "Absatz mit Feld (depends on:: [[p4b-id-normal]]) ^oq-2\n\n- eins\n- zwei\n\n^li-1\n"
        ),
        {"oq-1": 3, "tab-1": 8, "quo-1": 14, "oq-2": 21, "li-1": 23, "ac-1": 5, "ac-2": 6},
    ),
    ("x01-ueberschrift-mit-id", "# Titel\n\n## Abschnitt ^oq-1\n\nText\n", {"oq-1": 3}),
    ("x02-liste-vor-ueberschrift", "- Punkt ^oq-1\n## B\n", {"oq-1": 1}),
    ("x03-zitat-vor-ueberschrift", "> Zitat ^quo-1\n## B\n", {"quo-1": 1}),
    ("x04-absatz-vor-zaun", "Text ^oq-1\n```\ncode\n```\n", {"oq-1": 1}),
    ("x05-liste-mit-ids-und-listen-id", "- eins ^ac-1\n- zwei\n\n^li-1\n", {"li-1": 1, "ac-1": 1}),
    ("x06-zwei-leerzeilen", "Text\n\n\n^oq-1\n", {"oq-1": 1}),
    (
        "x07-nummerierte-liste",
        "1. eins ^ac-1\n2. zwei ^ac-2\n\n^li-1\n",
        {"li-1": 1, "ac-1": 1, "ac-2": 2},
    ),
    (
        "x08-verschachtelte-liste",
        "- eins\n  - unter ^ac-1\n- zwei ^ac-2\n\n^li-1\n",
        {"li-1": 1, "ac-1": 2, "ac-2": 3},
    ),
    ("x09-zitat-mit-liste-id", "> - eins\n> - zwei\n\n^quo-1\n", {"quo-1": 1}),
    ("x10-id-nach-zaun", "```\ncode\n```\n\n^oq-1\n", {"oq-1": 1}),
    ("y01-liste-vor-zaun", "- Punkt ^oq-1\n```\ncode\n```\n", {"oq-1": 1}),
    ("y02-zitat-vor-zaun", "> Zitat ^quo-1\n```\ncode\n```\n", {"quo-1": 1}),
    ("y03-tabelle-vor-ueberschrift", "| a |\n|---|\n| 1 |\n## B\n", {}),
    ("y04-zitat-id-dann-liste", "> Zitat\n> weiter\n\n^quo-1\n- Punkt\n", {"quo-1": 4}),
    ("y05-zitat-id-dann-text", "> Zitat\n\n^quo-1\nText danach\n", {}),
    ("z01-id-unter-ueberschrift-dann-text", "# Titel\n^oq-1\nText\n", {}),
    ("z02-lockere-liste-id", "- a\n\n- b\n\n^li-1\n", {"li-1": 1}),
    ("z03-h1-mit-id", "# Titel ^oq-1\n\nText\n", {"oq-1": 1}),
    (
        "z04-lockere-liste-mit-ids",
        "- a ^ac-1\n\n- b ^ac-2\n\n^li-1\n",
        {"li-1": 1, "ac-1": 1, "ac-2": 3},
    ),
    ("z05-zwei-listen-id", "- a\n\nText\n\n- b\n\n^li-1\n", {"li-1": 5}),
]


@pytest.mark.parametrize(
    ("text", "expected"),
    [(text, expected) for _name, text, expected in OBSIDIAN_BLOCKS],
    ids=[name for name, _text, _expected in OBSIDIAN_BLOCKS],
)
def test_blocks_have_ids_and_first_lines_as_in_obsidian(tmp_path, related_config, text, expected):
    write(tmp_path, "wiki/a.md", text)
    [document] = extract(tmp_path, related_config).documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # the ID on the last line without a line feed names the list
        ("- a\n\n^oq-1", {"oq-1": 1}),
        # with a text line after it, the ID starts a paragraph and names nothing
        ("- a\n\n^oq-1\nText", {}),
        # an indented quote starts a new block after a paragraph
        ("Text\n  > Quote ^oq-1\n", {"oq-1": 2}),
        # an ID at the end of a row names the table
        ("| a |\n| - |\n| b | ^oq-1\n", {"oq-1": 1}),
    ],
)
def test_blocks_at_end_of_file_indented_or_in_table_have_ids_and_first_lines(
    tmp_path, related_config, text, expected
):
    write(tmp_path, "wiki/a.md", text)
    [document] = extract(tmp_path, related_config).documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("- one ^oq-1\n- two\n\n^oq-2\n", {"oq-1": "one", "oq-2": "one two"}),
        ("# Title\n\n## Section ^oq-1\n", {"oq-1": "Section"}),
        ("```\ncode  with\nlines\n```\n\n^oq-1\n", {"oq-1": "code with lines"}),
        ("> - one\n> - [ ] two\n\n^oq-1\n", {"oq-1": "one two"}),
        ("> Quote\n\n^oq-1\n- Item\n", {"oq-1": ""}),
        # a list after the ID of a list is a new list
        ("- a\n\n^oq-1\n\n- b\n", {"oq-1": "a"}),
    ],
)
def test_text_of_list_heading_code_fence_and_quote_is_their_content(
    tmp_path, related_config, text, expected
):
    write(tmp_path, "wiki/a.md", text)
    [document] = extract(tmp_path, related_config).documents
    assert {b.iri.rsplit("#", 1)[1]: b.text for b in document.blocks} == expected


def test_heading_with_id_is_block_in_its_own_section(tmp_path, related_config):
    write(tmp_path, "wiki/a.md", "# Title\n\n## Section ^oq-1\n")
    [document] = extract(tmp_path, related_config).documents
    [block] = document.blocks
    assert block.section == document.sections[-1].iri
    assert document.sections[-1].heading == "Section ^oq-1"


@pytest.mark.parametrize(
    ("text", "owner"),
    [
        # a list item without ID belongs to the list with ID
        ("- one (depends on:: [[B]])\n- two ^oq-1\n\n^oq-2\n", "#oq-2"),
        ("- one\n- two (depends on:: [[B]]) ^oq-1\n\n^oq-2\n", "#oq-1"),
    ],
)
def test_inline_field_belongs_to_smallest_block_with_id(tmp_path, related_config, text, owner):
    write(tmp_path, "wiki/a.md", text)
    result = extract(tmp_path, related_config)
    assert result.findings == []
    [marker] = result.documents[0].markers
    assert marker.source.endswith(owner)


@pytest.mark.parametrize(
    ("text", "codes"),
    [
        # fields and links in a code fence are not evaluated
        ("```\n(depends on:: [[B]]) [[C]]\n```\n\n^oq-1\n", []),
        # the list repeats the ID of the paragraph, so its items are not evaluated
        ("Text ^oq-1\n\n- one (depends on:: [[B]]) [[C]]\n\n^oq-1\n", ["E-FRAGMENT-DUPLICATE"]),
    ],
)
def test_lines_of_code_fence_or_ignored_list_give_no_markers(tmp_path, related_config, text, codes):
    write(tmp_path, "wiki/a.md", text)
    result = extract(tmp_path, related_config)
    assert [f.code for f in result.findings] == codes
    assert result.documents[0].markers == []


def test_ignored_list_item_keeps_fields_of_later_items(tmp_path, related_config):
    text = "Text ^oq-1\n\n- one ^oq-1\n- two (depends on:: [[B]]) ^oq-2\n"
    write(tmp_path, "wiki/a.md", text)
    result = extract(tmp_path, related_config)
    assert [f.code for f in result.findings] == ["E-FRAGMENT-DUPLICATE"]
    [marker] = result.documents[0].markers
    assert marker.source.endswith("#oq-2")


# Fields in headings and block IDs that name no block

TABLE_EARLIER = (
    "The block ID ^{} names no block because the table has the ID ^{} further down. A table "
    "carries exactly one ID, the last one in it or after it."
)
BEFORE_TEXT = (
    "The block ID ^{} is directly before a line of text and names no block. An ID stands after "
    "its block, at the end of its last line or in its own line with a blank line after it."
)
EARLIER = (
    "The block ID ^{} names no block because the block gets the ID ^{} further down. A block "
    "carries exactly one ID, the last one."
)
FRONT_EARLIER = (
    "The block ID ^{} names no block because the front matter gets the ID ^{} further down. The "
    "front matter carries exactly one ID, the last one."
)
INNER_LINE = (
    "The block ID ^{} is at the end of a line that is followed by more text of the same block "
    "without a blank line, and names no block. An ID stands after its block, at the end of its "
    "last line or in its own line with a blank line after it."
)
START = (
    "The block ID ^{} is at the start of the text and names no block. An ID stands after its "
    "block, at the end of its last line or in its own line with a blank line after it."
)


@pytest.mark.parametrize(
    ("text", "finding", "blocks"),
    [
        # the table carries the ID on the line after it, the one in the row names nothing
        (
            "# A\n\n| a |\n|---|\n| 1 | ^xx-1\n^oq-2\n",
            (5, TABLE_EARLIER.format("xx-1", "oq-2")),
            {"oq-2": 3},
        ),
        ("# A\n\n^xx-1\nText ^oq-2\n", (3, BEFORE_TEXT.format("xx-1")), {"oq-2": 3}),
        ("# A\n^xx-1\nText\n", (2, BEFORE_TEXT.format("xx-1")), {}),
        ("# A\n\n```\ncode\n```\n^xx-1\nText\n", (6, BEFORE_TEXT.format("xx-1")), {}),
        # between two lines of a paragraph, list item or quote the ID line belongs to the block
        ("# A\n\nFirst\n^xx-1\nLast\n", (4, BEFORE_TEXT.format("xx-1")), {}),
        ("# A\n\nFirst\n^xx-1\nLast ^oq-2\n", (4, BEFORE_TEXT.format("xx-1")), {"oq-2": 3}),
        ("# A\n\n- First\n^xx-1\n  Last\n", (4, BEFORE_TEXT.format("xx-1")), {}),
        ("# A\n\n> First\n^xx-1\n> Last\n", (4, BEFORE_TEXT.format("xx-1")), {}),
        # an ID at the end of a line that more text of the same block follows names nothing
        ("# A\n\nFirst ^xx-1\nLast\n", (3, INNER_LINE.format("xx-1")), {}),
        ("# A\n\nFirst ^xx-1\nLast ^oq-2\n", (3, INNER_LINE.format("xx-1")), {"oq-2": 3}),
        ("# A\n\n- First ^xx-1\n  Last\n", (3, INNER_LINE.format("xx-1")), {}),
        ("# A\n\n- First ^xx-1\nlazy\n", (3, INNER_LINE.format("xx-1")), {}),
        ("# A\n\n> First ^xx-1\n> Last\n", (3, INNER_LINE.format("xx-1")), {}),
        # a table line after the ID continues the paragraph that the ID line starts
        ("# A\n\n^xx-1\n| a |\n", (3, BEFORE_TEXT.format("xx-1")), {}),
        # a block carries the last of its IDs
        ("# A\n\nText ^xx-1\n\n^oq-1\n", (3, EARLIER.format("xx-1", "oq-1")), {"oq-1": 3}),
        ("# A ^xx-1\n\n^oq-1\n\nText\n", (1, EARLIER.format("xx-1", "oq-1")), {"oq-1": 1}),
        ("# A\n## B ^xx-1\n^oq-1\n", (2, EARLIER.format("xx-1", "oq-1")), {"oq-1": 2}),
        ("- a\n- b\n\n^xx-1\n\n^oq-1\n", (4, EARLIER.format("xx-1", "oq-1")), {"oq-1": 1}),
        ("> a ^xx-1\n\n^oq-1\n", (1, EARLIER.format("xx-1", "oq-1")), {"oq-1": 1}),
        ("```\na\n```\n^xx-1\n\n^oq-1\n", (4, EARLIER.format("xx-1", "oq-1")), {"oq-1": 1}),
        ("^xx-1\n\n# A\n", (1, START.format("xx-1")), {}),
        # after the front matter the ID names it, and it carries the last one
        ("---\ntitle: A\n---\n^xx-1\n\n^oq-1\n", (4, FRONT_EARLIER.format("xx-1", "oq-1")), {}),
        ("---\ntitle: A\n---\n^xx-1\nText\n", (4, BEFORE_TEXT.format("xx-1")), {}),
        ("# A\r\n\r\n^xx-1\r\nText\r\n", (3, BEFORE_TEXT.format("xx-1")), {}),
    ],
    ids=[
        "table-row-and-line-after",
        "before-text",
        "directly-after-heading",
        "directly-after-fence",
        "between-lines-of-paragraph",
        "between-lines-and-id-at-end",
        "between-lines-of-item",
        "between-lines-of-quote",
        "end-of-inner-line-of-paragraph",
        "end-of-inner-line-and-id-at-end",
        "end-of-inner-line-of-item",
        "end-of-inner-line-of-item-and-lazy-line",
        "end-of-inner-line-of-quote",
        "before-table-line",
        "earlier-of-paragraph",
        "earlier-of-heading",
        "earlier-of-heading-line-after",
        "earlier-of-list",
        "earlier-of-quote",
        "earlier-of-code-fence",
        "start",
        "earlier-of-front-matter",
        "after-front-matter-before-text",
        "crlf",
    ],
)
def test_block_id_that_names_no_block_gives_finding_on_its_line(
    tmp_path, related_config, text, finding, blocks
):
    # xx is no abbreviation: an ID with E-BLOCK-ID-POSITION gets no E-BLOCK-TYPE
    write(tmp_path, "wiki/a.md", text)
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-BLOCK-ID-POSITION", *finding)
    ]
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == blocks


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        # an ID at the end of the last line of a list item names it before the next item
        ("- First ^oq-1\n- Second\n", {"oq-1": 3}),
        # an ID line that ends a block names it, also before a new block
        ("First\n^oq-1\n- Item\n", {"oq-1": 3}),
        ("- First\n^oq-1\n- Second\n", {"oq-1": 3}),
        ("> First\n^oq-1\n- Item\n", {"oq-1": 3}),
        ("First\n^oq-1\n", {"oq-1": 3}),
    ],
    ids=["id-at-end-of-item", "paragraph", "item", "quote", "end-of-file"],
)
def test_block_id_at_end_of_its_block_or_of_inner_line_gives_no_finding(
    tmp_path, related_config, text, blocks
):
    write(tmp_path, "wiki/a.md", "# A\n\n" + text)
    result = extract(tmp_path, related_config)
    assert result.findings == []
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == blocks


@pytest.mark.parametrize(
    "following", ["- Item\n", "> Quote\n", "```\ncode\n```\n"], ids=["item", "quote", "fence"]
)
def test_block_id_followed_by_new_block_is_block_without_text(tmp_path, related_config, following):
    write(tmp_path, "wiki/a.md", "# A\n\n^oq-1\n" + following)
    result = extract(tmp_path, related_config)
    assert result.findings == []
    [document] = result.documents
    first = document.blocks[0]
    assert (first.iri.rsplit("#", 1)[1], first.line, first.text) == ("oq-1", 3, "")


IN_HEADING = (
    "The inline field '{}' is in a heading. understander reads no fields in headings. A "
    "relationship of the whole document belongs in the front matter, a relationship of a part in "
    "a block with a block ID below the heading, such as a paragraph or a list item."
)


@pytest.mark.parametrize(
    ("heading", "fields"),
    [
        ("## B (depends on:: [[C]])", ["depends on"]),
        ("## B [depends on:: [[C]], [[D]]]", ["depends on"]),
        ("## depends on:: [[C]]", ["depends on"]),
        # a relation without link and an unknown field with link give only this finding
        ("## B (depends on:: soon)", ["depends on"]),
        ("## B (depends on :: soon)", ["depends on"]),
        ("## B (source:: [[C]])", ["source"]),
        ("## B (depends on:: [[C]]) (refines:: [[D]])", ["depends on", "refines"]),
        # a heading with an ID is a block, and its fields stay unread
        ("## B (depends on:: [[C]]) ^oq-1", ["depends on"]),
        ("## Über (depends on:: [[C|Ä]])", ["depends on"]),
        # without relation and link, and in a code span, a field gives no finding
        ("## B (status:: draft)", []),
        ("## B `(depends on:: [[C]])`", []),
    ],
)
def test_field_in_heading_gives_finding_and_no_relationship(
    tmp_path, related_config, heading, fields
):
    write(tmp_path, "wiki/a.md", f"# A\n\n{heading}\n\nText\n")
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-FIELD-IN-HEADING", 3, IN_HEADING.format(name)) for name in fields
    ]
    [document] = result.documents
    assert document.markers == []


def test_field_in_heading_in_code_fence_gives_no_finding(tmp_path, related_config):
    write(tmp_path, "wiki/a.md", "# A\n\n```\n## B (depends on:: [[C]])\n```\n")
    assert extract(tmp_path, related_config).findings == []


# Tables and block IDs like the parser of Obsidian


@pytest.mark.parametrize(
    ("table", "findings", "blocks"),
    [
        # at the end of a row or of a cell before the next |, in any row, the ID names the table
        ("| a | b ^oq-1 |\n|---|---|\n| 1 | 2 |\n", [], {"oq-1": 3}),
        ("| a | b |\n|---|---|\n| 1 ^oq-1 | 2 |\n| 3 | 4 |\n", [], {"oq-1": 3}),
        ("| a | b |\n|---|---|\n| 1 | 2 | ^oq-1\n| 3 | 4 |\n", [], {"oq-1": 3}),
        ("| a | b ^oq-1 |\n", [], {}),
        # the table carries the last ID, in it, in the line after it or after a blank line
        ("| a |\n|---|\n| 1 ^xx-1 | 2 ^oq-2\n", [(5, "xx-1", "oq-2")], {"oq-2": 3}),
        ("| a |\n|---|\n| 1 ^xx-1 |\n^oq-2\n", [(5, "xx-1", "oq-2")], {"oq-2": 3}),
        ("| a |\n|---|\n| 1 | ^xx-1\n\n^oq-2\n", [(5, "xx-1", "oq-2")], {"oq-2": 3}),
        (
            "| a ^xx-1 |\n|---|\n| 1 |\n^xx-2\n\n^oq-3\n",
            [(3, "xx-1", "oq-3"), (6, "xx-2", "oq-3")],
            {"oq-3": 3},
        ),
        # in a code span, after an escaped pipe, in the middle of a cell and without a space
        # before ^, no ID
        ("| a |\n|---|\n| `x ^xx-1` |\n", [], {}),
        ("| a |\n|---|\n| 1 ^xx-1 \\| 2 |\n", [], {}),
        ("| a |\n|---|\n| 1 ^xx-1 more |\n", [], {}),
        ("| a |\n|---|\n| x^2 |\n", [], {}),
    ],
    ids=[
        "cell-of-header",
        "cell-of-inner-row",
        "end-of-inner-row",
        "without-delimiter-row",
        "two-in-one-row",
        "line-after-table",
        "after-blank-line",
        "three",
        "code-span",
        "escaped-pipe",
        "middle-of-cell",
        "no-space",
    ],
)
def test_block_id_in_table_names_it_and_earlier_one_gives_finding(
    tmp_path, related_config, table, findings, blocks
):
    write(tmp_path, "wiki/a.md", "# A\n\n" + table)
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-BLOCK-ID-POSITION", line, TABLE_EARLIER.format(block_id, existing))
        for line, block_id, existing in findings
    ]
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == blocks


P2 = "| a | b |\n|---|---|\n| c | d |\n"
N2 = "a | b\n---|---\nc | d\n"


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        # without | at the start of the lines; an ID at the end of a cell names only a table
        ("a | b\n---|---\nc ^oq-1 | d\n", {"oq-1": 3}),
        ("a |\n---|\nc ^oq-1 |\n", {"oq-1": 3}),
        ("a | b\n:|:\nc ^oq-1 | d\n", {"oq-1": 3}),
        ("a \\| b\n---|---\nc ^oq-1 | d\n", {"oq-1": 3}),
        ("| a | b | c |\n|---|---|\n| d ^oq-1 | e |\n", {"oq-1": 3}),
        # with | at the start, each row starts with | and holds another one
        (P2 + "| e ^oq-1 |\n", {"oq-1": 3}),
        (P2 + "e | f ^oq-1\n", {"oq-1": 6}),
        (P2 + "| e ^oq-1\n", {"oq-1": 6}),
        (P2 + "  | e | f | ^oq-1\n", {"oq-1": 6}),
        (P2 + "|| e\n| f ^oq-1 |\n", {"oq-1": 3}),
        ("| a | b |\n| :-- | --: |\n| c ^oq-1 | d |\n", {"oq-1": 3}),
        # without | at the start, no row starts with |, and any line with | is a row
        (N2 + "e | f ^oq-1\n", {"oq-1": 3}),
        (N2 + "# e | f ^oq-1\n", {"oq-1": 3}),
        (N2 + "- e | f ^oq-1\n", {"oq-1": 3}),
        (N2 + "x `a|b` ^oq-1\n", {"oq-1": 3}),
        (N2 + "| e | f | ^oq-1\n", {"oq-1": 6}),
        (N2 + "bar ^oq-1\n", {"oq-1": 6}),
        # no table: a delimiter row of other characters, without - or :, or with another start
        ("a | b\n---|--- x\nc ^oq-1 | d\n", {}),
        ("| a | b |\n| | |\n| c ^oq-1 | d |\n", {}),
        ("| a | b |\n---|---\n| c ^oq-1 | d |\n", {}),
        ("| a\n|---|\n| c ^oq-1 |\n", {}),
        ("| a |\n|---\n| c ^oq-1 |\n", {}),
        # lines with | without a delimiter row are a paragraph
        ("| The flap sticks in winter. ^oq-1\n", {"oq-1": 3}),
        ("| a | b |\n| c | d | ^oq-1\n", {"oq-1": 3}),
        # the header starts a block: after a heading, but not after a paragraph or list item
        ("## B\n| a |\n|---|\n| c ^oq-1 |\n", {"oq-1": 4}),
        ("Text\n| a |\n|---|\n| c ^oq-1 |\n", {}),
        ("- a | b\n---|---\nc ^oq-1 | d\n", {}),
        ("> a | b\n---|---\nc ^oq-1 | d\n", {}),
    ],
    ids=[
        "no-outer-pipes",
        "trailing-pipes",
        "colon-delimiter",
        "escaped-pipe-in-header",
        "cells-differ",
        "row-with-pipes",
        "row-without-leading-pipe-ends",
        "row-with-one-pipe-ends",
        "indented-row-ends",
        "row-with-pipe-right-after-first",
        "delimiter-with-each-character",
        "row-without-pipes",
        "heading-is-row",
        "list-item-is-row",
        "pipe-in-code-span",
        "row-with-leading-pipe-ends",
        "line-without-pipe-ends",
        "delimiter-with-other-character",
        "delimiter-without-dash",
        "delimiter-without-leading-pipe",
        "header-with-one-pipe",
        "delimiter-with-one-pipe",
        "line-with-pipe",
        "lines-with-pipes",
        "after-heading",
        "after-paragraph",
        "list-item-header",
        "quote-header",
    ],
)
def test_table_has_header_delimiter_row_and_rows_as_in_obsidian(
    tmp_path, related_config, text, blocks
):
    # Which lines form a table follows the parser of Obsidian
    write(tmp_path, "wiki/a.md", "# A\n\n" + text)
    result = extract(tmp_path, related_config)
    assert result.findings == []
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == blocks
    # a heading that is a row of a table forms no section
    assert not any("|" in s.heading for s in document.sections)


def test_text_of_table_has_no_block_ids(tmp_path, related_config):
    write(tmp_path, "wiki/a.md", "# A\n\n| a ^xx-1 |\n|---|\n| b ^oq-1 |\n")
    [document] = extract(tmp_path, related_config).documents
    assert [b.text for b in document.blocks] == ["| a | |---| | b |"]


@pytest.mark.parametrize(
    ("following", "findings", "blocks"),
    [
        # a line with only an ID names the table only before a blank line or the end
        ("^xx-1\nText\n", [(6, BEFORE_TEXT.format("xx-1"))], {}),
        ("^xx-1\n| c |\n", [(6, BEFORE_TEXT.format("xx-1"))], {}),
        ("^xx-1\n^oq-2\n", [(6, BEFORE_TEXT.format("xx-1"))], {"oq-2": 6}),
        ("^oq-1\n- Item\n", [], {"oq-1": 6}),
        ("^oq-1\n## B\n", [], {"oq-1": 6}),
        # an indented line starts a paragraph
        ("  ^oq-1\n", [], {"oq-1": 6}),
        ("\t^oq-1\n", [], {"oq-1": 6}),
        ("    ^oq-1\n", [], {"oq-1": 6}),
        ("  ^xx-1\nText\n", [(6, INNER_LINE.format("xx-1"))], {}),
    ],
    ids=[
        "before-text",
        "before-line-with-pipe",
        "before-id-line",
        "before-list-item",
        "before-heading",
        "indented",
        "tab",
        "four-spaces",
        "indented-before-text",
    ],
)
def test_block_id_line_after_table_names_it_only_before_blank_line(
    tmp_path, related_config, following, findings, blocks
):
    write(tmp_path, "wiki/a.md", "# A\n\n| a |\n|---|\n| b |\n" + following)
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-BLOCK-ID-POSITION", *finding) for finding in findings
    ]
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == blocks


# More block IDs like the parser of Obsidian


@pytest.mark.parametrize(
    ("text", "front_matter_id"),
    [
        ("---\ntitle: A\n---\n^fm-1\n", "fm-1"),
        ("---\ntitle: A\n---\n\n\n^FM-1\n\n# A\n", "fm-1"),
        ("---\r\ntitle: A\r\n---\r\n\r\n^fm-1\r\n", "fm-1"),
        # after a heading or without front matter the ID does not name the front matter
        ("---\ntitle: A\n---\n# A\n\n^oq-1\n", None),
    ],
    ids=["directly", "after-blank-lines", "crlf", "after-heading"],
)
def test_block_id_after_front_matter_names_it_without_part_or_finding(
    tmp_path, related_config, text, front_matter_id
):
    # as bytes, so that Windows writes no \r before each \n
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / "a.md").write_bytes(text.encode())
    result = extract(tmp_path, related_config)
    assert result.findings == []
    [document] = result.documents
    assert document.front_matter_id == front_matter_id
    assert [b.iri.rsplit("#", 1)[1] for b in document.blocks] == (
        [] if front_matter_id else ["oq-1"]
    )


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        # an indented line with only an ID after the front matter or a blank line is a block
        ("---\ntitle: A\n---\n  ^oq-1\n", {"oq-1": 4}),
        ("---\ntitle: A\n---\n\n  ^oq-1\n", {"oq-1": 5}),
        ("# A\n\nText\n\n  ^oq-1\n", {"oq-1": 5}),
        ("# A\n\nText\n\n\t^oq-1\n", {"oq-1": 5}),
        # after the front matter and before a new block the ID line is a block without text
        ("---\ntitle: A\n---\n^oq-1\n- Item\n", {"oq-1": 4}),
        ("---\ntitle: A\n---\n^oq-1\n# A\n", {"oq-1": 4}),
        # a list and its last item are different blocks, each with its ID
        ("- a ^oq-1\n\n^oq-2\n", {"oq-1": 1, "oq-2": 1}),
        ("- a\n^oq-1\n\n^oq-2\n", {"oq-1": 1, "oq-2": 1}),
    ],
    ids=[
        "indented-after-front-matter",
        "indented-after-blank-line-after-front-matter",
        "indented-after-blank-line",
        "tab-after-blank-line",
        "after-front-matter-before-list-item",
        "after-front-matter-before-heading",
        "list-and-item",
        "list-and-item-line-after",
    ],
)
def test_indented_block_id_line_is_own_block_and_list_differs_from_item(
    tmp_path, related_config, text, blocks
):
    write(tmp_path, "wiki/a.md", text)
    result = extract(tmp_path, related_config)
    assert result.findings == []
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == blocks
    assert document.front_matter_id is None


def test_list_carries_last_id_after_blank_lines_and_item_keeps_its_own(tmp_path, related_config):
    write(tmp_path, "wiki/a.md", "- a ^oq-1\n\n^xx-2\n\n^oq-3\n")
    result = extract(tmp_path, related_config)
    assert [(f.line, f.message) for f in result.findings] == [(3, EARLIER.format("xx-2", "oq-3"))]
    [document] = result.documents
    assert {b.iri.rsplit("#", 1)[1]: b.line for b in document.blocks} == {"oq-1": 1, "oq-3": 1}


UNQUOTED = (
    "The field '{}' contains [[{}]] without quotation marks, and YAML reads it as a list in a "
    'list. In the front matter a wikilink stands in quotation marks, such as `"[[{}]]"`.'
)


@pytest.mark.parametrize(
    ("front_matter", "findings", "targets"),
    [
        ("depends on: [[B]]", [(2, "B")], []),
        ("depends on:\n  - [[B]]", [(3, "B")], []),
        # each entry its own finding, also next to a link in quotation marks
        ('depends on:\n  - "[[C]]"\n  - [[B]]\n  - [[D|d]]', [(4, "B"), (5, "D|d")], ["C"]),
        ("depends on:\n  - [[B]]\n  - [[B]]", [(3, "B"), (4, "B")], []),
        # YAML reads a date and a number, the target is the value as text
        ("depends on: [[2026-03-14]]", [(2, "2026-03-14")], []),
        ("depends on:\n  - [[42]]", [(3, "42")], []),
    ],
    ids=["value", "list-item", "next-to-link", "twice", "date", "number"],
)
def test_wikilink_without_quotes_in_front_matter_gives_finding_per_entry(
    tmp_path, related_config, front_matter, findings, targets
):
    write(tmp_path, "wiki/a.md", f"---\n{front_matter}\n---\n# A\n")
    for name in ("B", "C", "D", "2026-03-14", "42"):
        write(tmp_path, f"wiki/{name}.md", f"# {name}\n")
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-FIELD-NO-LINK", line, UNQUOTED.format("depends on", target, target))
        for line, target in findings
    ]
    [document] = [d for d in result.documents if d.file == "wiki/a.md"]
    assert markers_of(document) == [("depends-on", target) for target in targets]


@pytest.mark.parametrize(
    "value",
    ["[[true]]", "[[B: C]]", "[[B], [C]]", "[[]]", "[B]"],
    ids=["bool", "mapping", "two-lists", "empty", "one-level"],
)
def test_other_lists_in_front_matter_give_finding_without_link(tmp_path, related_config, value):
    write(tmp_path, "wiki/a.md", f"---\ndepends on: {value}\n---\n# A\n")
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-FIELD-NO-LINK", 2, "The field 'depends on' has no link.")
    ]


@pytest.mark.parametrize("value", ["[[B]]", "\n  - [[B]]"], ids=["value", "list-item"])
def test_wikilink_without_quotes_at_unknown_field_gives_field_unknown(
    tmp_path, related_config, value
):
    # A typo in the field name stands out as with quotation marks
    write(tmp_path, "wiki/a.md", f"---\ndepnds on: {value}\n---\n# A\n")
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line) for f in result.findings] == [("E-FIELD-UNKNOWN", 2)]


QUOTES = (
    ' In the front matter a wikilink stands in quotation marks, such as `"[[target]]"`, several '
    "as a list with one link per line."
)


@pytest.mark.parametrize(
    ("front_matter", "line", "hint"),
    [
        ("title: A\ndepends on: [[B]], [[C]]", 3, True),
        ("depends on: [[B]] from the service", 2, True),
        ('depends on: "[[B]]", "[[C]]"', 2, True),
        ("depends on:\n  - [[B]], [[C]]", 3, True),
        # YAML names the next line, which has no wikilink
        ("depends on: [[B]\ntitle: A", 3, False),
        ("title: [a\nowner: b", 3, False),
    ],
    ids=["two-links", "text-after-link", "quoted-with-comma", "list-item", "next-line", "no-link"],
)
def test_invalid_front_matter_with_wikilink_in_line_of_problem_adds_sentence(
    tmp_path, related_config, front_matter, line, hint
):
    # The sentence stands only if YAML names a line and it holds [[
    write(tmp_path, "wiki/a.md", f"---\n{front_matter}\n---\n# A\n")
    [finding] = extract(tmp_path, related_config).findings
    assert (finding.code, finding.line) == ("E-FRONT-MATTER", 1)
    assert f"is not valid YAML in line {line}: " in finding.message
    assert finding.message.endswith(QUOTES) is hint


def test_each_earlier_block_id_after_front_matter_names_last_one(tmp_path, related_config):
    write(tmp_path, "wiki/a.md", "---\ntitle: A\n---\n^xx-1\n\n^xy-2\n\n^oq-1\n")
    result = extract(tmp_path, related_config)
    assert [(f.code, f.line, f.message) for f in result.findings] == [
        ("E-BLOCK-ID-POSITION", 4, FRONT_EARLIER.format("xx-1", "oq-1")),
        ("E-BLOCK-ID-POSITION", 6, FRONT_EARLIER.format("xy-2", "oq-1")),
    ]
