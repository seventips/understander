"""Ontology and team commands from files that understander.yml imports."""

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from tests.test_commands import help_text
from tests.test_links import symlink
from understander import commands, core
from understander.config import ConfigError, load

ONTOLOGY = "shared/ontology.yml"
COMMANDS = "shared/commands"
LOCAL = Path(".understander/local")


def split(project: Path, *, commands: bool = False) -> dict:
    """Move the ontology of understander.yml into ONTOLOGY and, with commands, the team commands
    into COMMANDS. Returns the data of the new understander.yml."""
    data = yaml.safe_load((project / "understander.yml").read_text(encoding="utf-8"))
    types = data.pop("document_types")
    ontology = {
        "iri": {"vocabulary": data["iri"].pop("vocabulary")},
        "document_types": {
            k: {x: v for x, v in t.items() if x != "path"} for k, t in types.items()
        },
        "block_types": data.pop("block_types"),
        "relations": data.pop("relations"),
    }
    write_yaml(project / ONTOLOGY, ontology)
    data["import"] = {"ontology": ONTOLOGY}
    data["paths"] = {k: t["path"] for k, t in types.items()}
    if commands:
        shutil.move(project / ".understander" / "commands", project / COMMANDS)
        data["import"]["commands"] = COMMANDS
    write_yaml(project / "understander.yml", data)
    return data


def write_yaml(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def imported(project, tmp_path) -> Path:
    """Copy of the demo project in the import mode, with the team commands imported."""
    root = tmp_path / "imported"
    shutil.copytree(project, root)
    split(root, commands=True)
    return root


def os_error(action: Callable[[], object]) -> OSError:
    """The error of the system that action raises; its text differs between macOS and Windows."""
    try:
        action()
    except OSError as e:
        return e
    raise AssertionError


def errors(project: Path) -> tuple[str, list[str]]:
    with pytest.raises(ConfigError) as info:
        load(project)
    return info.value.file, info.value.messages


def test_import_demo_project_same_graph_findings_and_explain_as_local(project, imported, run):
    """The same project with the ontology in understander.yml and imported."""
    for folder in (project, imported):
        assert run(folder, "read").code == 0
    assert (imported / LOCAL / "graph.ttl").read_bytes() == (
        project / LOCAL / "graph.ttl"
    ).read_bytes()
    local, other = run(project, "check", "--json"), run(imported, "check", "--json")
    assert (other.code, other.out) == (local.code, local.out)
    local, other = run(project, "explain", "--json"), run(imported, "explain", "--json")
    assert json.loads(other.out) == json.loads(local.out)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d["iri"].update(vocabulary="https://example.org/v#"),
            "iri.vocabulary cannot stand together with import.ontology.",
        ),
        (
            lambda d: d.update(document_types={}),
            "document_types cannot stand together with import.ontology.",
        ),
        (lambda d: d.update(block_types={}), "block_types cannot stand together"),
        (lambda d: d.update(relations={}), "relations cannot stand together"),
        (
            lambda d: d["paths"].update(unknown="x"),
            "paths: 'unknown' is not a document type in shared/ontology.yml.",
        ),
        (
            lambda d: d["paths"].update({"specification": "../x"}),
            "paths.specification: path '../x' must be relative to the project folder",
        ),
        (
            lambda d: d["import"].update(ontology="missing.yml"),
            "import.ontology: The file missing.yml does not exist.",
        ),
        (
            lambda d: d["import"].update(ontology="/etc/ontology.yml"),
            "import.ontology: path '/etc/ontology.yml' must be relative",
        ),
        (
            lambda d: d["import"].update(commands="../commands"),
            "import.commands: path '../commands' must be relative",
        ),
        (lambda d: d["import"].update(other="x"), "import: unknown key other."),
        (
            lambda d: d["paths"].update(specification=5),
            "paths: 'specification' must be text, is 5.",
        ),
        (
            lambda d: d["paths"].update(specification=None),
            "paths: 'specification' is missing.",
        ),
        (lambda d: d["paths"].update(specification=""), "paths: 'specification' is empty."),
    ],
)
def test_load_invalid_import_names_file_and_key(project, change, message):
    """understander.yml with an error in the import."""
    data = split(project)
    change(data)
    write_yaml(project / "understander.yml", data)
    file, messages = errors(project)
    assert file == "understander.yml"
    assert any(message in m for m in messages), messages


def test_load_ontology_folder_names_error_of_system(project):
    data = split(project)
    data["import"]["ontology"] = "shared"
    write_yaml(project / "understander.yml", data)
    error = os_error((project / "shared").read_bytes)
    assert errors(project) == (
        "understander.yml",
        [f"import.ontology: shared cannot be read: {error}"],
    )


def test_load_ontology_with_key_that_yaml_does_not_read_as_text_names_ontology_file(project):
    split(project)
    path = project / ONTOLOGY
    text = path.read_text(encoding="utf-8").replace(
        "document_types:\n", "document_types:\n  .nan: {label: Y}\n"
    )
    path.write_text(text, encoding="utf-8", newline="\n")
    line = text.splitlines().index("  .nan: {label: Y}") + 1
    assert errors(project) == (
        ONTOLOGY,
        [f"Line {line}: YAML does not read the key .nan as text. Put the key in quotes."],
    )


@pytest.mark.parametrize("values", [(5, "../x"), ("../x", 5)])
def test_load_invalid_paths_reports_each_entry(project, values):
    data = split(project)
    first, *_, last = data["paths"]
    data["paths"][first], data["paths"][last] = values
    write_yaml(project / "understander.yml", data)
    messages = {
        5: "paths: '{key}' must be text, is 5.",
        "../x": (
            "paths.{key}: path '../x' must be relative to the project folder and must not "
            "contain '..'."
        ),
    }
    assert errors(project) == (
        "understander.yml",
        [messages[values[0]].format(key=first), messages[values[1]].format(key=last)],
    )


def test_load_paths_without_import_ends_loading(project):
    data = yaml.safe_load((project / "understander.yml").read_text(encoding="utf-8"))
    data["paths"] = {}
    write_yaml(project / "understander.yml", data)
    assert errors(project) == ("understander.yml", ["paths requires import.ontology."])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda o: o["document_types"]["specification"].update(path="x"),
            "Document type 'specification': 'path' stands under paths in understander.yml.",
        ),
        (lambda o: o.update(language="de"), "shared/ontology.yml: unknown key language."),
        (lambda o: o["iri"].update(base="https://x/"), "iri: unknown key base."),
        (lambda o: o["iri"].pop("vocabulary"), "iri: 'vocabulary' is missing."),
        (
            lambda o: o["document_types"].update(decision={"label": "Decision"}),
            (
                "Document type 'decision': The block type 'decision' has the same key. Rename one "
                "of them, so that queries and rules can tell documents from blocks."
            ),
        ),
    ],
)
def test_load_invalid_ontology_file_names_the_file(project, change, message):
    """An error in the imported file is reported for that file."""
    split(project)
    ontology = yaml.safe_load((project / ONTOLOGY).read_text(encoding="utf-8"))
    change(ontology)
    write_yaml(project / ONTOLOGY, ontology)
    file, messages = errors(project)
    assert file == ONTOLOGY
    assert message in messages


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "iri: 'vocabulary' is missing."),
        (b"iri: [\n", "is not valid YAML"),
        (
            b"iri:\n  vocabulary: \xff\n",
            "is not saved as UTF-8. The first invalid byte is in line 2.",
        ),
        (b"x: " + b"[" * 500 + b"]" * 500, "shared/ontology.yml is nested too deeply."),
        (b"- a\n", "shared/ontology.yml: expected a mapping of keys to values."),
    ],
)
def test_load_broken_ontology_file_names_the_file(project, content, message):
    split(project)
    (project / ONTOLOGY).write_bytes(content)
    file, messages = errors(project)
    assert file == ONTOLOGY
    assert any(message in m for m in messages), messages


@pytest.mark.parametrize("variant", ["bom", "crlf", "unicode"])
def test_load_ontology_file_with_bom_crlf_or_unicode_reads_it(project, variant):
    split(project)
    path = project / ONTOLOGY
    if variant == "unicode":
        target = project / "gemeinsam" / "Ontologie für Anforderungen.yml"
        target.parent.mkdir()
        path.rename(target)
        data = yaml.safe_load((project / "understander.yml").read_text(encoding="utf-8"))
        data["import"]["ontology"] = "gemeinsam/Ontologie für Anforderungen.yml"
        write_yaml(project / "understander.yml", data)
    else:
        text = path.read_bytes()
        path.write_bytes(
            b"\xef\xbb\xbf" + text if variant == "bom" else text.replace(b"\n", b"\r\n")
        )
    config = load(project)
    assert len(config.document_types) == 7
    assert config.relation_by_field("exists because of").key == "derives-from"


def test_load_ontology_file_outside_project_ends_loading(project, tmp_path):
    """The imported file lies in the project folder like all files that understander reads."""
    split(project)
    outside = tmp_path / "outside.yml"
    shutil.move(project / ONTOLOGY, outside)
    symlink(project / ONTOLOGY, outside)
    file, [message] = errors(project)
    assert file == "understander.yml"
    assert message == (
        f"import.ontology: shared/ontology.yml leads to {os.path.realpath(outside)}, outside "
        "the project folder."
    )


def test_findings_on_types_and_relations_name_the_imported_file(imported, run):
    """The text of a finding names the file with the types and relations."""
    path = imported / "discovery/features/A11Y/note.md"
    path.write_text("---\ntype: risk\n---\n# Note\n", encoding="utf-8", newline="\n")
    feature = imported / "discovery/features/A11Y/FR-01.md"
    text = feature.read_text(encoding="utf-8")
    feature.write_text(
        text.replace("---\n", '---\nunknown field: "[[A11Y/SR-01]]"\n', 1), encoding="utf-8"
    )
    run(imported, "read")
    out = run(imported, "check").out
    assert "The type 'risk' is not a document type in shared/ontology.yml." in out
    assert "The field 'unknown field' is not a relation in shared/ontology.yml." in out
    result = run(imported, "visualize", "--type", "risk")
    assert result.err == "The type 'risk' is not a document type in shared/ontology.yml.\n"


def test_check_after_change_of_ontology_file_asks_for_read(imported, run):
    run(imported, "read")
    path = imported / ONTOLOGY
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")
    result = run(imported, "check")
    assert result.code == 2
    assert result.err == (
        "shared/ontology.yml changed since the last `read`. Run `understander read`.\n"
    )
    assert run(imported, "read").code == 0
    assert run(imported, "check").code == 0


def test_type_without_folder_reads_documents_with_type_in_folder_of_other_type(imported, run):
    data = yaml.safe_load((imported / "understander.yml").read_text(encoding="utf-8"))
    folder = data["paths"].pop("specification")
    write_yaml(imported / "understander.yml", data)
    # SPEC-04 names its type in the front matter and moves to the folder of another type
    shutil.move(imported / folder / "A11Y" / "SPEC-04.md", imported / "discovery/features/A11Y")
    config = load(imported)
    assert config.document_types["specification"].path is None
    assert folder not in config.read_paths()
    assert run(imported, "read").code == 0
    assert run(imported, "ask", "ASK { <A11Y/SPEC-04> a o:specification }").out == "true\n"
    assert run(imported, "ask", "ASK { <A11Y/SPEC-01> ?p ?o }").out == "false\n"
    result = run(imported, "explain", "--json")
    assert json.loads(result.out)["document_types"]["specification"]["path"] is None


def test_load_errors_in_understander_yml_come_before_the_imported_file(project):
    data = split(project)
    data["paths"]["specification"] = "../x"
    write_yaml(project / "understander.yml", data)
    (project / ONTOLOGY).write_bytes(b"iri: [\n")
    file, messages = errors(project)
    assert file == "understander.yml"
    assert messages == [
        (
            "paths.specification: path '../x' must be relative to the project folder and must "
            "not contain '..'."
        )
    ]


def test_help_lists_imported_and_own_commands(imported, run, capsys, monkeypatch):
    """Two commands with the same name give a warning with both paths, the others stay usable."""
    own = imported / ".understander" / "commands"
    own.mkdir()
    (own / "own-query.rq").write_text("# description: Own query\nASK {}\n", encoding="utf-8")
    shutil.copy(imported / COMMANDS / "open-acs.rq", own / "open-acs.rq")
    out, err = help_text(monkeypatch, capsys, imported, "--help")
    assert "own-query" in out
    assert "release-gaps" in out
    assert "open-acs" not in out
    assert err == (
        "Warning: shared/commands/open-acs.rq and .understander/commands/open-acs.rq give the "
        "same command open-acs. It is not available.\n"
    )
    assert run(imported, "read").code == 0
    assert run(imported, "own-query").out == "true\n"


def test_missing_imported_commands_folder_gives_warning(imported, run):
    shutil.rmtree(imported / COMMANDS)
    result = run(imported, "read")
    assert result.code == 0
    error = os_error(lambda: os.scandir(Path.cwd() / COMMANDS))
    assert result.err.splitlines()[0] == f"Warning: shared/commands cannot be read: {error}"


def test_broken_commands_in_own_and_imported_project_folder_give_warning_each(project):
    """import.commands: . reads the project folder itself, whose files have no folder in front."""
    data = yaml.safe_load((project / "understander.yml").read_text(encoding="utf-8"))
    data["import"] = {"commands": "."}
    write_yaml(project / "understander.yml", data)
    for folder in (project, project / ".understander" / "commands"):
        (folder / "Bad.rq").write_text("# description: Bad\nASK {}\n", encoding="utf-8")
    warnings = commands.load(project)[1]
    assert [w.split(" is not available as a command.")[0] for w in warnings] == [
        "Warning: .understander/commands/Bad.rq",
        "Warning: Bad.rq",
    ]


def test_import_checks_values_against_sections_in_understander_yml(imported, run):
    """Owners, namespaces and tags stay in understander.yml in the import mode."""
    path = imported / "discovery/features/A11Y/FR-02.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("owner: business", "owner: legal"), encoding="utf-8")
    run(imported, "read")
    assert "E-OWNER-UNKNOWN discovery/features/A11Y/FR-02.md:5" in run(imported, "check").out


def test_load_value_section_in_ontology_file_names_unknown_key(project):
    split(project)
    path = project / ONTOLOGY
    ontology = yaml.safe_load(path.read_text(encoding="utf-8"))
    ontology["tags"] = {"release-1": None}
    write_yaml(path, ontology)
    assert errors(project) == (ONTOLOGY, ["shared/ontology.yml: unknown key tags."])


@pytest.mark.parametrize("name", ["understander.yml", ONTOLOGY])
def test_read_records_bytes_parsed_before_source_changes(imported, run, monkeypatch, name):
    load_config = core.load_config

    def load_then_edit(project):
        config = load_config(project)
        with (project / name).open("ab") as source:
            source.write(b"\n# Updated\n")
        return config

    with monkeypatch.context() as patch:
        patch.setattr(core, "load_config", load_then_edit)
        assert run(imported, "read").code == 0
    result = run(imported, "check")
    assert result.code == 2
    assert f"{name} changed since" in result.err
