"""understander explain."""

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from tests.conftest import DOCUMENTATION, TESTSUITE, household_with_shared_folder
from tests.test_help import help_text
from understander import i18n
from understander import rules as rule_texts
from understander.cli.commands.explain import SYNTAX_PARAGRAPH
from understander.config import (
    BLOCK_TYPE_EXPLANATION,
    RESERVED,
    RESERVED_BLOCK_TYPES,
    RESERVED_WORDING,
    WORDING_RULE,
)
from understander.core import SYNTAX
from understander.i18n import _

CONFIG = yaml.safe_load((DOCUMENTATION / "understander.yml").read_text(encoding="utf-8"))
BLOCKS = list(RESERVED_BLOCK_TYPES)
HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"
RELATIONS = list(RESERVED)


# The titles of the block Wording and block type in explain KEY
WORDING_TITLES = {
    "block": "Wording and block type",
    "fits": "Fits",
    "contradicts": "Contradicts",
    "wording": "Wording",
    "neighbours": "Neighbours",
    "examples": "Examples",
}


def code_wording(language: str) -> tuple[dict, dict[str, dict]]:
    """wording_rule and the wording of each reserved block type in the form of explain --json,
    from WORDING_RULE and RESERVED_WORDING in the language."""
    i18n.activate(language)
    rule = {
        "rule": _(WORDING_RULE.rule),
        "words": _(WORDING_RULE.words),
        "notes": [_(note) for note in WORDING_RULE.notes],
    }
    wordings = {
        key: {
            "fits": _(w.fits),
            "contradicts": _(w.contradicts),
            "text": _(w.text),
            "neighbors": [
                {"block_types": list(n.block_types), "text": _(n.text)} for n in w.neighbors
            ],
            "examples": [_(example) for example in w.examples],
        }
        for key, w in RESERVED_WORDING.items()
    }
    return rule, wordings


def wording_text(key: str, labels: dict[str, str], *, english: bool, terminal: bool = False) -> str:
    """The block Wording and block type of explain KEY, with the texts of the code and the labels
    of the neighbours: from its heading to the line after the last example."""
    rule, wordings = code_wording("en" if english else "de")
    titles = {name: _(title) for name, title in WORDING_TITLES.items()}
    wording = wordings[key]

    def heading(title: str, level: int) -> list[str]:
        return ["", title + ":" if terminal else "#" * level + " " + title, ""]

    def items(values: list[str]) -> list[str]:
        return [*(v if terminal else "- " + v for v in values), ""]

    lines = [
        *heading(titles["block"], 2),
        rule["rule"],
        "",
        rule["words"],
        "",
        *items(rule["notes"]),
    ]
    for name in ("fits", "contradicts"):
        lines += [f"{titles[name]}: {wording[name]}", ""]
    lines += [f"{titles['wording']}: {wording['text']}", ""]
    if wording["neighbors"]:
        neighbours = [
            ", ".join(labels[k] for k in n["block_types"]) + ": " + n["text"]
            for n in wording["neighbors"]
        ]
        lines += [*heading(titles["neighbours"], 3), *items(neighbours)]
    lines += [*heading(titles["examples"], 3), *items(wording["examples"])]
    # One empty line between two parts, as in the output
    kept = [line for i, line in enumerate(lines) if line or (i and lines[i - 1])]
    return "\n".join(kept)


def test_explain_has_all_keys_and_entries_of_demo_project(project, run):
    result = run(project, "explain", "--json")
    assert (result.code, result.err) == (0, "")
    data = json.loads(result.out)
    assert list(data) == [
        "iri",
        "language",
        "max_file_size_mib",
        "warnings",
        "read_paths",
        "document_types",
        "wording_rule",
        "block_types",
        "unused_reserved_block_types",
        "relations",
        "unused_reserved_relations",
        "owners",
        "namespaces",
        "tags",
        "commands",
        "syntax",
    ]
    assert data["iri"] == CONFIG["iri"]
    assert data["language"] == "en"
    assert data["max_file_size_mib"] == 1
    assert list(data["document_types"]) == list(CONFIG["document_types"])
    assert list(data["block_types"]) == list(CONFIG["block_types"])
    assert list(data["relations"]) == list(CONFIG["relations"])
    for section in ("owners", "namespaces", "tags"):
        assert list(data[section]) == list(CONFIG[section])
    commands = sorted(p.stem for p in (project / ".understander/commands").glob("*.rq"))
    assert sorted(data["commands"]) == commands


def test_explain_entries_have_all_keys(project, run):
    data = json.loads(run(project, "explain", "--json").out)
    assert data["document_types"]["concept"] == {
        "prefix": None,
        "label": "Concept",
        "path": "wiki/concepts/raw",
        "description": None,
        "color": "#f5f5f5",
        "id_required": False,
        "required_metadata": [],
    }
    assert data["block_types"]["acceptance-criterion"] == {
        "abbreviation": "ac",
        "label": "Acceptance criterion",
        "description": "Condition against which it is checked whether a requirement is met.",
        "reserved": False,
        "wording": None,
    }
    assert data["commands"]["in-conflict"] == {
        "description": (
            "Unresolved conflicts of a document, no matter in which of the two documents they "
            "are noted"
        ),
        "params": [
            {
                "name": "id",
                "kind": "document",
                "description": "ID of a document, for example A11Y/NFR-01",
            }
        ],
    }
    derives = data["relations"]["derives-from"]
    assert list(derives) == [
        "field",
        "meaning",
        "reserved",
        "why",
        "what_if",
        "level",
        "color",
        "both_directions",
        "write_once",
        "acyclic",
        "max_incoming",
        "max_outgoing",
        "allowed",
        "required",
        "incompatible",
        "same_type",
    ]
    assert derives["allowed"][0] == {
        "from": ["stakeholder-requirement"],
        "to": ["business-requirement"],
        "from_block": None,
        "to_block": None,
        "max_outgoing": None,
        "max_incoming": None,
        "required": False,
    }
    assert data["namespaces"]["A11Y"] == {
        "label": "Accessibility",
        "description": "Access for people with disabilities.",
        "owner": "business",
    }
    assert data["tags"]["release-1"] == {
        "label": None,
        "description": "Scope of the first release.",
    }
    fulfills = data["relations"]["fulfills"]["allowed"][0]
    assert fulfills["to_block"] == "acceptance-criterion"
    assert data["commands"]["in-conflict"]["params"][0]["kind"] == "document"
    assert data["commands"]["release-gaps"]["params"][0]["kind"] == "text"


def test_explain_json_names_level_of_reserved_relations_and_null_for_own_ones(project, run):
    relations = json.loads(run(project, "explain", "--json").out)["relations"]
    levels = {key: relations[key]["level"] for key in ("derives-from", "supersedes", "fulfills")}
    assert levels == {
        "derives-from": "documents_and_parts",
        "supersedes": "target_document",
        "fulfills": None,
    }
    supports = json.loads(run(project, "explain", "supports", "--json").out)
    assert supports[0]["level"] == "parts"


def test_read_paths_are_sorted_paths_of_types(project, run):
    data = json.loads(run(project, "explain", "--json").out)
    paths = sorted({t["path"] for t in CONFIG["document_types"].values()})
    assert data["read_paths"] == paths


def test_explain_needs_no_read_and_reads_current_configuration(project, run):
    run(project, "read")
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("field: exists because of\n", "field: folgt aus\n"), "utf-8")
    data = json.loads(run(project, "explain", "--json").out)
    assert data["relations"]["derives-from"]["field"] == "folgt aus"


def test_explain_with_invalid_configuration_ends_with_2(tmp_path, run):
    (tmp_path / "understander.yml").write_text("language: xx\n", encoding="utf-8")
    result = run(tmp_path, "explain", "--json")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith("understander.yml is invalid:")


def test_explain_without_value_sections_gives_null(project, run):
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text[: text.index("\nowners:")] + "\n", encoding="utf-8")
    data = json.loads(run(project, "explain", "--json").out)
    assert (data["owners"], data["namespaces"], data["tags"]) == (None, None, None)


def test_explain_reserved_relation_has_meaning_of_understander_in_language_of_project(
    german_project, run
):
    # The meaning of a reserved relation comes from understander, in German here
    relations = json.loads(run(german_project, "explain", "--json").out)["relations"]
    derives, fulfills = relations["derives-from"], relations["fulfills"]
    assert (derives["reserved"], derives["meaning"]) == (
        True,
        "Die Quelle existiert, weil das Ziel existiert.",
    )
    assert (fulfills["reserved"], fulfills["meaning"]) == (
        False,
        "The requirement implements the acceptance criterion in the target.",
    )


def test_explain_reserved_block_type_has_meaning_of_understander_in_language_of_project(
    german_project, run
):
    # The meaning of a reserved block type comes from understander, in German here
    block_types = json.loads(run(german_project, "explain", "--json").out)["block_types"]
    assert block_types["question"].pop("wording") == code_wording("de")[1]["question"]
    assert block_types["question"] == {
        "abbreviation": "oq",
        "label": "Question",
        "description": "Frage, die der Text stellt, offen oder beantwortet.",
        "reserved": True,
    }


# Text output and filters

IRI = "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
UNUSED_BLOCK_TYPES = "## Reserved block types that the project does not use"
UNUSED_RELATIONS = "## Reserved relations that the project does not use"


def configure(folder, text: str):
    (folder / "understander.yml").write_text(IRI + text, encoding="utf-8")
    return folder


def rules_section(out: str) -> str:
    """The relations under Rules in the output of explain, without heading and paragraph."""
    rules = out.split("## Rules\n\n", 1)[1].split("\n\n## ", 1)[0]
    paragraph, _, relations = rules.partition("\n\n")
    assert paragraph == rule_texts.rules_paragraph()
    return relations


def test_explain_without_json_prints_a_table_for_each_section(project, run):
    result = run(project, "explain")
    assert (result.code, result.err) == (0, "")
    headings = [line for line in result.out.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Document types",
        "## Block types",
        UNUSED_BLOCK_TYPES,
        "## Relations",
        "## Rules",
        "## Owners",
        "## Namespaces",
        "## Tags",
        "## Commands of the team",
        "## Syntax",
    ]
    lines = result.out.splitlines()
    assert "| key | label | prefix | required | path | description |" in lines
    assert "| key | field | reserved | why | what-if | meaning |" in lines
    assert "| key | label | description | owner |" in lines
    assert "| name | parameters | description |" in lines
    assert any(line.startswith("| release-gaps | tag (text) | ") for line in lines)


def test_explain_relation_row_says_whether_why_and_what_if_follow_and_rules_follow_table(
    tmp_path, run
):
    configure(
        tmp_path,
        "document_types: {note: {label: Note, path: notes}}\n"
        "relations:\n"
        "  derives-from: {field: needs, acyclic: true, required: [note], max_incoming: 2}\n"
        "  informed-by: {field: knows}\n"
        "  refers-to: {field: refers to, meaning: Mentions it.}\n",
    )
    out = run(tmp_path, "explain", "--relations").out
    lines = out.splitlines()
    assert lines[:2] == ["## Relations", ""]
    assert (
        "| derives-from | needs | yes | yes | yes | The source exists because the target exists. |"
    ) in lines
    assert "| informed-by | knows | yes | no | yes | " in out
    assert "| refers-to | refers to | no | no | no | Mentions it. |" in lines
    # Only needs has rules, and without allowed it has no table
    assert (
        f"## Rules\n\n{rule_texts.rules_paragraph()}\n\n### needs\n\n"
        "- Each document of the type Note needs at least one relationship 'needs'. It can stand "
        "in the front matter or in one of its blocks.\n"
        "- Chains of 'needs' do not lead back to their start. A chain continues only at the "
        "document or block that the previous reference points to.\n"
        "- At most 2 relationships 'needs' point to the same target.\n\n"
        f"{UNUSED_RELATIONS}\n\n"
    ) in out


def test_explain_names_required_metadata_same_type_and_required_combination(tmp_path, run):
    configure(
        tmp_path,
        "document_types:\n"
        "  note: {label: Note, path: notes, id_required: true, required_metadata: [tags, title]}\n"
        "  log: {label: Log, path: logs, required_metadata: [owner, owner]}\n"
        "relations:\n"
        "  refers-to:\n"
        "    field: refers to\n"
        "    meaning: Mentions it.\n"
        "    same_type: true\n"
        "    allowed: [{from: [note], to: [note], required: true}]\n",
    )
    out = run(tmp_path, "explain", "--types", "--relations").out
    lines = out.splitlines()
    assert "| note | Note |  | id, title, tags | notes |  |" in lines
    assert "| log | Log |  | owner | logs |  |" in lines
    assert "| refers-to | refers to | no | no | no | Mentions it. |" in lines
    assert rules_section(out) == (
        "### refers to\n\n"
        "Allowed references: the source may refer to the target with 'refers to'.\n\n"
        "| source | target |\n|---|---|\n| Note | Note |\n\n"
        "- Each document of the type Note needs at least one relationship 'refers to' for "
        "references from Note to Note. It can stand in the front matter or in one of its blocks.\n"
        "- 'refers to' is allowed only between documents of the same type."
    )
    data = json.loads(run(tmp_path, "explain", "--json").out)
    assert data["document_types"]["note"]["required_metadata"] == ["tags", "title"]
    relation = data["relations"]["refers-to"]
    assert (relation["same_type"], relation["allowed"][0]["required"]) == (True, True)


def test_explain_rules_have_a_sentence_for_each_rule_in_order_of_rule_types(tmp_path, run):
    configure(
        tmp_path,
        "document_types:\n"
        "  note: {label: Note, path: notes}\n"
        "  log: {label: Log, path: logs}\n"
        "block_types: {step: {abbreviation: st, label: Step}}\n"
        "relations:\n"
        "  refers-to:\n"
        "    field: refers to\n"
        "    meaning: Mentions it.\n"
        "    required: [note, log]\n"
        "    acyclic: true\n"
        "    max_incoming: 1\n"
        "    max_outgoing: 3\n"
        "    incompatible: [relates-to]\n"
        "    same_type: true\n"
        "    allowed:\n"
        "      - {from: [note], to: [note, log], to_block: step, max_incoming: 2, required: true}\n"
        "      - {to: [log], max_outgoing: 1}\n"
        "  relates-to: {field: relates to, meaning: Both belong together., both_directions: true}\n"
        "  plain: {field: plain, meaning: Has no rule.}\n",
    )
    # A row for each pair, any document last; plain has no rules and no heading
    assert rules_section(run(tmp_path, "explain", "--relations").out) == (
        "### refers to\n\n"
        "Allowed references: the source may refer to the target with 'refers to'.\n\n"
        "| source | target |\n|---|---|\n"
        "| Note | Step in Log |\n| Note | Step in Note |\n| any document | Log |\n\n"
        "- Each document of these types needs at least one relationship 'refers to': Log, Note. "
        "It can stand in the front matter or in one of its blocks.\n"
        "- Each document of the type Note needs at least one relationship 'refers to' for "
        "references from Note to Step in Log or Note. It can stand in the front matter or in one "
        "of its blocks.\n"
        "- Chains of 'refers to' do not lead back to their start. A chain continues only at the "
        "document or block that the previous reference points to.\n"
        "- At most 1 relationship 'refers to' points to the same target.\n"
        "- At most 2 relationships 'refers to' point to the same target for references from Note "
        "to Step in Log or Note.\n"
        "- At most 3 relationships 'refers to' start at the same source.\n"
        "- At most 1 relationship 'refers to' starts at the same source for references from any "
        "document to Log.\n"
        "- 'refers to' and 'relates to' must not both connect the same source and target.\n"
        "- 'refers to' is allowed only between documents of the same type.\n\n"
        "### relates to\n\n"
        "- 'relates to' applies in both directions."
    )


def test_explain_rules_with_singular_and_plural_of_combination_and_several_types(tmp_path, run):
    configure(
        tmp_path,
        "document_types:\n"
        "  note: {label: Note, path: notes}\n"
        "  log: {label: Log, path: logs}\n"
        "relations:\n"
        "  refers-to:\n"
        "    field: refers to\n"
        "    meaning: Mentions it.\n"
        "    allowed:\n"
        "      - {from: [note, log], to: [log], max_incoming: 1, max_outgoing: 2,\n"
        "         required: true}\n",
    )
    table, sentences = rules_section(run(tmp_path, "explain", "--relations").out).split("\n\n")[2:]
    # The rows by label of the source, the types of a combination joined in the same order
    assert table == "| source | target |\n|---|---|\n| Log | Log |\n| Note | Log |"
    assert sentences.splitlines() == [
        (
            "- Each document of these types needs at least one relationship 'refers to' for "
            "references from Log or Note to Log: Log, Note. It can stand in the front matter or in "
            "one of its blocks."
        ),
        (
            "- At most 1 relationship 'refers to' points to the same target for references from "
            "Log or Note to Log."
        ),
        (
            "- At most 2 relationships 'refers to' start at the same source for references from "
            "Log or Note to Log."
        ),
    ]


@pytest.mark.parametrize(
    ("key", "sentence"),
    [
        ("supersedes", "The target of 'f' is a whole document, linked without #."),
        (
            "supports",
            (
                "'f' connects parts: write it as an inline field in a block with a block ID. Its "
                "target is a part, linked with #^ and a block ID or with # and a heading."
            ),
        ),
        (
            "opposes",
            (
                "'f' connects parts: write it as an inline field in a block with a block ID. Its "
                "target is a part, linked with #^ and a block ID or with # and a heading."
            ),
        ),
    ],
)
def test_explain_rules_name_restricted_level_of_reserved_relation(tmp_path, run, key, sentence):
    configure(tmp_path, f"relations: {{{key}: {{field: f}}}}\n")
    assert rules_section(run(tmp_path, "explain", "--relations").out) == f"### f\n\n- {sentence}"
    rules = run(tmp_path, "explain", key).out.split("## Rules\n\n")[1].splitlines()
    assert rules[:3] == [rule_texts.rows_paragraph(), "", "- " + sentence]


def test_explain_rules_have_no_level_line_for_reserved_relation_between_any_nodes(tmp_path, run):
    configure(tmp_path, "relations: {derives-from: {field: f}}\n")
    out = run(tmp_path, "explain", "--relations").out
    # The heading Rules and its paragraph stand there as soon as the project lists a relation
    assert f"## Rules\n\n{rule_texts.rules_paragraph()}\n\n{UNUSED_RELATIONS}\n" in out


def test_explain_text_has_a_cell_for_each_column_and_empty_cells_for_missing_values(tmp_path, run):
    configure(
        tmp_path,
        "document_types:\n"
        "  all: {label: All, path: '.'}\n"
        "block_types:\n"
        "  step: {abbreviation: st, label: Step, description: One thing to do.}\n"
        "  hint: {abbreviation: hi, label: Hint}\n"
        "  claim: {abbreviation: cl, label: Claim}\n"
        "relations:\n"
        "  relates-to:\n"
        "    field: relates to\n"
        "    meaning: Both belong together.\n"
        "    both_directions: true\n"
        "    max_outgoing: 1\n"
        "    incompatible: [refers-to]\n"
        "    write_once: true\n"
        "  refers-to: {field: refers to, meaning: Mentions it.}\n"
        "owners: {ann: {label: Ann, description: Writes the notes.}, bob: {}}\n"
        "namespaces: {N: {label: Notes, description: All notes., owner: ann}, M: {}}\n"
        "tags: {t1: {label: T1, description: First.}, t2: {}}\n",
    )
    (tmp_path / ".understander" / "commands").mkdir(parents=True)
    (tmp_path / ".understander" / "commands" / "pick.rq").write_text(
        "# description: Documents of a tag\n# param: id A document\n# param: tag (text) A tag\n"
        "SELECT ?id ?tag WHERE { ?id ?p ?tag }\n",
        encoding="utf-8",
    )
    result = run(tmp_path, "explain")
    assert (result.code, result.err) == (0, "")
    out, syntax = result.out.split("\n## Syntax\n\n")
    # The examples take the relation and the block type of the examples above
    assert '`refers to: "[[target]]"`' in syntax
    assert "`^cl-1` at the end" in syntax
    assert out == (
        "## Document types\n\n"
        "A document type groups documents of the same kind, such as logs, instructions or "
        "requirements. The same required metadata and rules apply to them. understander reads "
        "only the files in the folders under path and their subfolders. It recognizes the "
        "type by the folder or by type: in the front matter, which names the key of the type "
        "and takes precedence over the folder. If the type has a prefix, the id begins with "
        "this prefix and a hyphen, for an id with / the part after the last /.\n\n"
        "| key | label | prefix | required | path | description |\n"
        "|---|---|---|---|---|---|\n"
        "| all | All |  |  |  |  |\n\n"
        "## Block types\n\n"
        "A block type states how the writer means a block. A block is, for example, a "
        'paragraph, a list item or a table. The sentence "The meeting takes place on '
        'Mondays." can be a decision that has been made, a proposal that has not been decided '
        "yet, or an assumption that is taken as valid without evidence. The wording does not "
        "show which of these is meant, so the writer puts a block ID at the end of the block, "
        "for a table on a line of its own after it. It begins with the abbreviation of the "
        "block type and a hyphen, such as `^cl-1`. Rules and commands of the team can refer to "
        "a block type. For a reserved block type, understander sets the key and the meaning, "
        "the same in every project, so that agents and queries find it under the same key in "
        "every project. The column description then shows the meaning from understander. The "
        "project chooses the abbreviation and can change the label from understander; "
        "otherwise understander handles it like any other block type.\n\n"
        "| key | abbreviation | label | reserved | description |\n"
        "|---|---|---|---|---|\n"
        "| claim | cl | Claim | yes | A statement that needs evidence. |\n"
        "| hint | hi | Hint | no |  |\n"
        "| step | st | Step | no | One thing to do. |\n\n"
        "## Reserved block types that the project does not use\n\n"
        "To use one, add its key under block_types, with abbreviation. label changes the "
        "label from understander.\n\n"
        "| key | label | meaning |\n"
        "|---|---|---|\n"
        "| assumption | Assumption | A statement that is taken as valid without evidence. |\n"
        "| decision | Decision | A decision that has been made. |\n"
        "| definition | Definition | Sets what a term means in the project. |\n"
        "| out-of-scope | Out of scope | A matter that explicitly does not belong to a named "
        "subject. The subject can be a document, a process, a project or a service. |\n"
        "| proposal | Proposal | A decision that someone recommends and that has not been "
        "made yet. |\n"
        "| question | Question | A question that the text asks, open or answered. |\n"
        "| quote | Quote | A passage taken word for word from a source. |\n"
        "| rationale | Rationale | A reason for or against a statement. This includes the "
        "reason for a decision, a proposal or a claim, a purpose and an objection. |\n"
        "| statement | Statement | A statement that another text can rely on. |\n\n"
        "## Relations\n\n"
        "A relation is a kind of relationship. A document states it with the field name: in "
        'the front matter for the whole document, such as `refers to: "[[target]]"`, or as an '
        "inline field in a block with an ID, such as `(refers to:: [[target]])`. The source of "
        "the relationship is the document or the smallest block with an ID in which the field "
        "stands. The target is what the link points to: a document, a section or a block. For "
        "a reserved relation, understander sets the key and the meaning, the same in every "
        "project, and for some also a rule. The project chooses the field name, the colour in "
        "`visualize` and all other rules.\n\n"
        "`why` shows what a document, section or block goes back to. For this it follows each "
        "relation of the project with yes in the column why, from the source to the target. "
        "`what-if` shows what is affected when a document, section or block changes. For this "
        "it follows each relation of the project with yes in the column what-if, from the "
        "target to the source. When `why` or `what-if` follows a relation that applies in "
        "both directions, the command follows it in both directions. Only reserved relations "
        "have yes, because understander evaluates the meaning of these alone. The meaning of "
        "a relation that is not reserved is a text for the reader. `status` evaluates "
        "conflicts-with, resolves and supersedes for conflicts and replaced documents, and "
        "derives-from for cycles. `about` shows the relationships of every relation.\n\n"
        "| key | field | reserved | why | what-if | meaning |\n"
        "|---|---|---|---|---|---|\n"
        "| refers-to | refers to | no | no | no | Mentions it. |\n"
        "| relates-to | relates to | no | no | no | Both belong together. |\n\n"
        "## Rules\n\n"
        "If the source or the target names only a document type or any document, the row "
        "applies to the document and to every section and block with an ID in it. If the "
        "source or the target names a block type, the row applies only to blocks of this "
        "type. The sentences below a table can restrict its rows. For a relation without a "
        "table, any source may point to any target unless its sentences say otherwise. For a "
        "reserved relation, understander sets whether it applies in both directions and "
        "whether it connects only parts or only a document as target. All other rules are in "
        "understander.yml. A relation that is not listed here has no rules.\n\n"
        "### relates to\n\n"
        "- At most 1 relationship 'relates to' starts at the same source.\n"
        "- 'relates to' and 'refers to' must not both connect the same source and target.\n"
        "- 'relates to' applies in both directions and is written in only one of the two "
        "documents.\n\n"
        "## Reserved relations that the project does not use\n\n"
        "To use one, add its key under relations, with field and the rules that the project "
        "needs. The column level names what the relation may connect: documents and parts, "
        "only parts, or only a document as target. Parts are the sections and the blocks with "
        "an ID of a document.\n\n"
        "| key | meaning | why | what-if | level |\n"
        "|---|---|---|---|---|\n"
        "| conflicts-with | The source and the target contradict each other, and the "
        "contradiction is not resolved. The relationship applies in both directions. | no | "
        "yes | documents and parts |\n"
        "| constrained-by | The target sets binding limits that the source must keep to. | no "
        "| yes | documents and parts |\n"
        "| derives-from | The source exists because the target exists. | yes | yes | "
        "documents and parts |\n"
        "| informed-by | The source received hints or context from the target without "
        "depending on it. | no | yes | documents and parts |\n"
        "| opposes | The source is an argument against the statement in the target. Both can "
        "hold at the same time. | no | yes | only parts |\n"
        "| quotes | The source reproduces a passage from the target word for word. | yes | "
        "yes | documents and parts |\n"
        "| resolves | The source describes the solution to a problem or the answer to a "
        "question stated in the target. | yes | yes | documents and parts |\n"
        "| supersedes | The source takes the place of the target. The target is replaced from "
        "then on. | no | no | only a document as target |\n"
        "| supports | The source is an argument for the statement in the target. | no | yes | "
        "only parts |\n\n"
        "## Owners\n\n"
        "Values that owner may have in the front matter.\n\n"
        "| key | label | description |\n"
        "|---|---|---|\n"
        "| ann | Ann | Writes the notes. |\n"
        "| bob |  |  |\n\n"
        "## Namespaces\n\n"
        "Values that the part of an id before the last / may have. The column owner names the "
        "owner from owners that is responsible for the namespace. For the owner of a "
        "document, `check` only tests whether it is listed under owners.\n\n"
        "| key | label | description | owner |\n"
        "|---|---|---|---|\n"
        "| M |  |  |  |\n"
        "| N | Notes | All notes. | ann |\n\n"
        "## Tags\n\n"
        "Values that tags may have in the front matter.\n\n"
        "| key | label | description |\n"
        "|---|---|---|\n"
        "| t1 | T1 | First. |\n"
        "| t2 |  |  |\n\n"
        "## Commands of the team\n\n"
        "SPARQL queries under .understander/commands/ that understander offers as commands.\n\n"
        "| name | parameters | description |\n"
        "|---|---|---|\n"
        "| pick | id, tag (text) | Documents of a tag |\n"
    )


def test_explain_without_registry_sections_says_they_are_not_checked(tmp_path, run):
    configure(tmp_path, "tags: {}\n")
    result = run(tmp_path, "explain", "--registry")
    not_set = "Not set, so understander does not check these values."
    assert result.out == (
        f"## Owners\n\nValues that owner may have in the front matter.\n\n{not_set}\n\n"
        "## Namespaces\n\nValues that the part of an id before the last / may have. The column "
        "owner names the owner from owners that is responsible for the namespace. For the owner "
        f"of a document, `check` only tests whether it is listed under owners.\n\n{not_set}\n\n"
        f"## Tags\n\nValues that tags may have in the front matter.\n\n{not_set}\n"
    )


def test_explain_without_entries_says_none_and_lists_all_reserved_entries(tmp_path, run):
    out = run(configure(tmp_path, ""), "explain").out
    block_types = out.split("## Block types\n\n")[1].split("\n\n## ")[0]
    # Without a block type the paragraph has no example of a block ID
    assert block_types.startswith(
        BLOCK_TYPE_EXPLANATION + " It begins with the abbreviation of the block type and a "
        "hyphen. Rules and commands"
    )
    assert block_types.endswith("\n\nnone")
    relations = out.split("## Relations\n\n")[1].split("\n\n## ")[0]
    assert relations.startswith(
        "A relation is a kind of relationship. A document states it with the field name: in the "
        "front matter for the whole document, or as an inline field in a block with an ID. "
    )
    assert relations.endswith("\n\nnone")
    # Rules follows only when the project lists a relation
    assert "## Rules" not in out
    out, syntax = out.split("\n## Syntax\n\n")
    assert out.count("\n| ") == (1 + 10) + (1 + 9)
    assert out.endswith(
        "## Commands of the team\n\nSPARQL queries under .understander/commands/ that "
        "understander offers as commands.\n\nnone\n"
    )
    assert syntax.count("\n| ") == 1 + 17


def test_explain_with_all_reserved_entries_has_no_section_of_unused_ones(tmp_path, run):
    blocks = "".join(f"  {k}: {{abbreviation: {k.replace('-', '')}, label: L}}\n" for k in BLOCKS)
    relations = "".join(f"  {k}: {{field: {k}}}\n" for k in RELATIONS)
    configure(tmp_path, f"block_types:\n{blocks}relations:\n{relations}")
    out = run(tmp_path, "explain").out
    assert (UNUSED_BLOCK_TYPES not in out, UNUSED_RELATIONS not in out) == (True, True)
    data = json.loads(run(tmp_path, "explain", "--json").out)
    assert (data["unused_reserved_block_types"], data["unused_reserved_relations"]) == ({}, {})


def test_explain_in_terminal_prints_aligned_columns_and_rules_without_list_marks(
    project, run, monkeypatch
):
    monkeypatch.setattr("understander.cli.commands.explain.stdout_is_terminal", lambda: True)
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    lines = run(project, "explain", "--types").out.splitlines()
    assert lines[0] == "Document types"
    assert (lines[1], lines[3]) == ("", "")
    assert lines[2].startswith("A document type groups documents of the same kind")
    assert lines[4].startswith("key  ")
    assert set(lines[5]) == {"-", " "}
    out = run(project, "explain", "--relations").out
    rules = out.split("\nRules\n\n")[1].split("\n\n")
    # The field name as heading without #, the table with aligned columns, no list marks
    assert rules[:3] == [
        rule_texts.rules_paragraph(),
        "applies if",
        "Allowed references: the source may refer to the target with 'applies if'.",
    ]
    # A relation whose columns have different widths
    start = rules.index("describes solution for")
    assert rules[start + 1] == (
        "Allowed references: the source may refer to the target with 'describes solution for'."
    )
    table = rules[start + 2].splitlines()
    assert table[:2] == ["source         target", "-------------  --------------------------"]
    assert rules[start + 3].startswith(
        "Each document of the type Specification needs at least one "
    )


@pytest.mark.parametrize(
    ("options", "keys"),
    [
        (
            ["--types"],
            ["document_types", "wording_rule", "block_types", "unused_reserved_block_types"],
        ),
        (["--relations"], ["relations", "unused_reserved_relations"]),
        (["--registry"], ["owners", "namespaces", "tags"]),
        (["--syntax"], ["syntax"]),
        (["--relations", "--syntax"], ["relations", "unused_reserved_relations", "syntax"]),
        (
            ["--types", "--registry"],
            [
                "document_types",
                "wording_rule",
                "block_types",
                "unused_reserved_block_types",
                "owners",
                "namespaces",
                "tags",
            ],
        ),
    ],
)
def test_explain_json_with_filters_has_only_keys_of_sections(project, run, options, keys):
    data = json.loads(run(project, "explain", *options, "--json").out)
    assert list(data) == keys


def test_explain_filters_choose_sections_of_text(project, run):
    out = run(project, "explain", "--types", "--relations").out
    headings = [line for line in out.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Document types",
        "## Block types",
        UNUSED_BLOCK_TYPES,
        "## Relations",
        "## Rules",
    ]


def test_explain_text_in_language_of_project(german_project, run):
    lines = run(german_project, "explain", "--relations").out.splitlines()
    assert lines[0] == "## Relationen"
    assert lines[2].startswith("Eine Relation ist eine Art von Beziehung.")
    assert "## Regeln" in lines
    assert "### exists because of" in lines
    assert (
        "- Mindestens eine Beziehung 'exists because of' braucht jedes Dokument dieser Typen: "
        "Architecture decision, Functional requirement, Non-functional requirement, "
        "Stakeholder requirement. Sie kann im Front-Matter oder in einem seiner Blöcke stehen."
    ) in lines


# JSON of the reserved entries that the project does not list


def test_explain_json_names_unused_reserved_entries_with_meaning_and_level(tmp_path, run):
    configure(tmp_path, "block_types: {claim: {abbreviation: cl, label: Claim}}\n")
    data = json.loads(run(tmp_path, "explain", "--json").out)
    assert list(data["unused_reserved_block_types"]) == [k for k in BLOCKS if k != "claim"]
    assert data["unused_reserved_block_types"]["decision"] == {
        "label": "Decision",
        "description": "A decision that has been made.",
        "wording": code_wording("en")[1]["decision"],
    }
    unused = data["unused_reserved_relations"]
    assert list(unused) == list(RELATIONS)
    assert unused["derives-from"] == {
        "meaning": "The source exists because the target exists.",
        "why": True,
        "what_if": True,
        "level": "documents_and_parts",
    }
    levels = {key: entry["level"] for key, entry in unused.items()}
    assert (levels["supersedes"], levels["supports"], levels["opposes"]) == (
        "target_document",
        "parts",
        "parts",
    )
    assert (unused["supersedes"]["why"], unused["supersedes"]["what_if"]) == (False, False)


def test_explain_json_meanings_of_unused_entries_in_language_of_project(german_project, run):
    data = json.loads(run(german_project, "explain", "--json").out)
    assert data["unused_reserved_block_types"]["proposal"] == {
        "label": "Vorschlag",
        "description": "Festlegung, die jemand empfiehlt und die noch nicht getroffen ist.",
        "wording": code_wording("de")[1]["proposal"],
    }


# explain KEY

HOME = (
    "document_types:\n"
    "  note: {label: Note, path: notes, prefix: N, id_required: true}\n"
    "  log: {label: Log, path: logs, description: What was done.}\n"
    "block_types:\n"
    "  step: {abbreviation: st, label: Step, description: One thing to do.}\n"
    "  rationale: {abbreviation: why, label: Reason}\n"
    "relations:\n"
    "  refers-to:\n"
    "    field: refers to\n"
    "    meaning: Mentions it.\n"
    "    required: [log]\n"
    "    allowed: [{from: [log], to: [note], to_block: step}]\n"
    "  supports:\n"
    "    field: speaks for\n"
    "    allowed: [{from: [note], from_block: rationale, to: [note], required: true}]\n"
)
# In a file or pipe, the table has an empty line before and after it, and the sentences are list
# items
REFERS_TO = (
    "\n| source | target |\n|---|---|\n| Log | Step in Note |\n\n"
    "- Each document of the type Log needs at least one relationship 'refers to'. It can stand in "
    "the front matter or in one of its blocks.\n"
)
SPEAKS_FOR = (
    "\n| source | target |\n|---|---|\n| Reason in Note | Note |\n\n"
    "- Each document of the type Note needs at least one relationship 'speaks for' for references "
    "from Reason in Note to Note. It can stand in the front matter or in one of its blocks.\n"
    "- 'speaks for' connects parts: write it as an inline field in a block with a block ID. Its "
    "target is a part, linked with #^ and a block ID or with # and a heading.\n"
)
BLOCK_ROWS = (
    "For a block of this type, the rows of the document type that it stands in also apply. "
    "`explain` shows them with the key of the document type: log, note."
)


def listed(label: str) -> str:
    """The sentence after the paragraph under Relations in explain KEY."""
    return (
        f"Listed here are the relations whose table has a row for {label}, and the relations "
        "without a table."
    )


def test_explain_key_of_document_type_names_its_relations(tmp_path, run):
    # The rows with the document type or any document in source or target
    result = run(configure(tmp_path, HOME), "explain", "log")
    assert (result.code, result.err) == (0, "")
    rows = rule_texts.rows_paragraph()
    # In a file or pipe, the first line is a heading, the details are list items and Relations
    # and each field name are headings
    assert result.out == (
        "# log: Log, document type\n\n"
        "- Description: What was done.\n"
        "- Path: logs\n"
        "- Required relations: 'refers to'\n\n"
        f"## Relations\n\n{rows} {listed('Log')}\n\n"
        f"### refers to\n{REFERS_TO}"
    )
    out = run(tmp_path, "explain", "note").out
    assert out == (
        "# note: Note, document type\n\n"
        "- Path: notes\n"
        "- Prefix: N\n"
        "- Required: id\n"
        "- Required relations: 'speaks for'\n\n"
        f"## Relations\n\n{rows} {listed('Note')}\n\n"
        f"### refers to\n{REFERS_TO}\n### speaks for\n{SPEAKS_FOR}"
    )


def test_explain_key_of_document_type_joins_several_required_values(tmp_path, run):
    configure(
        tmp_path,
        "document_types: {note: {label: Note, path: notes, required_metadata: [title, tags]}}\n"
        "relations:\n"
        "  refers-to: {field: refers to, meaning: Mentions it., required: [note]}\n"
        "  derives-from: {field: needs, required: [note]}\n",
    )
    lines = run(tmp_path, "explain", "note").out.splitlines()
    assert "- Required: title, tags" in lines
    # By field name, like the relations below
    assert "- Required relations: 'needs', 'refers to'" in lines


def test_explain_key_of_block_types_says_whether_reserved(tmp_path, run):
    configure(tmp_path, HOME)
    rows = rule_texts.rows_paragraph()
    assert run(tmp_path, "explain", "step").out == (
        "# step: Step, block type\n\n"
        "- Description: One thing to do.\n"
        "- Abbreviation: st, such as `^st-1`\n\n"
        f"## Relations\n\n{rows} {listed('Step')} {BLOCK_ROWS}\n\n"
        f"### refers to\n{REFERS_TO}"
    )
    assert run(tmp_path, "explain", "rationale").out == (
        "# rationale: Reason, reserved block type\n\n"
        "- Meaning from understander: A reason for or against a statement. This includes the "
        "reason for a decision, a proposal or a claim, a purpose and an objection.\n"
        "- Abbreviation: why, such as `^why-1`\n\n"
        + wording_text("rationale", {"claim": "Claim"}, english=True)
        + f"\n## Relations\n\n{rows} {listed('Reason')} {BLOCK_ROWS}\n\n"
        f"### speaks for\n{SPEAKS_FOR}"
    )


def test_explain_key_of_relation_has_rules_and_examples(tmp_path, run):
    configure(tmp_path, HOME)
    rows = rule_texts.rows_paragraph()
    # Each combination of refers to has to_block, so both examples point to a block
    # The examples are list items in backticks, so that the output saved as a note gives no
    # relationship
    assert run(tmp_path, "explain", "refers-to").out == (
        "# refers-to: refers to, relation\n\n"
        "- Meaning: Mentions it.\n"
        "- why: no\n"
        "- what-if: no\n\n"
        f"## Rules\n\n{rows}\n\n"
        "Allowed references: the source may refer to the target with 'refers to'.\n"
        f"{REFERS_TO}\n"
        '- In the front matter: `refers to: "[[target#^ID]]"`\n'
        "- As an inline field: `(refers to:: [[target#^ID]])`\n"
    )
    assert run(tmp_path, "explain", "supports").out == (
        "# supports: speaks for, reserved relation\n\n"
        "- Meaning from understander: The source is an argument for the statement in the "
        "target.\n"
        "- why: no\n"
        "- what-if: yes\n\n"
        f"## Rules\n\n{rows}\n\n"
        "Allowed references: the source may refer to the target with 'speaks for'.\n"
        f"{SPEAKS_FOR}\n"
        "- As an inline field: `(speaks for:: [[target#^ID]])`\n"
    )


def test_explain_key_of_reserved_relations_says_that_why_follows_them(tmp_path, run):
    configure(tmp_path, "relations: {derives-from: {field: needs}}\n")
    assert run(tmp_path, "explain", "derives-from").out.splitlines()[3:5] == [
        "- why: yes",
        "- what-if: yes",
    ]
    assert run(tmp_path, "explain", "resolves").out.splitlines()[3:5] == [
        "- why: yes",
        "- what-if: yes",
    ]


def test_explain_key_of_relation_without_rules_has_no_line_of_rules(tmp_path, run):
    configure(tmp_path, "relations: {refers-to: {field: refers to, meaning: Mentions it.}}\n")
    lines = run(tmp_path, "explain", "refers-to").out.splitlines()
    assert lines[lines.index("## Rules") + 1 : lines.index("## Rules") + 3] == ["", "No rules."]


def test_explain_key_of_unused_reserved_entries_says_how_to_use_them(tmp_path, run, monkeypatch):
    configure(tmp_path, HOME)
    # The label comes from understander, so the entry needs only the abbreviation. In a file or
    # pipe, the line of YAML is a code block
    # The block Wording and block type stands before the entry for block_types
    labels = {"claim": "Claim", "proposal": "Proposal"}
    assert run(tmp_path, "explain", "question").out == (
        "# question: Question, reserved block type, not listed in the project\n\n"
        "- Meaning from understander: A question that the text asks, open or answered.\n\n"
        + wording_text("question", labels, english=True)
        + "\nTo use it, add under block_types:\n\n"
        "```yaml\nquestion: { abbreviation: … }\n```\n"
    )
    opposes = (
        "opposes: reserved relation, not listed in the project",
        (
            "Meaning from understander: The source is an argument against the statement in the "
            "target. Both can hold at the same time."
        ),
    )
    assert run(tmp_path, "explain", "opposes").out == (
        f"# {opposes[0]}\n\n"
        f"- {opposes[1]}\n"
        "- why: no\n"
        "- what-if: yes\n"
        "- Level: only parts\n\n"
        "To use it, add under relations:\n\n"
        "```yaml\nopposes: { field: … }\n```\n"
    )
    # In a terminal, the line of YAML is indented
    monkeypatch.setattr("understander.cli.commands.explain.stdout_is_terminal", lambda: True)
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    assert run(tmp_path, "explain", "question").out == (
        "question: Question, reserved block type, not listed in the project\n"
        "Meaning from understander: A question that the text asks, open or answered.\n\n"
        + wording_text("question", labels, english=True, terminal=True)
        + "\nTo use it, add under block_types:\n"
        "  question: { abbreviation: … }\n"
    )
    assert run(tmp_path, "explain", "opposes").out == (
        f"{opposes[0]}\n{opposes[1]}\n"
        "why: no\n"
        "what-if: yes\n"
        "Level: only parts\n"
        "To use it, add under relations:\n"
        "  opposes: { field: … }\n"
    )


def test_explain_key_of_several_entries_shows_each_with_empty_line_between(tmp_path, run):
    configure(tmp_path, "document_types: {question: {label: Asked, path: asked}}\n")
    rows = rule_texts.rows_paragraph()
    assert run(tmp_path, "explain", "question").out == (
        "# question: Asked, document type\n\n"
        "- Path: asked\n\n"
        f"## Relations\n\n{rows} {listed('Asked')}\n\nnone\n"
        "\n"
        "# question: Question, reserved block type, not listed in the project\n\n"
        "- Meaning from understander: A question that the text asks, open or answered.\n\n"
        + wording_text("question", {"claim": "Claim", "proposal": "Proposal"}, english=True)
        + "\nTo use it, add under block_types:\n\n"
        "```yaml\nquestion: { abbreviation: … }\n```\n\n"
        f"{TAKEN}\n"
    )


TAKEN = (
    "The document type 'question' has the key of the reserved block type 'question'. Rename the "
    "document type before you use the block type, such as to question-record."
)


def test_explain_says_that_document_type_takes_key_of_unused_reserved_block_type(tmp_path, run):
    configure(tmp_path, "document_types: {question: {label: Asked, path: asked}}\n")
    out = run(tmp_path, "explain", "--types").out
    assert out.endswith(
        "| statement | Statement | A statement that another text can rely on. |\n\n" + TAKEN + "\n"
    )
    assert run(tmp_path, "explain", "question").out.endswith(
        "question: { abbreviation: … }\n```\n\n" + TAKEN + "\n"
    )
    assert TAKEN not in run(configure(tmp_path, ""), "explain").out


# The overview names the unused reserved entries and the rules of each relation


def test_explain_in_household_names_unused_reserved_entries_rules_and_registry(tmp_path, run):
    shutil.copy(HOUSEHOLD / "understander.yml", tmp_path)
    data = json.loads(run(tmp_path, "explain", "--json").out)
    assert list(data["unused_reserved_block_types"]) == [
        k for k in BLOCKS if k not in ("claim", "rationale")
    ]
    assert list(data["unused_reserved_relations"]) == [
        "resolves",
        "constrained-by",
        "quotes",
        "opposes",
    ]
    out = run(tmp_path, "explain").out
    lines = out.splitlines()
    assert (
        "| quotes | The source reproduces a passage from the target word for word. | yes | yes "
        "| documents and parts |"
    ) in lines
    assert any(line.startswith("| derives-from | based on | yes | yes | yes | ") for line in lines)
    assert any(
        line.startswith("| performed-per | performed per | no | no | no | ") for line in lines
    )
    # The rows of based on by label of source, then of target
    assert (
        "### based on\n\n"
        "Allowed references: the source may refer to the target with 'based on'.\n\n"
        "| source | target |\n|---|---|\n"
        "| Decision | Observation in Maintenance log |\n"
        "| Decision | Note |\n"
        "| Instruction | Observation in Maintenance log |\n"
        "| Instruction | Note |\n\n"
        "- Each document of the type Decision needs at least one relationship 'based on'. "
        "It can stand in the front matter or in one of its blocks.\n\n"
    ) in out
    assert (
        "- Chains of 'prerequisite' do not lead back to their start. A chain continues only at "
        "the document or block that the previous reference points to."
    ) in lines
    assert "->" not in out
    not_set = "Not set, so understander does not check these values."
    registry = run(tmp_path, "explain", "--registry").out
    assert registry.count(not_set) == 3


def test_explain_in_demo_project_names_unused_block_types_and_no_unused_relations(project, run):
    data = json.loads(run(project, "explain", "--json").out)
    assert list(data["unused_reserved_block_types"]) == ["proposal", "statement"]
    assert data["unused_reserved_relations"] == {}
    assert UNUSED_RELATIONS not in run(project, "explain").out


# explain KEY shows a single entry of the configuration


def test_explain_key_in_household_names_taken_key_level_and_examples(tmp_path, run):
    shutil.copy(HOUSEHOLD / "understander.yml", tmp_path)
    decision = run(tmp_path, "explain", "decision").out
    assert decision.startswith("# decision: Decision, document type\n")
    assert (
        "\n\n# decision: Decision, reserved block type, not listed in the project\n"
    ) in decision
    assert decision.endswith(
        "\nThe document type 'decision' has the key of the reserved block type 'decision'. "
        "Rename the document type before you use the block type, such as to decision-record.\n"
    )
    # In a pipe, an empty line separates the list of sentences from the example
    assert run(tmp_path, "explain", "supports").out.endswith(
        "\n- 'speaks for' connects parts: write it as an inline field in a block with a block ID. "
        "Its target is a part, linked with #^ and a block ID or with # and a heading.\n\n"
        "- As an inline field: `(speaks for:: [[target#^ID]])`\n"
    )
    assert run(tmp_path, "explain", "derives-from").out.endswith(
        '- In the front matter: `based on: "[[target]]"`\n'
        "- As an inline field: `(based on:: [[target]])`\n"
    )


def test_explain_key_in_language_of_project(german_project, run):
    out = run(german_project, "explain", "derives-from").out
    assert out.splitlines()[:3] == [
        "# derives-from: exists because of, reservierte Relation",
        "",
        "- Bedeutung von understander: Die Quelle existiert, weil das Ziel existiert.",
    ]


@pytest.mark.parametrize("key", ["unknown", "TEAM/N-01", "Notes", "Mentions it."])
def test_explain_unknown_key_ends_with_2_and_points_to_about(tmp_path, run, key):
    result = run(configure(tmp_path, HOME), "explain", key)
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        f"'{key}' is no key of a document type, block type or relation in understander.yml, "
        "no label of a document type or block type, no field name of a relation and no "
        "reserved key. For a document, run `understander about ID`.\n"
    )


@pytest.mark.parametrize(
    ("value", "heads"),
    [
        ("Note", ["note: Note, document type"]),
        ("  reason ", ["rationale: Reason, reserved block type"]),
        ("STEP", ["step: Step, block type"]),
        # the label of a reserved block type that the project does not list
        ("question", ["question: Question, reserved block type, not listed in the project"]),
        (
            "out of  SCOPE",
            ["out-of-scope: Out of scope, reserved block type, not listed in the project"],
        ),
        # a document type and a block type with the same label, and a label with two spaces
        ("Same  thing", ["same-doc: Same thing, document type", "same: Same thing, block type"]),
    ],
)
def test_explain_label_shows_document_types_and_block_types_with_it(tmp_path, run, value, heads):
    # A label, without regard to case and repeated spaces
    configure(
        tmp_path,
        HOME.replace(
            "block_types:\n",
            "  same-doc: {label: Same thing, path: same}\nblock_types:\n"
            "  same: {abbreviation: sm, label: Same thing}\n",
        ),
    )
    result = run(tmp_path, "explain", value)
    assert (result.code, result.err) == (0, "")
    assert [line[2:] for line in result.out.splitlines() if line.startswith("# ")] == heads


@pytest.mark.parametrize(
    ("value", "entry"),
    [
        ("NOTE", ("document_type", "note", True)),
        ("STEP", ("block_type", "step", True)),
        ("out of scope", ("block_type", "out-of-scope", False)),
    ],
)
def test_explain_label_in_json_has_kind_key_and_whether_project_lists_it(
    tmp_path, run, value, entry
):
    result = run(configure(tmp_path, HOME), "explain", value, "--json")
    assert [(e["kind"], e["key"], e["in_use"]) for e in json.loads(result.out)] == [entry]


def test_explain_key_comes_before_label_and_field_name(tmp_path, run):
    # The key of one entry is the label of another: only the entry with the key
    configure(
        tmp_path,
        "document_types: {note: {label: step, path: notes}}\n"
        "block_types: {step: {abbreviation: st, label: Step}}\n",
    )
    heads = [line for line in run(tmp_path, "explain", "step").out.splitlines() if line[:2] == "# "]
    assert heads == ["# step: Step, block type"]


@pytest.mark.parametrize("option", ["--types", "--relations", "--registry", "--syntax"])
def test_explain_key_with_filter_ends_with_2(tmp_path, run, option):
    result = run(configure(tmp_path, HOME), "explain", "step", option)
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "A key cannot be combined with --types, --relations, --registry or --syntax.\n"
    )


def test_explain_key_json_has_kind_in_use_entry_and_combinations(tmp_path, run):
    configure(tmp_path, HOME)
    data = json.loads(run(tmp_path, "explain", "log", "--json").out)
    combination = {
        "relation": "refers-to",
        "from": ["log"],
        "to": ["note"],
        "from_block": None,
        "to_block": "step",
        "max_outgoing": None,
        "max_incoming": None,
        "required": False,
    }
    assert data == [
        {
            "kind": "document_type",
            "key": "log",
            "in_use": True,
            "prefix": None,
            "label": "Log",
            "path": "logs",
            "description": "What was done.",
            "color": "#ffffff",
            "id_required": False,
            "required_metadata": [],
            "combinations": [combination],
            "required_by": ["refers-to"],
            "relations_without_allowed": [],
        }
    ]
    explained = json.loads(run(tmp_path, "explain", "--json").out)
    step = json.loads(run(tmp_path, "explain", "step", "--json").out)
    assert step == [
        {"kind": "block_type", "key": "step", "in_use": True}
        | explained["block_types"]["step"]
        | {"combinations": [combination], "relations_without_allowed": []}
    ]
    relation = json.loads(run(tmp_path, "explain", "refers-to", "--json").out)
    assert relation == [
        {"kind": "relation", "key": "refers-to", "in_use": True}
        | explained["relations"]["refers-to"]
        | {"combinations": [combination]}
    ]


def test_explain_key_json_of_unused_reserved_entries_is_not_in_use(tmp_path, run):
    configure(tmp_path, "document_types: {question: {label: Asked, path: asked}}\n")
    data = json.loads(run(tmp_path, "explain", "question", "--json").out)
    assert [(e["kind"], e["in_use"]) for e in data] == [
        ("document_type", True),
        ("block_type", False),
    ]
    assert data[1] == {
        "kind": "block_type",
        "key": "question",
        "in_use": False,
        "label": "Question",
        "description": "A question that the text asks, open or answered.",
        "wording": code_wording("en")[1]["question"],
        "wording_rule": code_wording("en")[0],
        "combinations": [],
        "relations_without_allowed": [],
    }
    assert json.loads(run(tmp_path, "explain", "quotes", "--json").out) == [
        {
            "kind": "relation",
            "key": "quotes",
            "in_use": False,
            "meaning": "The source reproduces a passage from the target word for word.",
            "why": True,
            "what_if": True,
            "level": "documents_and_parts",
            "combinations": [],
        }
    ]


# Outputs of explain in a copy of the household


def household_copy(tmp_path) -> Path:
    """Copy of the household without the index."""
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    return root


def test_explain_outputs_saved_as_notes_give_no_finding_relationship_or_block_id(tmp_path, run):
    # The examples stand in backticks, so a saved output states nothing
    root = household_copy(tmp_path)
    before = run(root, "read").out.splitlines()
    outputs = {
        "Übersicht": [],
        "Grund": ["Reason"],
        "Entscheidung": ["decision"],
        "Schritt": ["step"],
        "Beruht": ["derives-from"],
        "Spricht": ["supports"],
        # reserved entries that the household does not list, with the code block of YAML
        "Frage": ["question"],
        "Löst": ["resolves"],
    }
    for name, args in outputs.items():
        text = run(root, "explain", *args).out
        (root / "notes" / f"{name}.md").write_text(text, encoding="utf-8")
    after = run(root, "read").out.splitlines()
    # Only the numbers of documents and sections grow
    assert int(after[0].split(" ")[0]) == int(before[0].split(" ")[0]) + len(outputs)
    assert after[0].split(", ")[2:] == before[0].split(", ")[2:]
    assert after[1:] == before[1:]
    assert run(root, "check").code == 0


# Syntax


def code_syntax(language: str, *, field: str, abbreviation: str) -> list[tuple[str, str]]:
    """The rows of the section Syntax from SYNTAX in the language, with the field name and the
    abbreviation of the examples."""
    i18n.activate(language)
    values = {
        "field": field,
        "abbreviation": abbreviation,
        "target": _("target"),
        "key": "conflicts-with",
        "mib": 1,
    }
    return [(_(element), _(rule).format(**values)) for element, rule in SYNTAX]


@pytest.mark.parametrize("english", [False, True])
def test_explain_in_household_ends_with_syntax(tmp_path, run, english):
    # Rows in the order of SYNTAX, with the field name and the abbreviation of the
    # examples of the household
    root = household_in(tmp_path, english=english)
    language = "en" if english else "de"
    rows = code_syntax(language, field="based on", abbreviation="observation")
    heading, columns, paragraph = _("Syntax"), [_("element"), _("rule")], _(SYNTAX_PARAGRAPH)
    assert len(rows) == 17
    out = run(root, "explain").out
    headings = [line for line in out.splitlines() if line.startswith("## ")]
    assert headings[-2:] == [
        "## " + ("Commands of the team" if english else "Befehle des Teams"),
        "## " + heading,
    ]
    section = out[out.index("## " + heading) :]
    # A | in a cell of a Markdown table stands as \|
    cells = [(element.replace("|", "\\|"), rule.replace("|", "\\|")) for element, rule in rows]
    assert (
        section
        == "\n".join(
            [f"## {heading}", "", paragraph, "", f"| {' | '.join(columns)} |", "|---|---|"]
            + [f"| {element} | {rule} |" for element, rule in cells]
        )
        + "\n"
    )
    assert "{" not in section
    assert run(root, "explain", "--syntax").out == section
    data = json.loads(run(root, "explain", "--json").out)["syntax"]
    assert data == [{"element": element, "rule": rule} for element, rule in rows]
    assert json.loads(run(root, "explain", "--syntax", "--json").out) == {"syntax": data}
    result = run(root, "explain", "--syntax", "rationale")
    assert (result.code, result.out) == (2, "")
    assert "--syntax" in result.err


@pytest.mark.parametrize(
    ("language", "field", "abbreviation"), [("en", "field name", "abbr"), ("de", "Feldname", "abk")]
)
def test_explain_syntax_without_relations_and_block_types_names_placeholders(
    tmp_path, run, language, field, abbreviation
):
    configure(tmp_path, f"language: {language}\n")
    out = run(tmp_path, "explain", "--syntax").out
    rows = code_syntax(language, field=field, abbreviation=abbreviation)
    for _element, rule in rows:
        assert f" | {rule.replace('|', chr(92) + '|')} |\n" in out
    assert "{" not in out


# The line of --syntax and the end of the description in explain --help
HELP_SYNTAX = {
    "en": ("only the syntax that understander reads", "and the syntax that understander reads."),
    "de": (
        "nur die Schreibweise, die understander liest",
        "und die Schreibweise, die understander liest.",
    ),
}


@pytest.mark.parametrize("language", ["en", "de"])
def test_explain_help_names_syntax_in_line_of_option_and_description(
    tmp_path, monkeypatch, capsys, language
):
    configure(tmp_path, f"language: {language}\n")
    text = " ".join(help_text(monkeypatch, capsys, tmp_path, "explain", "--help").split())
    help_line, description = HELP_SYNTAX[language]
    assert f"--syntax {help_line}" in text
    assert description in text


# Wording of the reserved block types


def household_in(tmp_path, *, english: bool) -> Path:
    """Copy of the household, with language: de for German."""
    root = household_copy(tmp_path)
    if not english:
        config = root / "understander.yml"
        text = config.read_text(encoding="utf-8")
        assert text.count("\nlanguage: en\n") == 1
        config.write_text(text.replace("\nlanguage: en\n", "\nlanguage: de\n"), encoding="utf-8")
    return root


@pytest.mark.parametrize("english", [False, True])
def test_explain_key_in_household_shows_wording(tmp_path, run, english):
    # Before the relations of a reserved block type, before the entry for block_types
    # of one that the household does not list; claim with the label of the household
    root = household_in(tmp_path, english=english)
    out = run(root, "explain", "rationale").out
    block = wording_text("rationale", {"claim": "Observation"}, english=english)
    relations = "## Relations" if english else "## Relationen"
    assert block + "\n" + relations in out
    proposal = "Proposal" if english else "Vorschlag"
    out = run(root, "explain", "question").out
    block = wording_text(
        "question", {"claim": "Observation", "proposal": proposal}, english=english
    )
    usage = (
        "To use it, add under block_types:"
        if english
        else "Zum Nutzen unter block_types eintragen:"
    )
    assert block + "\n" + usage in out


@pytest.mark.parametrize("english", [False, True])
def test_explain_key_of_block_type_without_neighbours_has_no_heading_neighbours(
    tmp_path, run, english
):
    # The block type statement has no neighbour, so the heading Neighbours is left out
    root = household_in(tmp_path, english=english)
    out = run(root, "explain", "statement").out
    block = wording_text("statement", {}, english=english)
    assert block in out
    assert "### " + _("Neighbours") not in out
    assert "### " + _("Examples") in out


def test_explain_json_in_household_has_wording_of_each_reserved_block_type(tmp_path, run):
    from understander import mcp  # noqa: PLC0415 - the package mcp loads slowly

    root = household_copy(tmp_path)
    data = json.loads(run(root, "explain", "--json").out)
    rule, wordings = code_wording("en")
    assert list(wordings) == BLOCKS
    assert all(
        set(n["block_types"]) <= set(BLOCKS) for w in wordings.values() for n in w["neighbors"]
    )
    assert wordings["statement"]["neighbors"] == []
    assert data["wording_rule"] == rule
    assert list(data).index("wording_rule") == list(data).index("block_types") - 1
    reserved = {**data["block_types"], **data["unused_reserved_block_types"]}
    assert {key: reserved[key]["wording"] for key in BLOCKS} == wordings
    assert data["block_types"]["step"]["wording"] is None
    assert json.loads(run(root, "explain", "--types", "--json").out)["wording_rule"] == rule
    assert "wording_rule" not in json.loads(run(root, "explain", "--relations", "--json").out)
    [entry] = json.loads(run(root, "explain", "rationale", "--json").out)
    assert (entry["wording"], entry["wording_rule"]) == (wordings["rationale"], rule)
    assert all(
        "wording_rule" not in e for e in json.loads(run(root, "explain", "step", "--json").out)
    )
    description = mcp.STANDARD["explain"].description
    assert "does not use, the wording that fits each reserved block type, owners" in description


def test_explain_overview_in_household_has_no_wording(tmp_path, run):
    root = household_copy(tmp_path)
    out = run(root, "explain").out
    rule, wordings = code_wording("en")
    texts = [_(WORDING_TITLES["block"]), rule["rule"], rule["words"], *rule["notes"]]
    texts += [wording["text"] for wording in wordings.values()]
    assert [text for text in texts if text in out] == []


def test_explain_paragraphs_of_relations_block_types_and_namespaces_in_household(tmp_path, run):
    out = run(household_copy(tmp_path), "explain").out
    relations = out.split("## Relations\n\n")[1].split("\n\n| key")[0].split("\n\n")
    assert relations[0].startswith("A relation is a kind of relationship.")
    assert relations[0].endswith("the colour in `visualize` and all other rules.")
    assert relations[1].startswith("`why` shows what a document, section or block goes back to.")
    assert (
        "Only reserved relations have yes, because understander evaluates the meaning of these "
        "alone. The meaning of a relation that is not reserved is a text for the reader."
    ) in relations[1]
    block_types = out.split("## Block types\n\n")[1].split("\n\n")[0]
    assert block_types.startswith("A block type states how the writer means a block.")
    assert "such as `^observation-1`." in block_types
    assert (
        "The column owner names the owner from owners that is responsible for the namespace. "
        "For the owner of a document, `check` only tests whether it is listed under owners."
    ) in out


def test_explain_relations_without_relations_has_both_paragraphs(tmp_path, run):
    out = run(configure(tmp_path, ""), "explain", "--relations").out
    paragraphs = out.split("## Relations\n\n")[1].split("\n\n")
    assert paragraphs[1].startswith("`why` shows what a document, section or block goes back to.")
    assert paragraphs[2] == "none"


def test_check_in_household_names_allowed_targets_of_source(tmp_path, run):
    # E-REL-TYPE names the targets that the source may point to
    root = household_copy(tmp_path)
    link = '---\nbased on: "[[Bleed the heating]]"\n---\n# {}\n'
    (root / "decisions" / "Purchase.md").write_text(link.format("Purchase"), encoding="utf-8")
    (root / "notes" / "Hint.md").write_text(link.format("Hint"), encoding="utf-8")
    run(root, "read")
    found = [line for line in run(root, "check").out.splitlines() if "E-REL-TYPE" in line]
    target = "to doc/instructions/Bleed the heating is not allowed."
    assert found == [
        (
            f"E-REL-TYPE decisions/Purchase.md:2 'based on' from doc/decisions/Purchase "
            f"{target} From Decision, 'based on' may point to: Observation in Maintenance log, "
            "Note."
        ),
        (
            f"E-REL-TYPE notes/Hint.md:2 'based on' from doc/notes/Hint {target} "
            "understander.yml allows no reference with 'based on' from Note."
        ),
    ]


def test_explain_reserved_block_type_without_label_has_label_of_glossary(tmp_path, run):
    # The same label in explain, about, stats and explain --json
    configure(
        tmp_path,
        "language: de\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {out-of-scope: {abbreviation: oos}}\n",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("# A\n\nNot part of it. ^oos-1\n", encoding="utf-8")
    assert run(tmp_path, "read").code == 0
    assert "| out-of-scope | oos | Abgrenzung | ja | " in run(tmp_path, "explain", "--types").out
    data = json.loads(run(tmp_path, "explain", "--json").out)
    assert data["block_types"]["out-of-scope"]["label"] == "Abgrenzung"
    assert "  Blocktyp: Abgrenzung\n" in run(tmp_path, "about", "notes/a#^oos-1").out
    assert "| Abgrenzung | 1 |" in run(tmp_path, "stats").out


def test_explain_in_demo_project_names_label_of_unused_reserved_block_type(german_project, run):
    out = run(german_project, "explain", "--types").out
    assert (
        "| proposal | Vorschlag | Festlegung, die jemand empfiehlt und die noch nicht getroffen "
        "ist. |"
    ) in out


def test_explain_in_household_sorts_tables_and_rules_and_json_keeps_order(tmp_path, run):
    root = household_copy(tmp_path)
    out = run(root, "explain").out

    def keys(heading: str) -> list[str]:
        table = out.split(f"## {heading}\n\n")[1].split("\n\n## ")[0]
        return [line.split(" | ")[0].removeprefix("| ") for line in table.splitlines()[-20:]]

    relations = keys("Relations")
    assert relations[relations.index("|---|---|---|---|---|---|") + 1 :] == [
        "conflicts-with",
        "derives-from",
        "informed-by",
        "performed-per",
        "requires",
        "supersedes",
        "supports",
    ]
    block_types = keys("Block types")
    assert block_types[block_types.index("|---|---|---|---|---|") + 1 :] == [
        "claim",
        "rationale",
        "step",
    ]
    headings = [line for line in out.splitlines() if line.startswith("### ")]
    assert headings == [
        "### based on",
        "### contradicts",
        "### informed by",
        "### performed per",
        "### prerequisite",
        "### replaces",
        "### speaks for",
    ]
    configured = yaml.safe_load((HOUSEHOLD / "understander.yml").read_text(encoding="utf-8"))
    data = json.loads(run(root, "explain", "--json").out)
    assert list(data["relations"]) == list(configured["relations"])
    assert list(data["block_types"]) == list(configured["block_types"])


def test_explain_key_in_demo_project_shows_rows_with_any_document(german_project, run):
    out = run(german_project, "explain", "functional-requirement").out
    assert (
        "\n### applies if\n\n| Quelle | Ziel |\n|---|---|\n"
        "| Acceptance criterion in jedem Dokument | Acceptance criterion in jedem Dokument |\n"
    ) in out


def test_explain_examples_of_relations_in_demo_project(german_project, run):
    # The first relation of the table that a document type needs and that may stand in the
    # front matter
    out = run(german_project, "explain", "--relations").out
    relations = out.split("## Relationen\n\n")[1].split("\n\n")[0]
    # The first relation that a document type needs
    assert 'etwa `exists because of: "[[Ziel]]"`, oder als Inline-Feld' in relations
    assert run(german_project, "explain", "applies-if").out.endswith(
        "\n- Als Inline-Feld: `(applies if:: [[Ziel#^ID]])`\n"
    )
    assert "Im Front-Matter" not in run(german_project, "explain", "applies-if").out


def test_explain_in_household_names_write_once_and_acyclic(tmp_path, run):
    root = household_copy(tmp_path)
    out = run(root, "explain", "--relations").out
    contradicts = out.split("### contradicts\n\n")[1].split("\n\n### ")[0]
    assert contradicts.endswith(
        "- 'contradicts' applies in both directions and is written in only one of the two "
        "documents."
    )
    requires = out.split("### prerequisite\n\n")[1].split("\n\n### ")[0]
    assert requires.endswith(
        "- Chains of 'prerequisite' do not lead back to their start. A chain continues only at "
        "the document or block that the previous reference points to."
    )


@pytest.mark.parametrize(
    ("front_matter", "cycle"), [(False, False), (True, True)], ids=["block", "document"]
)
def test_check_chain_continues_only_at_target_of_previous_reference(
    tmp_path, run, front_matter, cycle
):
    # Descale washing machine requires Clean lint filter. A step in Clean lint filter
    # that requires Descale washing machine forms no cycle, the whole document does
    root = household_copy(tmp_path)
    path = root / "instructions" / "Clean lint filter.md"
    text = path.read_text(encoding="utf-8")
    link = "[[Descale washing machine]]"
    if front_matter:
        text = f'---\nprerequisite: "{link}"\n---\n' + text
    else:
        step = "drain into the bowl. ^step-2"
        assert text.count(step) == 1
        text = text.replace(step, f"drain into the bowl. (prerequisite:: {link}) ^step-2")
    path.write_text(text, encoding="utf-8")
    assert run(root, "read").code == 0
    assert ("E-REL-CYCLE" in run(root, "check").out) is cycle


# MCP


def test_explain_tool_takes_filters(project, run):
    from tests.test_mcp import calls, texts  # noqa: PLC0415 - the client of mcp starts slowly

    filters = [
        {"relations": True},
        {"types": True},
        {"registry": True},
        {"syntax": True},
        {"types": True, "relations": True},
    ]
    results = calls(project, *(("explain", f) for f in filters))
    for arguments, result in zip(filters, results, strict=True):
        options = [f"--{key}" for key in arguments]
        assert texts(result) == [run(project, "explain", *options, "--json").out], arguments


def test_explain_tool_takes_key(tmp_path, run):
    from tests.test_mcp import calls  # noqa: PLC0415 - the client of mcp starts slowly

    configure(tmp_path, HOME)
    found, unknown, combined = calls(
        tmp_path,
        ("explain", {"key": "step"}),
        ("explain", {"key": "unknown"}),
        ("explain", {"key": "step", "types": True}),
    )
    assert found.content[0].text == run(tmp_path, "explain", "step", "--json").out
    assert (found.is_error, unknown.is_error, combined.is_error) == (False, True, True)
    assert "understander about ID" in unknown.content[0].text


# The relations of a single entry, shared folders and the example relation


def test_explain_key_of_block_type_without_rows_in_household_shows_paragraph_and_none(
    tmp_path, run, monkeypatch
):
    # The sentence names the keys of all document types, the last
    # sentence says that no table has a row for the block type
    root = household_copy(tmp_path)
    paragraph = (
        f"{rule_texts.rows_paragraph()} Listed here are the relations whose table has a row for "
        "Step, and the relations without a table. For a block of this type, the rows of the "
        "document type that it stands in also apply. `explain` shows them with the key of the "
        "document type: decision, instruction, maintenance-log, note."
    )
    none = "No table has a row of its own for Step."
    assert run(root, "explain", "step").out == (
        "# step: Step, block type\n\n"
        "- Abbreviation: step, such as `^step-1`\n\n"
        f"## Relations\n\n{paragraph}\n\n{none}\n"
    )
    monkeypatch.setattr("understander.cli.commands.explain.stdout_is_terminal", lambda: True)
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    assert run(root, "explain", "step").out == (
        "step: Step, block type\n"
        "Abbreviation: step, such as `^step-1`\n"
        f"Relations:\n{paragraph}\n\n{none}\n"
    )


def test_explain_in_household_shows_required_relations_rows_and_sentences(tmp_path, run):
    root = household_copy(tmp_path)
    assert "Required relations: 'based on'" in run(root, "explain", "decision").out
    out = run(root, "explain", "instruction").out
    shown = out.split("\n### based on\n\n")[1].split("\n\n### contradicts\n")[0]
    assert shown == (
        "| source | target |\n|---|---|\n"
        "| Instruction | Observation in Maintenance log |\n"
        "| Instruction | Note |\n\n"
        "- Each document of the type Decision needs at least one relationship 'based on'. "
        "It can stand in the front matter or in one of its blocks."
    )


def test_explain_in_household_with_shared_folder_names_it(tmp_path, run, monkeypatch):
    root = household_with_shared_folder(tmp_path)
    sentence = (
        "The document types maintenance-log and note share the folder logs. A document there "
        "names its type with type: in the front matter."
    )
    row = (
        "| note | Note |  |  | logs | Hint or observation, for example the tip of a tradesperson. |"
    )
    types = run(root, "explain", "--types").out
    assert f"{row}\n\n{sentence}\n\n## Block types\n" in types
    shared = (
        "Folder shared with: maintenance-log. A document there names its type with type: in the "
        "front matter."
    )
    lines = run(root, "explain", "note").out.splitlines()
    assert lines[lines.index("- Path: logs") + 1] == "- " + shared
    monkeypatch.setattr("understander.cli.commands.explain.stdout_is_terminal", lambda: True)
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    lines = run(root, "explain", "maintenance-log").out.splitlines()
    assert lines[lines.index("Path: logs") + 1] == shared.replace("maintenance-log", "note")
    # The JSON already has the path of each type
    data = json.loads(run(root, "explain", "--types", "--json").out)
    plain_root = household_copy(tmp_path / "plain")
    plain = json.loads(run(plain_root, "explain", "--types", "--json").out)
    assert data["document_types"]["note"].keys() == plain["document_types"]["note"].keys()
    assert sentence not in run(plain_root, "explain").out


def test_explain_shared_project_folder_is_named_dot(tmp_path, run):
    configure(tmp_path, "document_types: {a: {label: A, path: .}, b: {label: B, path: ./}}\n")
    assert (
        "\n\nThe document types a and b share the folder .. A document there names its type with "
        "type: in the front matter.\n"
    ) in run(tmp_path, "explain", "--types").out


def test_explain_example_takes_first_needed_relation_in_household(tmp_path, run):
    # The example takes based on, the first relation by key that a document type needs
    out = run(household_copy(tmp_path), "explain", "--relations").out
    relations = out.split("## Relations\n\n")[1].split("\n\n")[0]
    assert 'such as `based on: "[[target]]"`, or as an inline field' in relations
    assert "such as `(based on:: [[target]])`." in relations


NEEDED = "allowed: [{from: [note], to: [note], required: true}]"
NEEDED_PART = "allowed: [{from: [note], from_block: step, to: [note], required: true}]"


@pytest.mark.parametrize(
    ("relations", "field"),
    [
        # the first relation by key that a type needs, at the relation or at a combination
        ("a-rel: {}\n  b-rel: {required: [note]}\n  c-rel: {required: [note]}", "b"),
        (f"a-rel: {{}}\n  b-rel: {{{NEEDED}}}", "b"),
        # a needed relation between parts allows no reference from the front matter
        (f"a-rel: {{}}\n  b-rel: {{{NEEDED_PART}}}", "a"),
        # without a needed relation the first that may stand in the front matter
        ("a-rel: {}\n  b-rel: {}", "a"),
    ],
    ids=["required", "combination", "only-parts", "none-needed"],
)
def test_explain_example_relation_prefers_needed_one(tmp_path, run, relations, field):
    # Each relation gets its field name and a meaning
    entries = re.sub(
        r"(\w)-rel: \{",
        lambda m: f"{m.group(1)}-rel: {{field: {m.group(1)}, meaning: M, ",
        relations,
    ).replace(", }", "}")
    configure(
        tmp_path,
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {step: {abbreviation: st, label: Step}}\n"
        f"relations:\n  {entries}\n",
    )
    result = run(tmp_path, "explain", "--relations")
    assert result.err == ""
    assert f'such as `{field}: "[[target]]"`, or as an inline field' in result.out


def test_explain_document_type_lists_relations_without_table_in_file_and_terminal(
    tmp_path, run, monkeypatch
):
    root = configure(
        tmp_path,
        HOME + "  aside: {field: aside, meaning: Is near.}\n"
        "  before: {field: comes before, meaning: Is earlier., acyclic: true}\n",
    )
    cycle = (
        "Chains of 'comes before' do not lead back to their start. A chain continues only at the "
        "document or block that the previous reference points to."
    )
    required = (
        "Each document of the type Log needs at least one relationship 'refers to'. It can stand "
        "in the front matter or in one of its blocks."
    )
    out = run(root, "explain", "log").out
    assert out.split("Log, and the relations without a table.\n", 1)[1] == (
        "\n### aside\nNo rules.\n"
        f"\n### comes before\n- {cycle}\n"
        "\n### refers to\n\n| source | target |\n|---|---|\n| Log | Step in Note |\n\n"
        f"- {required}\n"
    )
    monkeypatch.setattr("understander.cli.commands.explain.stdout_is_terminal", lambda: True)
    monkeypatch.setattr("understander.cli.output.stdout_is_terminal", lambda: True)
    out = run(root, "explain", "log").out
    assert out.split("Log, and the relations without a table.\n", 1)[1] == (
        "\naside\nNo rules.\n"
        f"\ncomes before\n{cycle}\n"
        "\nrefers to\nsource  target\n------  ------------\nLog     Step in Note\n"
        f"{required}\n"
    )
    lines = run(root, "explain", "refers-to").out.splitlines()
    start = lines.index("Allowed references: the source may refer to the target with 'refers to'.")
    assert lines[start - 1].endswith("All other rules are in understander.yml.")


def test_explain_block_type_without_document_types_names_no_keys(tmp_path, run):
    root = configure(tmp_path, "block_types: {step: {abbreviation: st, label: Step}}\n")
    assert run(root, "explain", "step").out.endswith(
        "For a block of this type, the rows of the document type that it stands in also apply. "
        "`explain` shows them with the key of the document type.\n\n"
        "No table has a row of its own for Step.\n"
    )


# The labels sort otherwise than the keys and, with regard to case, otherwise than without
LABEL_ORDER = (
    "document_types:\n"
    "  a: {label: Banana, path: a}\n"
    "  b: {label: apple, path: b}\n"
    "block_types:\n"
    "  step: {abbreviation: st, label: Step}\n"
    "  claim: {abbreviation: cl, label: Claim}\n"
    "relations:\n"
    "  rel-x:\n"
    "    field: Bravo\n"
    "    meaning: X.\n"
    "    required: [a, b]\n"
    "    allowed:\n"
    "      - {from: [a, b], to: [a], to_block: step, required: true}\n"
    "      - {from: [a], to: [b], required: true}\n"
    "      - {from: [a], from_block: step, to: [b]}\n"
    "      - {from: [a], from_block: claim, to: [b]}\n"
    "      - {from_block: step, to: [b], max_outgoing: 2}\n"
    "  rel-y: {field: alpha, meaning: Y., required: [a]}\n"
)


def test_explain_sorts_rows_types_and_sentences_by_label_without_regard_to_case(tmp_path, run):
    root = configure(tmp_path, LABEL_ORDER)
    out = run(root, "explain", "rel-x").out
    assert out.split("with 'Bravo'.\n\n", 1)[1].split("\n\n- In the front matter")[0] == (
        "| source | target |\n|---|---|\n"
        "| apple | Step in Banana |\n"
        "| Banana | apple |\n"
        "| Banana | Step in Banana |\n"
        "| Claim in Banana | apple |\n"
        "| Step in Banana | apple |\n"
        "| Step in any document | apple |\n\n"
        "- Each document of these types needs at least one relationship 'Bravo': apple, Banana. "
        "It can stand in the front matter or in one of its blocks.\n"
        "- Each document of these types needs at least one relationship 'Bravo' for references "
        "from apple or Banana to Step in Banana: apple, Banana. It can stand in the front matter "
        "or in one of its blocks.\n"
        "- Each document of the type Banana needs at least one relationship 'Bravo' for "
        "references from Banana to apple. It can stand in the front matter or in one of its "
        "blocks.\n"
        "- At most 2 relationships 'Bravo' start at the same source for references from Step in "
        "any document to apple."
    )
    assert "- Required relations: 'alpha', 'Bravo'\n" in run(root, "explain", "a").out
