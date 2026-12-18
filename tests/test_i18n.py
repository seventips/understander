"""Texts in German and English."""

import json
import re
import string
from io import BytesIO
from pathlib import Path

import pytest
from babel.messages.extract import extract_from_dir
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

from tests.conftest import CASES_DIR, REPO, apply_changes, load_case
from understander import graph, i18n
from understander.cli import main
from understander.project import CONFIG_FILE, language

# The source in the repository. mutmut runs the tests on a copy whose functions contain all
# mutated texts, so the texts are read from here.
SRC = REPO / "src" / "understander"
CATALOGS = sorted(i18n.LOCALE_DIR.glob(f"*/LC_MESSAGES/{i18n.DOMAIN}.po"))
# Placeholders of argparse, such as %(prog)s, %s and %r
PERCENT_RE = re.compile(r"%(?:\(\w+\))?[sdr]")
LOCALE_VARIABLES = ("LANG", "LANGUAGE", "LC_ALL", "LC_MESSAGES")


def code_texts() -> set[str | tuple[str, str]]:
    """Texts marked with _(), ngettext and N_ in the code. A text with a number is a pair."""
    found = extract_from_dir(str(SRC), method_map=[("**.py", "python")])
    return {message for _file, _line, message, _comments, _context in found}


def placeholders(text: str) -> set[str]:
    """Placeholders such as {name}, {value!r} and %(prog)s."""
    braces = {
        "{" + name + ("!" + conversion if conversion else "") + "}"
        for _literal, name, _spec, conversion in string.Formatter().parse(text)
        if name is not None
    }
    return braces | set(PERCENT_RE.findall(text))


def catalog_language(path: Path) -> str:
    return path.parents[1].name


def set_language(project: Path, line: str) -> None:
    """Replace the line language: de of the demo project."""
    path = project / CONFIG_FILE
    text = path.read_text(encoding="utf-8")
    assert text.count("\nlanguage: de\n") == 1
    path.write_text(text.replace("\nlanguage: de\n", f"\n{line}\n"), encoding="utf-8", newline="\n")


def run_help(monkeypatch, capsys, folder: Path, *args: str) -> tuple[int, str, str]:
    """Run understander with arguments that argparse answers itself, such as --help."""
    monkeypatch.chdir(folder)
    with pytest.raises(SystemExit) as info:
        main(list(args))
    captured = capsys.readouterr()
    return int(str(info.value.code)), captured.out, captured.err


# Each catalog translates each text of the code, with the same placeholders


def test_catalogs_exist_for_each_language_except_english():
    assert [catalog_language(p) for p in CATALOGS] == ["de"]
    assert i18n.languages() == ["de", "en"]


@pytest.mark.parametrize("path", CATALOGS, ids=catalog_language)
def test_catalog_translates_each_text_of_the_code_with_same_placeholders(path):
    with path.open("rb") as f:
        catalog = read_po(f)
    problems = []
    for text in code_texts():
        message = catalog.get(text)
        if message is None:
            problems.append(f"missing: {text!r}")
            continue
        if message.fuzzy:
            problems.append(f"fuzzy: {text!r}")
        sources = (text,) if isinstance(text, str) else text
        expected = placeholders(sources[0])
        if any(placeholders(source) != expected for source in sources):
            problems.append(f"singular and plural differ in placeholders: {text!r}")
        forms = (message.string,) if isinstance(message.string, str) else message.string
        for form in forms:
            if not form:
                problems.append(f"not translated: {text!r}")
            elif placeholders(form) != expected:
                problems.append(f"other placeholders: {text!r} -> {form!r}")
    assert problems == []


@pytest.mark.parametrize("path", CATALOGS, ids=catalog_language)
def test_catalog_contains_only_texts_of_the_code(path):
    with path.open("rb") as f:
        catalog = read_po(f)
    keys = {t if isinstance(t, str) else t[0] for t in code_texts()}
    assert {m.id if isinstance(m.id, str) else m.id[0] for m in catalog if m.id} == keys


@pytest.mark.parametrize("path", CATALOGS, ids=catalog_language)
def test_compiled_catalog_matches_po_file(path):
    with path.open("rb") as f:
        catalog = read_po(f, locale=catalog_language(path))
    compiled = BytesIO()
    write_mo(compiled, catalog)
    assert path.with_suffix(".mo").read_bytes() == compiled.getvalue(), "Run make compile."


def test_placeholders_finds_braces_conversions_and_argparse_forms():
    assert placeholders("{where}: '{key}' is {value!r}, [[{link}]]") == {
        "{where}",
        "{key}",
        "{value!r}",
        "{link}",
    }
    assert placeholders("%(prog)s: error: %s %r") == {"%(prog)s", "%s", "%r"}


# With language: de, messages, findings, help texts and outputs are German, otherwise English


def test_read_with_language_de_prints_german_counts(german_project, run):
    result = run(german_project, "read")
    assert result.out.splitlines() == [
        "18 Dokumente, 48 Abschnitte, 32 Blöcke, 39 Beziehungen, 0 Links ohne Feldname",
        "Dokumente prüfen mit: `understander check`",
    ]
    assert run(german_project, "check").out == "Keine Befunde.\n"


@pytest.mark.parametrize("line", ["language: en", "", "language:"])
def test_read_with_language_en_or_without_language_prints_english(german_project, run, line):
    set_language(german_project, line)
    assert (
        run(german_project, "read").out.splitlines()[-1]
        == "Check the documents with: `understander check`"
    )


def test_check_with_language_de_prints_german_findings_with_english_codes_and_keys(
    german_project, run
):
    apply_changes(german_project, load_case(CASES_DIR / "06-max-incoming.yaml")["changes"])
    read = run(german_project, "read")
    assert read.out.splitlines()[-1] == "Dokumente prüfen mit: `understander check`"
    result = run(german_project, "check")
    message = "2 Beziehungen 'succeeds' zeigen auf A11Y/FR-03. Erlaubt ist höchstens 1."
    assert result.out.splitlines() == [
        f"E-REL-MAX discovery/features/A11Y/FR-04.md:11 {message}",
        f"E-REL-MAX discovery/features/A11Y/FR-06.md:9 {message}",
    ]
    findings = json.loads(run(german_project, "check", "--json").out)
    assert set(findings[0]) == {"code", "file", "line", "message", "severity"}
    assert findings[0]["message"] == message


def test_check_with_one_finding_uses_singular_in_german(german_project, run):
    apply_changes(german_project, load_case(CASES_DIR / "12-link-target-missing.yaml")["changes"])
    result = run(german_project, "read")
    assert result.out.splitlines()[-1] == (
        "1 Befund beim Lesen. `understander check` listet ihn mit den Verstößen gegen die Regeln."
    )
    assert "Linkziel [[" in run(german_project, "check").out


def test_check_with_language_de_warns_in_german_about_changed_documents(german_project, run):
    run(german_project, "read")
    path = german_project / "discovery/features/A11Y/FR-01.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nNeu.\n", encoding="utf-8")
    result = run(german_project, "check")
    assert result.err.splitlines() == [
        (
            "Warnung: Seit dem letzten `read` haben sich Dokumente geändert. Diese Antwort beruht "
            "auf dem letzten `read`. Zum Aktualisieren `understander read` ausführen."
        ),
        "  geändert: discovery/features/A11Y/FR-01.md",
    ]


def test_ask_with_language_de_prints_german_messages(german_project, run):
    run(german_project, "read")
    assert run(german_project, "ask", 'SELECT ?s WHERE { ?s ?p "x" }').out == "Keine Ergebnisse.\n"
    result = run(german_project, "ask", "--file", "fehlt.rq")
    assert result.err == "Die Abfragedatei fehlt.rq existiert nicht.\n"


# Each command in backticks, also in German


def test_check_before_first_read_names_read_in_backticks_in_german(german_project, run):
    result = run(german_project, "check")
    assert (result.code, result.err) == (
        2,
        "Es gibt noch keinen Graphen. Zuerst `understander read` ausführen.\n",
    )


def empty_base(project: Path) -> None:
    path = project / CONFIG_FILE
    text = path.read_text(encoding="utf-8")
    base = "  base: https://example.org/simulation/\n"
    assert text.count(base) == 1
    path.write_text(text.replace(base, "  base: ''\n"), encoding="utf-8", newline="\n")


def test_load_with_language_de_reports_config_errors_in_german(german_project, run):
    empty_base(german_project)
    result = run(german_project, "read")
    assert result.code == 2
    assert result.err == "understander.yml ist ungültig:\n  iri: 'base' ist leer.\n"


def test_help_with_language_de_is_german(german_project, monkeypatch, capsys):
    code, out, _err = run_help(monkeypatch, capsys, german_project, "--help")
    assert code == 0
    assert out.startswith("Aufruf: understander")
    assert "Liest die Markdown-Dokumente eines Teams" in out
    assert "Projekt einrichten:" in out
    assert "diese Hilfe anzeigen und beenden" in out
    code, out, _err = run_help(monkeypatch, capsys, german_project, "ask", "--help")
    assert "Positionsargumente:" in out
    assert "Optionen:" in out
    assert "Abfrage aus dieser Datei lesen" in out
    # The help of --timeout and --max-rows names the default values
    assert f"{graph.TIMEOUT})" in out
    assert f"{graph.MAX_ROWS})" in out


def test_argparse_errors_with_language_de_are_german(german_project, monkeypatch, capsys):
    code, _out, err = run_help(monkeypatch, capsys, german_project, "check", "--unbekannt")
    assert code == 2
    assert err.splitlines()[-1] == "understander: Fehler: unbekannte Argumente: --unbekannt"
    code, _out, err = run_help(monkeypatch, capsys, german_project, "ask")
    assert err.splitlines()[-1] == (
        "understander ask: Fehler: eines der Argumente ABFRAGE --file ist erforderlich"
    )


# The language setting of the computer changes no output


@pytest.mark.parametrize("fixture", ["project", "german_project"])
def test_output_is_the_same_with_lang_de_and_en(request, run, monkeypatch, capsys, fixture):
    folder = request.getfixturevalue(fixture)
    apply_changes(folder, load_case(CASES_DIR / "06-max-incoming.yaml")["changes"])
    outputs = []
    for value in ("de_DE.UTF-8", "en_US.UTF-8"):
        for name in LOCALE_VARIABLES:
            monkeypatch.setenv(name, value)
        read, check = run(folder, "read"), run(folder, "check")
        help_text = run_help(monkeypatch, capsys, folder, "check", "--unbekannt")
        outputs.append((read, check, help_text))
    assert outputs[0] == outputs[1]
    english = fixture == "project"
    assert ("relationships" in outputs[0][1].out) is english
    assert ("error:" in outputs[0][2][2]) is english


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("language: fr", "language: 'fr' is not a supported language. Supported are: de, en."),
        ("language: DE", "language: 'DE' is not a supported language. Supported are: de, en."),
        ("language: ''", "language: '' is not a supported language. Supported are: de, en."),
        ("language: 1", "understander.yml: 'language' must be text, is 1."),
        ("language: [de]", "understander.yml: 'language' must be text, is ['de']."),
    ],
)
def test_invalid_language_ends_with_2_and_english_message(german_project, run, line, message):
    set_language(german_project, line)
    result = run(german_project, "check")
    assert result.code == 2
    assert result.err == f"understander.yml is invalid:\n  {message}\n"


def test_invalid_language_writes_all_config_errors_in_english(german_project, run):
    set_language(german_project, "language: fr")
    empty_base(german_project)
    result = run(german_project, "read")
    assert result.code == 2
    assert result.err.splitlines() == [
        "understander.yml is invalid:",
        "  iri: 'base' is empty.",
        "  language: 'fr' is not a supported language. Supported are: de, en.",
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"language: de\niri: [\n", "understander.yml is not valid YAML"),
        (b"language: de\n# \xe4\n", "understander.yml is not saved as UTF-8"),
    ],
)
def test_config_without_readable_language_reports_in_english(tmp_path, run, content, message):
    (tmp_path / CONFIG_FILE).write_bytes(content)
    result = run(tmp_path, "read")
    assert result.code == 2
    assert result.err.splitlines()[1].startswith(f"  {message}")


# Language from understander.yml


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("language: de\n", "de"),
        ("language: en\n", "en"),
        ("iri: {}\n", "en"),
        ("language: fr\n", "en"),
        ("language: [de]\n", "en"),
        ("- language: de\n", "en"),
        ("", "en"),
    ],
)
def test_language_reads_supported_language_or_english(tmp_path, content, expected):
    (tmp_path / CONFIG_FILE).write_text(content, encoding="utf-8")
    assert language(tmp_path) == expected


def test_language_without_config_file_is_english(tmp_path):
    assert language(tmp_path) == "en"


@pytest.mark.parametrize(
    ("items", "joined"),
    [([], ("", "")), (["a"], ("a", "a")), (["a", "b"], ("a and b", "a or b"))],
)
def test_all_of_and_one_of_join_items_before_last_with_and_or_or(items, joined):
    i18n.activate("en")
    assert (i18n.all_of(items), i18n.one_of(items)) == joined
    assert i18n.all_of(["a", "b", "c"]) == "a, b and c"
