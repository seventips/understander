"""Every example under testsuite/examples/ can be read, checked and queried.

testsuite/examples/requirements has expected results, which other modules compare. For the
household, the tests here compare the results that its README lists.
"""

import json
import shutil
from pathlib import Path
from urllib.parse import unquote

import pytest

from tests.conftest import EXAMPLES
from understander import cache, graph, views
from understander.config import load

COMMANDS = [
    (example, path)
    for example in EXAMPLES
    for path in sorted((example / "documentation" / ".understander" / "commands").glob("*.rq"))
]


def copy_example(example: Path, tmp_path: Path) -> Path:
    """Copy of documentation/ of an example without .understander/local."""
    root = tmp_path / "documentation"
    shutil.copytree(example / "documentation", root, ignore=shutil.ignore_patterns("local"))
    return root


def test_examples_include_household_and_requirements():
    assert {"household", "requirements"} <= {example.name for example in EXAMPLES}


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda path: path.name)
def test_read_and_check_on_example_report_no_findings(example, tmp_path, run):
    project = copy_example(example, tmp_path)
    assert run(project, "read").code == 0
    result = run(project, "check", "--json")
    assert (result.code, json.loads(result.out), result.err) == (0, [], "")


# Arguments of the team commands with parameters: the short form of a matching document or a tag
ARGUMENTS = {
    ("requirements", "in-conflict"): ["A11Y/NFR-01"],
    ("requirements", "release-gaps"): ["release-1"],
    ("household", "logs-for"): ["doc/instructions/Descale washing machine"],
}


@pytest.mark.parametrize(
    ("example", "command"),
    COMMANDS,
    ids=[f"{example.name}-{command.stem}" for example, command in COMMANDS],
)
def test_team_command_of_example_ends_with_0(example, command, tmp_path, run):
    project = copy_example(example, tmp_path)
    run(project, "read")
    arguments = ARGUMENTS.get((example.name, command.stem), [])
    params = command.read_text(encoding="utf-8").count("\n# param:")
    assert len(arguments) == params, "ARGUMENTS names no value for each parameter"
    result = run(project, command.stem, *arguments, "--json")
    assert (result.code, result.err) == (0, "")
    # Each team command of an example finds something in it
    assert json.loads(result.out)["results"]["bindings"]


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda path: path.name)
def test_about_why_what_if_and_visualize_on_each_document_of_example_end_with_0(
    example, tmp_path, run
):
    project = copy_example(example, tmp_path)
    run(project, "read")
    result = run(project, "ask", "SELECT ?d WHERE { ?d a u:Document } ORDER BY ?d", "--json")
    config = load(project)
    data = (project / cache.LOCAL_DIR / cache.GRAPH_FILE).read_bytes()
    model = views.Model(graph.load(data), config)
    documents = [row["d"]["value"] for row in json.loads(result.out)["results"]["bindings"]]
    assert documents
    for iri in documents:
        short = unquote(iri.removeprefix(config.base))
        for command in ("about", "why", "what-if"):
            result = run(project, command, short)
            assert (result.code, result.err) == (0, ""), (command, short)
            # Text outputs name a document by its name
            assert result.out.startswith(model.name(iri)), (command, short)
        for view in ([short], ["--why", short], ["--what-if", short]):
            result = run(project, "visualize", *view, "--json")
            assert (result.code, result.err) == (0, ""), view
            assert short in json.loads(result.out)["documents"], view
    for output in ("mermaid", "markdown", "dot"):
        result = run(project, "visualize", "--format", output)
        assert (result.code, result.err) == (0, ""), output


# Results that testsuite/examples/household/README.md lists under "Results when you try it"
HOUSEHOLD = next(example for example in EXAMPLES if example.name == "household")
WASHING_1 = "doc/logs/2026-03-14 Washing machine descaled"
WASHING_2 = "doc/logs/2026-09-20 Washing machine descaled"
HEATING = "doc/logs/2026-11-02 Heating bled"
DESCALE = "doc/instructions/Descale washing machine"
HOUSEHOLD_RESULTS = [
    (
        "open-observations",
        [],
        ("log", "observation"),
        {
            (WASHING_1, f"{WASHING_1}#observation-1"),
            (HEATING, f"{HEATING}#observation-1"),
            (HEATING, f"{HEATING}#observation-2"),
        },
    ),
    (
        "after-replaced-instruction",
        [],
        ("log", "instruction", "new_instruction"),
        {(HEATING, "doc/instructions/Bleed the heating", "doc/instructions/Bleed radiators")},
    ),
    (
        "logs-for",
        [DESCALE],
        ("log", "observation"),
        {
            (WASHING_1, f"{WASHING_1}#observation-1"),
            (WASHING_1, f"{WASHING_1}#observation-2"),
            (WASHING_2, f"{WASHING_2}#observation-1"),
            (WASHING_2, f"{WASHING_2}#observation-2"),
        },
    ),
]


def test_read_and_check_on_household_give_counts_of_its_readme(tmp_path, run):
    project = copy_example(HOUSEHOLD, tmp_path)
    counts = json.loads(run(project, "read", "--json").out)
    assert {key: counts[key] for key in ("documents", "sections", "blocks")} == {
        "documents": 9,
        "sections": 17,
        "blocks": 23,
    }
    assert (counts["relationships"], counts["mentions"], counts["findings"]) == (13, 1, 0)


@pytest.mark.parametrize("case", HOUSEHOLD_RESULTS, ids=[case[0] for case in HOUSEHOLD_RESULTS])
def test_team_command_of_household_gives_rows_of_its_readme(tmp_path, run, case):
    command, arguments, columns, expected = case
    project = copy_example(HOUSEHOLD, tmp_path)
    run(project, "read")
    base = load(project).base
    result = run(project, command, *arguments, "--json")
    rows = json.loads(result.out)["results"]["bindings"]
    found = {
        tuple(unquote(row[column]["value"].removeprefix(base)) for column in columns)
        for row in rows
    }
    assert found == expected
    assert len(rows) == len(expected)
