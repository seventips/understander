"""A document named by its ID or by the path of its file, --relation with the field name, and the
hints and messages for what a user typed."""

import json
import shutil

import pytest

from tests.conftest import TESTSUITE
from tests.test_mcp import call, texts
from understander import core, views
from understander.cli import main, parser

HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"
DECISION = "doc/decisions/Buy new washing machine"
LOG = "doc/logs/2026-03-14 Washing machine descaled"
DESCALE = "doc/instructions/Descale washing machine"
UNKNOWN_TAIL = (
    "Name a document with its ID or with the name of its file without .md, as in a link.\n"
)
LIST_TAIL = "`understander list` shows the IDs of all documents.\n"
NOT_SPARQL = (
    "`understander ask` answers queries in SPARQL. They start with SELECT, ASK, CONSTRUCT, "
    "DESCRIBE or PREFIX.\n"
    "These commands answer questions in words:\n"
    "  understander list --type TYPE      the documents of a document type\n"
    "  understander search WORD           the documents with a word\n"
    "  understander about ID              a document and its relationships\n"
    "  understander why ID                what a document goes back to\n"
    "  understander what-if ID            what a change to a document affects\n"
)


def copy_and_read(target, language="en"):
    shutil.copytree(HOUSEHOLD, target, ignore=shutil.ignore_patterns("local"))
    config = target / "understander.yml"
    text = config.read_text(encoding="utf-8")
    assert text.count("\nlanguage: en\n") == 1
    config.write_text(
        text.replace("\nlanguage: en\n", f"\nlanguage: {language}\n"),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(target)
        assert main(["read"]) == 0
    return target


@pytest.fixture(scope="module")
def household(tmp_path_factory):
    return copy_and_read(tmp_path_factory.mktemp("household") / "documentation")


@pytest.fixture(scope="module")
def german_household(tmp_path_factory):
    """Copy of the household with language: de, for the tests of German texts."""
    return copy_and_read(tmp_path_factory.mktemp("german_household") / "documentation", "de")


# A document by the name of its file


@pytest.mark.parametrize(
    "name",
    [
        "Buy new washing machine",
        "buy new washing machine",
        "decisions/Buy new washing machine.md",
        "Decisions/Buy New Washing Machine",
    ],
)
def test_about_with_name_of_file_shows_same_as_with_id(household, run, name):
    by_id = run(household, "about", DECISION)
    by_name = run(household, "about", name)
    assert (by_name.code, by_name.err) == (0, "")
    assert by_name.out == by_id.out


def test_about_with_title_ends_with_2_and_names_document_with_shortest_path(household, run):
    result = run(household, "about", "Washing machine descaled on 2026-03-14")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "No document has the ID or the name 'Washing machine descaled on 2026-03-14'.\n"
        + UNKNOWN_TAIL
        + "Name the document with this title like this:\n"
        '  understander about "2026-03-14 Washing machine descaled"\n' + LIST_TAIL
    )


def test_about_with_unknown_name_ends_with_2_without_title_lines(household, run):
    result = run(household, "about", "Kühlschrank abtauen")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "No document has the ID or the name 'Kühlschrank abtauen'.\n" + UNKNOWN_TAIL + LIST_TAIL
    )


def test_about_with_name_of_two_files_ends_with_2_and_names_each_with_folder(tmp_path, run):
    project = copy_and_read(tmp_path / "documentation")
    note = project / "notes" / "Clean lint filter.md"
    note.write_text("# Lint filter\n\nThe filter is at the bottom right.\n", encoding="utf-8")
    run(project, "read")
    result = run(project, "about", "Clean lint filter")
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "The name 'Clean lint filter' matches 2 documents:\n"
        '  understander about "instructions/Clean lint filter"\n'
        '  understander about "notes/Clean lint filter"\n'
    )
    assert run(project, "about", "notes/Clean lint filter").code == 0


def test_name_with_fragment_names_the_block(household, run):
    by_id = run(household, "why", f"{DECISION}#reason-1")
    by_name = run(household, "why", "Buy new washing machine#reason-1")
    assert (by_name.code, by_name.err) == (0, "")
    assert by_name.out == by_id.out


def test_name_with_unknown_fragment_ends_with_2_and_names_document(household, run):
    result = run(household, "why", "Buy new washing machine#reason-9")
    assert (result.code, result.out) == (2, "")
    # The message names the document by its name
    assert result.err == (
        "Buy new washing machine has no section and no block with the ID 'reason-9'.\n"
    )


# The trees of the sections and blocks of a document, and the output without a step


def test_why_of_decision_shows_trees_of_its_blocks(household, run):
    result = run(household, "why", "Buy new washing machine")
    assert (result.code, result.err) == (0, "")
    # The decision has no step of its own: the sentence without the call of about stands below
    # its name, and the trees of its blocks follow
    assert result.out.split("\n\n")[0] == (
        "Buy new washing machine\nThe document refers to nothing with 'based on'."
    )
    data = json.loads(run(household, "why", DECISION, "--json").out)
    assert data["steps"] == []
    assert [part["id"] for part in data["parts"]] == [
        f"{DECISION}#reason-1",
        f"{DECISION}#reason-2",
    ]
    block = run(household, "why", "Buy new washing machine#reason-1").out
    assert block.split("\n\n") == [block]
    assert block == result.out.split("\n\n")[1] + "\n"


def test_document_without_own_step_has_no_sentence_with_tag(tmp_path, run):
    # With --tag a relationship can lead to a node without the tag
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {claim: {abbreviation: clm, label: Claim}}\n"
        "relations: {derives-from: {field: needs}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text(
        "---\ntags: [t]\n---\n# A\n\n- Claim (needs:: [[b]]) ^clm-1\n", encoding="utf-8"
    )
    (tmp_path / "notes" / "b.md").write_text("---\ntags: [t]\n---\n# B\n", encoding="utf-8")
    run(tmp_path, "read")
    assert run(tmp_path, "why", "a").out.splitlines()[:2] == [
        "a",
        "The document refers to nothing with 'needs'.",
    ]
    assert run(tmp_path, "why", "a", "--tag", "t").out == ("a\n\na#clm-1\n└─ a#clm-1 'needs' b\n")


def test_why_tool_of_decision_gives_sentence_before_result(household):
    result = call(household, "why", {"id": "Buy new washing machine"})
    sentence, data = texts(result)
    assert sentence == "The document refers to nothing with 'based on'."
    assert len(json.loads(data)["parts"]) == 2
    # A block with steps gets no sentence
    assert len(texts(call(household, "why", {"id": "Buy new washing machine#reason-1"}))) == 1


def test_what_if_of_log_shows_tree_of_its_block(household, run):
    # The log has no step of its own, so the sentence stands below its name
    assert run(household, "what-if", "2026-03-14 Washing machine descaled").out == (
        "2026-03-14 Washing machine descaled\n"
        "Nothing refers to the document with 'based on', 'informed by', 'contradicts' or "
        "'speaks for'.\n"
        "\n"
        "2026-03-14 Washing machine descaled#observation-2\n"
        "└─ Buy new washing machine#reason-1 'based on' "
        "2026-03-14 Washing machine descaled#observation-2\n"
    )


def test_why_without_step_names_followed_relations_and_call_of_about(household, run):
    result = run(household, "why", "Clean lint filter")
    assert (result.code, result.err) == (0, "")
    assert result.out == (
        "Clean lint filter\n"
        "The document refers to nothing with 'based on'.\n"
        "All relationships:\n"
        '  understander about "Clean lint filter"\n'
    )
    data = json.loads(run(household, "why", "Clean lint filter", "--json").out)
    assert (data["steps"], data["parts"]) == ([], [])
    assert data["followed"] == [{"relation": "derives-from", "field": "based on"}]


def test_why_without_step_and_with_tag_has_no_sentence(household, run):
    result = run(household, "why", "Clean lint filter", "--tag", "x")
    assert (result.code, result.out) == (0, "Clean lint filter\n")


@pytest.mark.parametrize("node", ["doc/notes/a", "doc/notes/a#goal"])
def test_why_without_followed_relation_names_their_keys(tmp_path, run, node):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("# A\n\n## Goal\n", encoding="utf-8")
    run(tmp_path, "read")
    lines = run(tmp_path, "why", node).out.splitlines()
    assert lines[1] == (
        "understander.yml has none of the relations that `why` follows: derives-from, resolves "
        "and quotes."
    )
    lines = run(tmp_path, "what-if", node).out.splitlines()
    assert lines[1] == (
        "understander.yml has none of the relations that `what-if` follows: derives-from, "
        "resolves, constrained-by, informed-by, conflicts-with, quotes, supports and opposes."
    )


def test_what_if_tool_without_step_gives_only_sentence_before_result(household):
    result = call(household, "what-if", {"id": "Clean lint filter"})
    assert not result.is_error
    sentence, data = texts(result)
    assert sentence.startswith("Nothing refers to the document with 'based on', 'informed by', ")
    assert "understander about" not in sentence
    assert json.loads(data)["steps"] == []


def test_visualize_why_of_decision_draws_trees_of_its_blocks_without_hint(household, run):
    result = run(household, "visualize", "--why", DECISION, "--json")
    assert (result.code, result.err) == (0, "")
    documents = json.loads(result.out)["documents"]
    assert {DECISION, LOG, "doc/logs/2026-09-20 Washing machine descaled"} <= set(documents)


@pytest.mark.parametrize(
    ("value", "word"),
    [
        ("A11Y/SR-01", "A11Y/SR-01"),
        ("--format=dot", "--format=dot"),
        ("x@y", "x@y"),
        ("a,b", "a,b"),
        # zsh with extendedglob reads # as a pattern, bash at the start as a comment
        ("A11Y/SR-01#ac-1", '"A11Y/SR-01#ac-1"'),
        # PowerShell reads @ at the start as a variable, zsh = at the start as a program
        ("@team", '"@team"'),
        ("=x", '"=x"'),
        (",x", '",x"'),
        ("New washing machine", '"New washing machine"'),
        ("it's here", '"it\'s here"'),
        # bash, zsh and PowerShell run a command in $( ) and ` ` inside double quotation marks
        ("$(id)", "'$(id)'"),
        ("`id`", "'`id`'"),
        ('a"b', "'a\"b'"),
        ("C:\\x\\", "'C:\\x\\'"),
        ("Hi!", "'Hi!'"),
        # PowerShell ends a word at typographic quotation marks too
        ("\u201equote\u201c $(id)", "'\u201equote\u201c $(id)'"),
        ("it's $(id)", "'it'\"'\"'s $(id)'"),
        ("it\u2019s $(id)", "'it'\"\u2019\"'s $(id)'"),
    ],
)
def test_word_of_call_in_hint_is_quoted_so_that_pasting_it_runs_nothing(value, word):
    assert core.quoted(value) == word


# path without a way and relationships in blocks


def test_path_over_documents_names_way(household, run):
    result = run(household, "path", "2026-03-14 Washing machine descaled", "Clean lint filter")
    assert (result.code, result.err) == (0, "")
    assert result.out == (
        "2026-03-14 Washing machine descaled 'performed per' Descale washing machine "
        "'prerequisite' Clean lint filter\n"
    )


# Without a path, the call of about that shows the other end


@pytest.mark.parametrize(
    ("ends", "reached", "call"),
    [
        (
            ("Descale washing machine", "Buy new washing machine"),
            "Buy new washing machine#reason-1 with depth 2",
            'understander about "Descale washing machine" --depth 2',
        ),
        # The trees of about from the decision end at the observations, so the search goes on
        # from the other end
        (
            ("Buy new washing machine", "Clean lint filter"),
            "Buy new washing machine#reason-1 with depth 3",
            'understander about "Clean lint filter" --depth 3',
        ),
        (
            ("2026-03-14 Washing machine descaled", "Buy new washing machine"),
            "Buy new washing machine#reason-1 with depth 1",
            'understander about "2026-03-14 Washing machine descaled"',
        ),
        # A block as end counts only by itself
        (
            (f"{DECISION}#reason-1", "Clean lint filter"),
            "Buy new washing machine#reason-1 with depth 3",
            'understander about "Clean lint filter" --depth 3',
        ),
    ],
)
def test_path_without_way_names_call_of_about_that_shows_other_end(
    household, run, ends, reached, call
):
    result = run(household, "path", *ends)
    assert (result.code, result.out) == (0, "No results.\n")
    assert result.err == (
        "\n`about` also follows the relationships of sections and blocks and shows "
        f"{reached}:\n  {call}\n"
    )
    assert run(household, "path", *ends, "--json").out == "[]\n"


def test_path_without_connection_names_call_of_all_relationships_and_stops_early(
    household, run, monkeypatch
):
    built = []
    about = views.about

    def counted(*args, **kwargs):
        built.append(args[2].depth)
        return about(*args, **kwargs)

    monkeypatch.setattr(views, "about", counted)
    result = run(household, "path", "Tip from the plumber", "Clean lint filter")
    assert (result.code, result.out) == (0, "No results.\n")
    assert result.err == '\nAll relationships:\n  understander about "Tip from the plumber"\n'
    # The search in each direction ends once no tree is cut off, long before --depth 20
    assert built.count(1) == 2
    assert len(built) < 2 * 20


def test_path_without_way_gives_tags_to_call_of_about(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {claim: {abbreviation: clm, label: Claim}}\n"
        "relations: {derives-from: {field: needs}}\n",
        encoding="utf-8",
    )
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text(
        "---\ntags: [t, u]\n---\n# A\n\n- Claim (needs:: [[b]]) ^clm-1\n", encoding="utf-8"
    )
    (tmp_path / "notes" / "b.md").write_text("---\ntags: [t]\n---\n# B\n", encoding="utf-8")
    run(tmp_path, "read")
    result = run(tmp_path, "path", "a", "b", "--tag", "t", "--tag", "x")
    assert result.err == (
        "\n`about` also follows the relationships of sections and blocks and shows b with depth "
        "1:\n  understander about a --tag t,x\n"
    )


def test_path_tool_without_way_gives_call_of_about_before_result(household):
    result = call(household, "path", {"from": "Descale washing machine", "to": DECISION})
    assert not result.is_error
    assert texts(result) == [
        (
            'about with id "Descale washing machine" and depth 2 shows Buy new washing '
            "machine#reason-1, because about also follows the relationships of sections and blocks."
        ),
        "[]\n",
    ]
    # Without a line to the other end, the note names the call of all relationships
    found = call(household, "path", {"from": "Tip from the plumber", "to": "Clean lint filter"})
    assert texts(found) == [
        'about with id "Tip from the plumber" shows all relationships.',
        "[]\n",
    ]


# A relation by its field name; tests/test_connections.py checks about


def test_explain_with_field_name_shows_same_as_with_key(household, run):
    by_field = run(household, "explain", "prerequisite")
    assert (by_field.code, by_field.err) == (0, "")
    assert by_field.out == run(household, "explain", "requires").out


# ask with a text that is no SPARQL


# A single word that ends the text is no query either
@pytest.mark.parametrize("text", ["Which decisions are there?", "Decisions"])
def test_ask_with_question_in_words_ends_with_2_and_names_commands(household, run, text):
    result = run(household, "ask", text)
    assert (result.code, result.out, result.err) == (2, "", NOT_SPARQL)


def test_ask_file_with_question_in_words_ends_with_2_and_names_commands(household, run):
    (household / "question.txt").write_text("\n  Which decisions are there?\n", encoding="utf-8")
    result = run(household, "ask", "--file", "question.txt")
    assert (result.code, result.out, result.err) == (2, "", NOT_SPARQL)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT ?x WHERE {",
        "# Decisions\nPREFIX x: <https://e.org/>\nSELECT ?x WHERE {",
        "  select ?x where {",
    ],
)
def test_ask_with_invalid_sparql_names_position_of_error(household, german_household, run, query):
    result = run(household, "ask", query)
    assert result.code == 2
    assert result.err.startswith("The query contains an error at or before line ")
    assert result.err.endswith(". With --verbose, `ask` shows the message of the SPARQL parser.\n")
    verbose = run(household, "ask", "--verbose", query).err.splitlines()
    assert verbose[1].startswith("Message of the SPARQL parser: error at ")
    # The message of pyoxigraph stays English in German
    verbose = run(german_household, "ask", "--verbose", query).err.splitlines()
    assert verbose[1].startswith("Meldung des SPARQL-Parsers: error at ")


def test_ask_sparql_tool_with_question_in_words_is_error_result(household):
    result = call(household, "ask_sparql", {"query": "Which decisions are there?"})
    assert result.is_error
    assert texts(result) == [NOT_SPARQL.rstrip("\n")]


# Team commands and the MCP server: names and field names in arguments


def test_team_command_with_name_of_file_gives_same_as_with_id(household, run):
    by_name = run(household, "logs-for", "Descale washing machine")
    by_id = run(household, "logs-for", DESCALE)
    assert (by_name.code, by_name.err) == (0, "")
    assert by_name.out == by_id.out != "No results.\n"


@pytest.mark.parametrize(
    ("tool", "by_name", "by_id"),
    [
        ("about", {"id": "Buy new washing machine"}, {"id": DECISION}),
        (
            "about",
            {"id": "2026-03-14 Washing machine descaled", "relation": ["based on"]},
            {"id": LOG, "relation": ["derives-from"]},
        ),
        ("explain", {"key": "prerequisite"}, {"key": "requires"}),
        ("logs-for", {"instruction": "Descale washing machine"}, {"instruction": DESCALE}),
    ],
)
def test_tool_with_name_or_field_name_gives_same_as_with_id_or_key(household, tool, by_name, by_id):
    named = call(household, tool, by_name)
    assert not named.is_error
    assert texts(named) == texts(call(household, tool, by_id))


# The help in German


def help_text(monkeypatch, capsys, folder, *args: str, columns: int = 100) -> str:
    monkeypatch.chdir(folder)
    monkeypatch.setenv("COLUMNS", str(columns))
    with pytest.raises(SystemExit) as info:
        main([*args, "--help"])
    assert info.value.code == 0
    return capsys.readouterr().out


NODE_HELP = (
    "Kennung eines Dokuments, wie sie `understander list` zeigt, oder der Name seiner Datei wie in "
    "einem Link; für einen Abschnitt oder Block dahinter # und dessen ID, für einen Block auch #^ "
    "wie in einem Link"
)


# The positional arguments of each command that names a document and their description
DOCUMENT_ARGUMENTS = {
    "about": ("KENNUNG", NODE_HELP + "; oder der Anfang von Kennungen, gefolgt von *"),
    "why": ("KENNUNG", NODE_HELP),
    "what-if": ("KENNUNG", NODE_HELP),
    "path": ("VON NACH", NODE_HELP),
    "visualize": ("KENNUNG", NODE_HELP.partition(";")[0] + "; zeichnet sein Umfeld wie `about`"),
}


@pytest.mark.parametrize("command", DOCUMENT_ARGUMENTS)
def test_help_names_document_kennung_with_same_description(
    monkeypatch, capsys, german_household, command
):
    names, text = DOCUMENT_ARGUMENTS[command]
    output = help_text(monkeypatch, capsys, german_household, command)
    # Each positional argument stands at the start of a line of its own
    for name in names.split():
        assert f"\n  {name} " in output
    assert " ".join(text.split()) in " ".join(output.split())
    assert "Kurzform" not in output


@pytest.mark.parametrize("command", ["list", "search", "visualize"])
def test_help_of_namespace_names_namespace(monkeypatch, capsys, german_household, command):
    output = help_text(monkeypatch, capsys, german_household, command)
    assert "--namespace NAMESPACE" in output
    assert "deren Kennung mit NAMESPACE/ beginnt" in " ".join(output.split())


@pytest.mark.parametrize("command", ["about", "visualize"])
def test_help_of_relation_names_field_name(monkeypatch, capsys, german_household, command):
    output = " ".join(help_text(monkeypatch, capsys, german_household, command).split())
    assert "--relation RELATION" in output
    assert "den Feldnamen angeben, wie er in den Dokumenten steht" in output


def test_help_of_status_explains_each_topic_below_the_option(monkeypatch, capsys, german_household):
    # A narrow terminal, so that a line of a topic would wrap below its meaning
    output = help_text(monkeypatch, capsys, german_household, "status", columns=70)
    lines = output.splitlines()
    start = lines.index("  --show THEMA [THEMA ...]")
    indent = " " * 24
    assert lines[start + 1 : start + 10] == [
        indent + "diese Themen nach der Zusammenfassung",
        indent + "zeigen; durch Leerzeichen oder Komma",
        indent + "getrennt oder wiederholt:",
        indent + "  conflicts  Konflikte mit ihrem Zustand",
        indent + "  replaced   ersetzte Dokumente mit ihren",
        indent + "             Nachfolgern",
        indent + "  cycles     Zyklen aus der Relation",
        indent + "             derives-from",
        "  --tag TAG             nur, was ein Dokument mit diesem Tag",
    ]


def test_help_of_visualize_explains_each_format(monkeypatch, capsys, german_household):
    output = " ".join(help_text(monkeypatch, capsys, german_household, "visualize").split())
    assert (
        "--format FORMAT mermaid für Mermaid, markdown für Mermaid in einem Markdown-Codeblock, "
        "dot für Graphviz (Standard: mermaid)"
    ) in output
    assert "nur Dokumente dieses Dokumenttyps" in output


# The description of each command in the German help
DESCRIPTIONS = {
    "read": (
        "Alle Dokumente lesen und den Stand speichern, aus dem die übrigen Befehle antworten. "
        "Nach jeder Änderung an den Dokumenten oder an understander.yml ausführen."
    ),
    "check": (
        "Fehler in den Dokumenten auflisten: Angaben, die understander nicht lesen kann, und "
        "Verstöße gegen die Regeln aus understander.yml, dazu die eingeschalteten Warnungen. "
        "Endet mit Exit-Code 1, wenn es Befunde gibt. Konflikte, ersetzte Dokumente und Zyklen "
        "zeigt `status`."
    ),
    "status": (
        "Konflikte, ersetzte Dokumente und Zyklen zeigen, die sich aus den reservierten "
        "Relationen ergeben. Ohne --show eine Zusammenfassung mit Zahlen, mit --show die "
        "Dokumente je Thema. Fehler in den Dokumenten zeigt `check`."
    ),
    "about": (
        "Ein Dokument, einen Abschnitt oder Block mit seinen Angaben und allen Beziehungen in "
        "beide Richtungen zeigen. Jede Zeile ist eine Beziehung, wie sie in einem Dokument steht. "
        "Mit --depth folgt jede Richtung den Beziehungen über mehrere Schritte, bei jedem "
        "Dokument auch denen seiner Abschnitte und Blöcke, bei einem Abschnitt oder Block nur "
        "dessen eigenen. Ein Link ohne Feldnamen ist eine Erwähnung und steht unter „erwähnt“ "
        "oder „erwähnt in“. Bei einem einzelnen Abschnitt oder Block zeigt "
        "`about` auch seine Überschrift oder seinen Blocktyp und Text. Mit * am Ende jedes "
        "Dokument, dessen Kennung mit dem Text davor beginnt."
    ),
    "why": (
        "Zeigen, worauf ein Dokument, Abschnitt oder Block zurückgeht. `why` folgt nur den "
        "reservierten Relationen derives-from ('based on'), resolves und quotes, weil "
        "understander nur deren Bedeutung auswertet. Die Bedeutung einer nicht reservierten "
        "Relation ist ein Text für den Leser. Feldname und Bedeutung jeder Relation des Projekts "
        "zeigt `understander explain --relations`. Fehlt ein Verweis in den Dokumenten, fehlt er "
        "in der Antwort. Alle Beziehungen zeigt `understander about`."
    ),
    "what-if": (
        "Zeigen, was betroffen ist, wenn sich ein Dokument, Abschnitt oder Block ändert. "
        "`what-if` folgt nur den reservierten Relationen derives-from ('based on'), resolves, "
        "constrained-by, informed-by ('informed by'), conflicts-with ('contradicts'), "
        "quotes, supports ('speaks for') und opposes, weil understander nur deren Bedeutung "
        "auswertet. Die Bedeutung einer nicht reservierten Relation ist ein Text für den Leser. "
        "Die erste Ebene ist direkt betroffen, jede weitere nur, wenn sich der Eintrag darüber "
        "ändert. Feldname und Bedeutung jeder Relation des Projekts zeigt `understander explain "
        "--relations`. Fehlt ein Verweis in den Dokumenten, fehlt er in der Antwort. Alle "
        "Beziehungen zeigt `understander about`."
    ),
    "path": (
        "Die Wege zwischen zwei Dokumenten, Abschnitten oder Blöcken über die Verweise aller "
        "Relationen auflisten. Zuerst sucht `path` die Wege, auf denen sich eine Änderung an "
        "VON bis NACH auswirkt, wie bei `what-if`. Gibt es keinen, sucht `path` die Wege, auf "
        "denen VON auf NACH zurückgeht, wie bei `why`. Jeder Verweis steht so, wie er im "
        "Dokument geschrieben ist, die kürzesten Wege zuerst. Ein Weg wechselt nicht zwischen "
        "einem Dokument und seinen Abschnitten und Blöcken, weil ein Verweis im Front-Matter am "
        "Dokument beginnt und ein Verweis im Text am kleinsten Block mit ID, der ihn enthält. "
        "Findet `path` keinen Weg, nennt es einen Aufruf von `about`, weil `about` auch den "
        "Beziehungen der Abschnitte und Blöcke folgt."
    ),
}


@pytest.mark.parametrize("command", DESCRIPTIONS)
def test_help_of_command_in_german_has_its_description(
    monkeypatch, capsys, german_household, command
):
    # A wide terminal, so that argparse does not break a line at a hyphen
    output = help_text(monkeypatch, capsys, german_household, command, columns=1000)
    assert DESCRIPTIONS[command] in " ".join(output.split())


# The help wraps lines only at spaces and keeps a text in quotation marks or
# backticks on one line; at 12, 26, 29 and 55 columns, a wrap at each space splits
# both texts in quotation marks or backticks
@pytest.mark.parametrize("columns", [12, 26, 29, 30, 47, 55, 60, 75, 80, 100, 110, 140])
def test_help_keeps_key_field_name_and_call_on_one_line_at_each_width(
    monkeypatch, capsys, german_household, columns
):
    output = help_text(monkeypatch, capsys, german_household, "what-if", columns=columns)
    lines = output.splitlines()
    for text in ("conflicts-with", "('informed by')", "`understander explain --relations`"):
        assert any(text in line for line in lines), text
    # Each line breaks at a space, also in the list of the commands
    words = set(output.split())
    overview = help_text(monkeypatch, capsys, german_household, columns=columns)
    assert all(not word.endswith("-") or word == "-" for word in words | set(overview.split()))


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        (
            "see `understander explain --relations` now",
            ["see", "`understander explain --relations`", "now"],
        ),
        ("see „erwähnt in“ here", ["see", "„erwähnt in“", "here"]),
        (
            "the users' list and the projects' list",
            ["the users'", "list and the", "projects'", "list"],
        ),
    ],
    ids=["longer-than-line", "german-quotation-marks", "apostrophes"],
)
def test_wrapped_text_in_quotation_marks_stays_whole_with_ordinary_spaces(text, lines):
    assert parser.wrapped(text, 12) == lines


@pytest.mark.parametrize("config", [None, "iri: [\n"], ids=["missing", "invalid"])
def test_help_of_why_without_readable_config_names_only_keys(monkeypatch, capsys, tmp_path, config):
    if config is not None:
        (tmp_path / "understander.yml").write_text(config, encoding="utf-8")
    output = " ".join(help_text(monkeypatch, capsys, tmp_path, "why", columns=1000).split())
    assert "reserved relations derives-from, resolves and quotes, because" in output


@pytest.fixture(scope="module")
def deep(tmp_path_factory):
    """Files named x two folders below notes, a document with the ID b/x that takes this ending,
    and a file c whose endings c and notes/c are IDs of other documents."""
    root = tmp_path_factory.mktemp("deep")
    (root / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types: {note: {label: Note, path: notes}}\n"
        "block_types: {claim: {abbreviation: p, label: Point}}\n"
        "relations:\n"
        "  refers-to: {field: refers to, meaning: Mentions it.}\n",
        encoding="utf-8",
    )
    files = {
        "p/a/x": "# Twin\n",
        "z/a/x": "# Twin\n",
        "q/b/x": "# Q\n",
        "s/c/x": "# S\n\n- Point (refers to:: [[xx]]) ^p-1\n",
        "other": "---\nid: b/x\ntags: [shared]\n---\n# Other\n",
        "c": "# C\n",
        "d": "---\nid: c\n---\n# D\n",
        "e": "---\nid: notes/c\n---\n# E\n",
    }
    for name, text in files.items():
        path = root / "notes" / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(root)
        assert main(["read"]) == 0
    return root


def test_document_without_id_has_shortest_ending_of_path_that_no_id_takes_as_name(deep, run):
    lines = run(deep, "list").out.splitlines()
    assert [line.split(" | ")[0].removeprefix("| ") for line in lines[2:]] == [
        "b/x",
        "c",
        "c/x",
        "doc/notes/c",
        "notes/c",
        "p/a/x",
        "q/b/x",
        "z/a/x",
    ]


def test_name_of_several_documents_suggests_shortest_ending_that_no_id_takes(deep, run):
    result = run(deep, "about", "x")
    assert (result.code, result.err) == (
        2,
        (
            "The name 'x' matches 4 documents:\n"
            "  understander about c/x\n"
            "  understander about p/a/x\n"
            "  understander about q/b/x\n"
            "  understander about z/a/x\n"
        ),
    )
    # understander-mcp names the documents without the call
    assert texts(call(deep, "about", {"id": "x"})) == [
        "The name 'x' matches 4 documents:\n  c/x\n  p/a/x\n  q/b/x\n  z/a/x"
    ]


def test_link_to_similar_name_of_several_files_suggests_shortest_ending_of_each(deep, run):
    assert run(deep, "check").out.splitlines() == [
        (
            "E-LINK-TARGET notes/s/c/x.md:3 Link target [[xx]]: no file found. "
            "Similar names: p/a/x, b/x, c/x"
        )
    ]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (
            "Twin",
            UNKNOWN_TAIL.join(
                [
                    "No document has the ID or the name 'Twin'.\n",
                    "Name the documents with this title like this:\n"
                    "  understander about p/a/x\n"
                    "  understander about z/a/x\n" + LIST_TAIL,
                ]
            ),
        ),
        ("shared", f"No document has the ID or the name 'shared'.\n{UNKNOWN_TAIL}{LIST_TAIL}"),
        (
            "nosuch#^b",
            f"No document has the ID or the name 'nosuch#^b'.\n{UNKNOWN_TAIL}{LIST_TAIL}",
        ),
        ("b/x#nosuch", "b/x has no section and no block with the ID 'nosuch'.\n"),
        ("doc/notes/c#nosuch", "doc/notes/c has no section and no block with the ID 'nosuch'.\n"),
    ],
    ids=["two-titled", "tag-no-title", "unknown-before-block", "part-of-id", "part-all-taken"],
)
def test_about_unknown_name_or_part_names_documents_by_title_and_name(deep, run, value, message):
    result = run(deep, "about", value)
    assert (result.code, result.err) == (2, message)


@pytest.mark.parametrize(
    ("args", "call_of"),
    [
        (["visualize", "--why=x"], "understander visualize --why={}"),
        (["about", "--depth", "1", "x"], "understander about --depth 1 {}"),
    ],
    ids=["option-with-equals", "option-before-value"],
)
def test_suggested_calls_replace_only_the_value_in_the_call(deep, run, args, call_of):
    lines = run(deep, *args).err.splitlines()
    assert lines[1:] == ["  " + call_of.format(n) for n in ("c/x", "p/a/x", "q/b/x", "z/a/x")]


@pytest.mark.parametrize(
    ("depth", "hint"),
    [
        (
            "3",
            (
                "`about` also follows the relationships of sections and blocks and shows Buy new "
                "washing machine#reason-1 with depth 3:\n"
                '  understander about "Clean lint filter" --depth 3'
            ),
        ),
        ("2", 'All relationships:\n  understander about "Buy new washing machine#reason-1"'),
    ],
)
def test_path_hint_searches_up_to_depth_of_path(household, run, depth, hint):
    result = run(household, "path", f"{DECISION}#reason-1", "Clean lint filter", "--depth", depth)
    assert (result.code, result.out, result.err) == (0, "No results.\n", f"\n{hint}\n")
