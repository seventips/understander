"""The rules of specsgraph in check."""

import json

import pytest

from understander.extract import tag_problem

HEAD = "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
# Nine lists in each list, eight levels deep: str() of a8 would give gigabytes of text
ALIASES = "a0: &a0 [x, x, x, x, x, x, x, x, x]\n" + "".join(
    f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 9)
)
# A tag with a no-break space, built with chr so that the source shows its code
NO_BREAK = "a" + chr(0xA0) + "b"
TYPES = "  note: {label: Note, path: notes, prefix: NT}\n  log: {label: Log, path: logs}\n"
PARTS = "block_types:\n  step: {abbreviation: stp, label: Step}\n"


@pytest.fixture
def project(tmp_path, run):
    """A project with the given document types, relations and documents; returns the findings
    of check as (code, file, line, message)."""

    def write(documents: dict[str, str], types: str = TYPES, relations: str = ""):
        config = HEAD + "document_types:\n" + types + PARTS
        config += "relations:\n" + relations if relations else ""
        (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
        for name, content in documents.items():
            path = tmp_path / f"{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
        assert run(tmp_path, "read").code == 0
        result = run(tmp_path, "check", "--json")
        return [(f["code"], f["file"], f["line"], f["message"]) for f in json.loads(result.out)]

    return write


def places(findings) -> list[tuple[str, str, int]]:
    return [(code, file, line) for code, file, line, _ in findings]


# Required metadata gives E-METADATA-MISSING and E-ID-MISSING


def test_missing_required_metadata_gives_one_finding_each_at_line_1(project):
    types = "  note: {label: Note, path: notes, required_metadata: [title, owner, tags]}\n"
    findings = project(
        {
            "notes/empty": "---\ntitle: '  '\ntags: []\n---\n# Empty\n",
            "notes/full": "---\ntitle: Full\nowner: me\ntags: [a]\n---\n",
            "notes/null": "---\ntitle: T\nowner: me\ntags:\n  -\n---\n",
        },
        types,
    )
    message = "The document has no {} in the front matter. It is required for Note."
    assert findings == [
        ("E-METADATA-MISSING", "notes/empty.md", 1, message.format("title")),
        ("E-METADATA-MISSING", "notes/empty.md", 1, message.format("owner")),
        ("E-METADATA-MISSING", "notes/empty.md", 1, message.format("tags")),
        ("E-METADATA-MISSING", "notes/null.md", 1, message.format("tags")),
        ("E-TAG-FORMAT", "notes/null.md", 4, "An entry under tags has no value."),
    ]


@pytest.mark.parametrize(
    "settings",
    [
        "id_required: true",
        "required_metadata: [id]",
        "id_required: true, required_metadata: [id, id]",
    ],
)
def test_missing_id_gives_one_finding_e_id_missing(project, settings):
    types = "  log: {label: Log, path: logs, " + settings + "}\n"
    findings = project({"logs/l": "# L\n", "logs/m": "---\nid: M\n---\n"}, types)
    assert places(findings) == [("E-ID-MISSING", "logs/l.md", 1)]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("[title, name]", "required_metadata names 'name'. Allowed are: id, title, owner, tags."),
        ("title", "expected a list of text values."),
    ],
)
def test_required_metadata_with_wrong_value_stops_loading(tmp_path, run, value, message):
    config = HEAD + "document_types:\n  note: {label: Note, path: notes, required_metadata: "
    (tmp_path / "understander.yml").write_text(config + value + "}\n", encoding="utf-8")
    result = run(tmp_path, "read")
    assert result.code == 2
    assert message in result.err


@pytest.mark.parametrize("prefix", ["'../x'", "A/B", "'FR:'", "-FR", "FR-", "F--R", "1FR", "F R"])
def test_prefix_in_wrong_form_stops_loading(tmp_path, run, prefix):
    config = HEAD + "document_types:\n  note: {label: Note, path: notes, prefix: " + prefix + "}\n"
    (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
    result = run(tmp_path, "read")
    assert result.code == 2
    assert (
        "must start with a letter and contain only letters and digits, with a hyphen" in result.err
    )


@pytest.mark.parametrize("prefix", ["FR", "nt", "Ä1", "BR-2-x"])
def test_prefix_of_letters_digits_and_inner_hyphens_loads(tmp_path, run, prefix):
    config = HEAD + "document_types:\n  note: {label: Note, path: notes, prefix: " + prefix + "}\n"
    (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
    assert run(tmp_path, "read").code == 0


# E-ID-PREFIX


PREFIX = "The id {} does not start with 'NT-' after the last /. NT is the prefix of Note."


def test_id_without_prefix_of_its_type_gives_finding_at_line_of_id(project):
    findings = project(
        {
            "notes/a": "---\nid: TEAM/NT-1\n---\n",
            "notes/b": "---\ntitle: B\nid: TEAM/nt-2\n---\n",
            "notes/c": "---\nid: NT-TEAM/3\n---\n",
            "notes/d": "---\nid: NT3\n---\n",
            "notes/e": "# Without id\n",
            "logs/f": "---\nid: TEAM/X-1\n---\n",
        }
    )
    assert findings == [
        (
            "E-ID-PREFIX",
            "notes/b.md",
            3,
            PREFIX.format("TEAM/nt-2"),
        ),
        (
            "E-ID-PREFIX",
            "notes/c.md",
            2,
            PREFIX.format("NT-TEAM/3"),
        ),
        (
            "E-ID-PREFIX",
            "notes/d.md",
            2,
            PREFIX.format("NT3"),
        ),
    ]


# E-TAG-FORMAT and E-TAG-DUPLICATE


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (None, "An entry under tags has no value."),
        (2024, "The entry 2024 under tags is not a text."),
        (["a"], "An entry under tags is a list."),
        (("a", ["b"]), "An entry under tags is a list."),
        ({"a"}, "An entry under tags is a list."),
        ({"a": ["b"]}, "An entry under tags is a mapping of keys to values."),
        ("", "An entry under tags is empty."),
        ("#", "An entry under tags is empty."),
        ("a b", "The tag 'a b' contains whitespace."),
        (NO_BREAK, f"The tag '{NO_BREAK}' contains whitespace."),
        (
            "2024",
            "The tag '2024' consists only of digits. A tag needs at least one other character.",
        ),
        ("#12", "The tag '12' consists only of digits. A tag needs at least one other character."),
        (
            "x.y",
            (
                "The tag 'x.y' contains '.'. Of the ASCII characters, a tag contains only letters, "
                "digits, _, - and /."
            ),
        ),
        (
            "a#b",
            (
                "The tag 'a#b' contains '#'. Of the ASCII characters, a tag contains only letters, "
                "digits, _, - and /."
            ),
        ),
    ],
)
def test_entry_against_rules_of_obsidian_names_first_broken_rule(entry, message):
    assert tag_problem(entry) == message


@pytest.mark.parametrize(
    "tag", ["release-1", "#release-1", "y2024", "a/b", "_x", "Ärger", "🎉", "日本"]
)
def test_valid_tag_has_no_problem(tag):
    assert tag_problem(tag) is None


def test_tag_rules_report_each_entry_at_line_of_tags(project):
    findings = project(
        {
            "notes/a": "---\nid: NT-1\ntags: [Release-1, ok, '#release-1', 'a b', ok]\n---\n",
            "notes/b": "---\r\nid: NT-2\r\ntitle: B\r\ntags: x.y\r\n---\r\n",
            "notes/c": "---\nid: NT-3\ntags:\n---\n",
            "notes/d": "---\nid: NT-4\ntags: ''\n---\n",
            "notes/e": "---\nid: NT-5\ntags: [2024, a, a, 'b c']\n---\n",
        }
    )
    assert findings == [
        (
            "E-TAG-DUPLICATE",
            "notes/a.md",
            3,
            (
                "The tag 'release-1' is the same tag as 'Release-1'. Obsidian does not distinguish "
                "upper and lower case in tags."
            ),
        ),
        (
            "E-TAG-DUPLICATE",
            "notes/a.md",
            3,
            "The tag 'ok' stands twice in the document.",
        ),
        ("E-TAG-FORMAT", "notes/a.md", 3, "The tag 'a b' contains whitespace."),
        (
            "E-TAG-FORMAT",
            "notes/b.md",
            4,
            (
                "The tag 'x.y' contains '.'. Of the ASCII characters, a tag contains only letters, "
                "digits, _, - and /."
            ),
        ),
        ("E-TAG-DUPLICATE", "notes/e.md", 3, "The tag 'a' stands twice in the document."),
        ("E-TAG-FORMAT", "notes/e.md", 3, "The entry 2024 under tags is not a text."),
        ("E-TAG-FORMAT", "notes/e.md", 3, "The tag 'b c' contains whitespace."),
    ]


@pytest.mark.parametrize("key", ["id", "type", "title", "owner"])
@pytest.mark.parametrize(
    "value_and_message",
    [
        ("[Anna, Ben]", "The value of {key} is a list. understander reads {key} as text."),
        (
            "{name: Anna}",
            "The value of {key} is a mapping of keys to values. understander reads {key} as text.",
        ),
    ],
    ids=["list", "mapping"],
)
def test_text_metadata_with_list_or_mapping_gives_e_front_matter_and_no_document(
    project, run, tmp_path, key, value_and_message
):
    # The finding names line 1, and the file is not read
    value, message = value_and_message
    findings = project({"notes/a": f"---\n{key}: {value}\n---\n# A\n"})
    assert findings == [("E-FRONT-MATTER", "notes/a.md", 1, message.format(key=key))]
    assert json.loads(run(tmp_path, "tags", "--json").out) == {"tags": [], "untagged": 0}


def test_aliases_that_repeat_lists_give_findings_without_their_content(project, run, tmp_path):
    findings = project(
        {
            "notes/a": f"---\n{ALIASES}title: *a8\n---\n",
            "notes/b": f"---\n{ALIASES}id: NT-2\ntags: [ok, *a8, {{k: *a8}}]\nextra: *a8\n---\n",
            "notes/c": f"---\n{ALIASES}? *a8\n: x\n---\n",
        }
    )
    title = "The value of title is a list. understander reads title as text."
    # PyYAML names the line of the anchor &a8 for the alias *a8 as key
    unhashable = "The front matter is not valid YAML in line 10: found unhashable key."
    assert findings == [
        ("E-FRONT-MATTER", "notes/a.md", 1, title),
        ("E-TAG-FORMAT", "notes/b.md", 12, "An entry under tags is a list."),
        ("E-TAG-FORMAT", "notes/b.md", 12, "An entry under tags is a mapping of keys to values."),
        ("E-FRONT-MATTER", "notes/c.md", 1, unhashable),
    ]
    # The lists under tags are no tags, the key of the team stays as it is
    assert json.loads(run(tmp_path, "tags", "--json").out) == {
        "tags": [{"tag": "ok", "documents": 1}],
        "untagged": 0,
    }


def test_empty_tags_value_gives_no_tag(project, run, tmp_path):
    project({"notes/d": "---\nid: NT-4\ntags: ''\n---\n"})
    assert json.loads(run(tmp_path, "tags", "--json").out) == {"tags": [], "untagged": 1}


# required: true in a combination


REQUIRED = "      - {from: [log], from_block: step, to: [note], required: true}\n"
OPTIONAL = "      - {from: [note], to: [note]}\n"
RELATIONS = "  derives-from:\n    field: needs\n    allowed:\n" + REQUIRED + OPTIONAL


# The order of the combinations does not matter. A block that only mentions the note does not
# fulfil the combination.
@pytest.mark.parametrize(
    "relations", [RELATIONS, RELATIONS.replace(REQUIRED + OPTIONAL, OPTIONAL + REQUIRED)]
)
def test_document_without_relationship_of_required_combination_gives_finding(project, relations):
    findings = project(
        {
            "notes/n": "---\nid: NT-1\n---\n",
            "notes/m": "---\nid: NT-2\nneeds: '[[notes/n]]'\n---\n",
            "logs/fulfilled": "# F\n\n- Step (needs:: [[notes/n]]) ^stp-1\n",
            "logs/from-document": "---\nneeds: '[[notes/n]]'\n---\n",
            "logs/mention": "# M\n\n- Step [[notes/n]] ^stp-1\n",
            "logs/without": "# W\n",
        },
        relations=relations,
    )
    message = (
        "doc/logs/{} has no relationship 'needs' for references from Step in Log to Note. "
        "It is required for Log."
    )
    assert [f for f in findings if f[0] == "E-REL-REQUIRED"] == [
        ("E-REL-REQUIRED", "logs/from-document.md", 1, message.format("from-document")),
        ("E-REL-REQUIRED", "logs/mention.md", 1, message.format("mention")),
        ("E-REL-REQUIRED", "logs/without.md", 1, message.format("without")),
    ]


# E-REL-REQUIRED is left out when each link under the field name has no target

TYPO = "logs/typo"
DOCUMENTS = {
    "notes/n": "---\nid: NT-1\n---\n",
    # A typo in the front matter and in a block
    TYPO: "---\nneeds: '[[notes/nn]]'\n---\n# T\n\n- Step (needs:: [[notes/x]]) ^stp-1\n",
    # An ambiguous link has no target either
    "logs/ambiguous": "# A\n\n- Step (needs:: [[dup]]) ^stp-1\n",
    "notes/a/dup": "# D\n",
    "notes/b/dup": "# D\n",
    # One link has a target that does not fulfil the combination, the other none
    "logs/mixed": "---\nneeds: '[[notes/n]]'\n---\n# M\n\n- Step (needs:: [[notes/x]]) ^stp-1\n",
    # A mention without a field name is no link of the relation
    "logs/mention": "# M\n\n- Step [[notes/x]] ^stp-1\n",
}


@pytest.mark.parametrize(
    ("relations", "required"),
    [
        ("  derives-from:\n    field: needs\n    required: [log]\n", ["logs/mention.md"]),
        (RELATIONS, ["logs/mention.md", "logs/mixed.md"]),
    ],
    ids=["relation", "combination"],
)
def test_required_relationship_whose_links_have_no_target_gives_only_link_target(
    project, relations, required
):
    findings = project(DOCUMENTS, relations=relations)
    assert sorted(f[1] for f in findings if f[0] == "E-REL-REQUIRED") == required
    assert [f[1:3] for f in findings if f[0] == "E-LINK-TARGET"] == [
        ("logs/ambiguous.md", 3),
        ("logs/mixed.md", 6),
        ("logs/typo.md", 2),
        ("logs/typo.md", 6),
    ]


def test_required_combination_without_from_stops_loading(tmp_path, run):
    config = HEAD + "document_types:\n" + TYPES + "relations:\n  derives-from:\n    field: needs\n"
    config += "    allowed: [{to: [note], required: true}]\n"
    (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
    result = run(tmp_path, "read")
    assert result.code == 2
    assert (
        "Relation 'derives-from': a combination with required: true needs from. It names the "
        "types whose documents need the relationship."
    ) in result.err


# same_type


SAME_TYPE = """\
  refers-to:
    field: refers to
    meaning: Mentions it.
    same_type: true
    allowed: [{from: [note, log], to: [note]}]
"""


def step(target: str) -> str:
    """A block with a relationship refers to the target."""
    return f"- Step (refers to:: [[{target}]]) ^stp-1\n"


def test_relationship_between_types_gives_e_rel_type_at_each_place(project):
    findings = project(
        {
            "notes/n": "---\nrefers to: '[[notes/m]]'\n---\n\n" + step("notes/n"),
            "notes/m": "---\nid: NT-2\n---\n# M\n\n" + step("logs/l"),
            "logs/l": "---\nrefers to: '[[notes/n]]'\n---\n\n" + step("notes/n"),
        },
        relations=SAME_TYPE,
    )
    assert places(findings) == [
        ("E-REL-TYPE", "logs/l.md", 2),
        ("E-REL-TYPE", "logs/l.md", 5),
        ("E-REL-TYPE", "notes/m.md", 6),
        ("E-REL-TYPE", "notes/m.md", 6),
    ]
    messages = [m for _, file, _, m in findings if file == "notes/m.md"]
    assert messages == [
        (
            "'refers to' from NT-2#stp-1 to doc/logs/l is not allowed. "
            "From Step in Note, 'refers to' may point to: Note."
        ),
        (
            "'refers to' from NT-2#stp-1 to doc/logs/l connects Note and Log. 'refers to' is "
            "allowed only between documents of the same type."
        ),
    ]
