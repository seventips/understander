"""understander check, and the warning about changed documents through check."""

import json
import shutil

import pytest

from tests.conftest import CASES, CASES_DIR, TESTSUITE, apply_changes, load_case


def test_check_demo_project_reports_no_findings(project, run):
    run(project, "read")
    result = run(project, "check")
    assert result.code == 0
    assert result.out == "No findings.\n"
    assert json.loads(run(project, "check", "--json").out) == []


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.stem)
def test_check_cases_give_expected_findings(project, run, case):
    data = load_case(case)
    apply_changes(project, data["changes"])
    run(project, "read")
    result = run(project, "check", "--json")
    entries = json.loads(result.out)
    expect = data["expect"]
    for severity, key in (("error", "findings"), ("warning", "warnings")):
        got = [
            {k: f[k] for k in ("code", "file", "line")}
            for f in entries
            if f["severity"] == severity
        ]
        assert got == expect.get(key, [])
    assert {f["code"] for f in entries} == set(expect["codes"])
    # Warnings leave the exit code as it is
    assert result.code == (1 if expect["findings"] else 0)


def test_check_with_findings_prints_text_and_json(project, run):
    apply_changes(project, load_case(CASES_DIR / "05-required-missing-fr.yaml")["changes"])
    run(project, "read")
    result = run(project, "check")
    assert result.code == 1
    assert result.out.splitlines() == [
        (
            "E-REL-REQUIRED discovery/features/A11Y/FR-05.md:1 A11Y/FR-05 has no relationship "
            "'exists because of'. It is required for Functional requirement."
        )
    ]
    [finding] = json.loads(run(project, "check", "--json").out)
    assert set(finding) == {"code", "file", "line", "message", "severity"}
    assert finding["severity"] == "error"


def test_check_without_read_ends_with_2(project, run):
    result = run(project, "check")
    assert result.code == 2
    assert "Run `understander read` first" in result.err


def test_check_after_document_change_warns(project, run):
    run(project, "read")
    path = project / "discovery" / "features" / "A11Y" / "FR-01.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nNew.\n", encoding="utf-8")
    result = run(project, "check")
    assert result.code == 0
    assert "changed: discovery/features/A11Y/FR-01.md" in result.err
    assert result.out == "No findings.\n"


def test_check_after_config_change_ends_with_2(project, run):
    run(project, "read")
    with (project / "understander.yml").open("a", encoding="utf-8") as f:
        f.write("\n# changed\n")
    result = run(project, "check")
    assert result.code == 2
    assert "understander.yml changed since the last `read`. Run `understander read`." in result.err


def test_check_max_incoming_message_uses_singular_and_plural(project, run):
    apply_changes(project, load_case(CASES_DIR / "06-max-incoming.yaml")["changes"])
    run(project, "read")
    message = "2 relationships 'succeeds' point to A11Y/FR-03. At most 1 is allowed."
    assert run(project, "check").out.splitlines() == [
        f"E-REL-MAX discovery/features/A11Y/FR-04.md:11 {message}",
        f"E-REL-MAX discovery/features/A11Y/FR-06.md:9 {message}",
    ]


# For acyclic and write_once a block is a node of its own. A relationship from a
# block of SR-01 to SR-02 and one from SR-02 to SR-01 form no cycle and are not the same
# relationship written twice. Both in the front matter, they are.
SR_01 = "discovery/needs/A11Y/SR-01.md"
SR_02 = "discovery/needs/A11Y/SR-02.md"
FRONT_MATTER_END = 'exists because of:\n  - "[[A11Y/BR-01]]"\n---\n'


@pytest.mark.parametrize(
    "rule",
    [
        ("succeeds", "supersedes", "E-REL-CYCLE"),
        ("in conflict with", "conflicts-with", "E-REL-TWICE"),
    ],
)
@pytest.mark.parametrize("from_block", [True, False])
def test_check_block_is_own_node_for_acyclic_and_write_once(project, run, rule, from_block):
    field, key, code = rule
    if from_block:
        first = {
            "file": SR_01,
            "replace": " ^ac-1\n",
            "with": f" ({field}:: [[A11Y/SR-02]]) ^ac-1\n",
        }
    else:
        first = {
            "file": SR_01,
            "replace": FRONT_MATTER_END,
            "with": FRONT_MATTER_END.replace("---", f'{field}: "[[A11Y/SR-02]]"\n---'),
        }
    second = {
        "file": SR_02,
        "replace": FRONT_MATTER_END,
        "with": FRONT_MATTER_END.replace("---", f'{field}: "[[A11Y/SR-01]]"\n---'),
    }
    apply_changes(project, [first, second])
    run(project, "read")
    source = "<A11Y/SR-01#ac-1>" if from_block else "<A11Y/SR-01>"
    edges = f"ASK {{ {source} o:{key} <A11Y/SR-02> . <A11Y/SR-02> o:{key} <A11Y/SR-01> }}"
    assert run(project, "ask", edges).out == "true\n"
    result = run(project, "check", "--json")
    codes = {finding["code"] for finding in json.loads(result.out)}
    assert codes == (set() if from_block else {code})


# A typo in the target of a required link gives only E-LINK-TARGET with similar names


def test_typo_in_required_link_gives_only_link_target_with_similar_names(tmp_path, run):
    household = tmp_path / "household"
    shutil.copytree(
        TESTSUITE / "examples" / "household" / "documentation",
        household,
        ignore=shutil.ignore_patterns("local"),
    )
    log = household / "logs" / "2026-11-02 Heating bled.md"
    text = log.read_text(encoding="utf-8")
    log.write_text(
        text.replace('"[[Bleed the heating]]"', '"[[Bleed the radiaters]]"'), encoding="utf-8"
    )
    result = run(household, "read")
    assert result.code == 0
    assert result.out.splitlines()[-1] == (
        "1 finding while reading. `understander check` lists it with the violations of the rules."
    )
    findings = json.loads(run(household, "check", "--json").out)
    assert [(f["code"], f["file"], f["line"]) for f in findings] == [
        ("E-LINK-TARGET", "logs/2026-11-02 Heating bled.md", 2)
    ]
    assert findings[0]["message"] == (
        "Link target [[Bleed the radiaters]]: no file found. "
        "Similar names: Bleed radiators, Bleed the heating"
    )


def test_typo_with_umlauts_in_link_names_similar_name_with_umlauts(tmp_path, run):
    household = tmp_path / "household"
    shutil.copytree(
        TESTSUITE / "examples" / "household" / "documentation",
        household,
        ignore=shutil.ignore_patterns("local"),
    )
    (household / "instructions" / "Heizkörper entlüften.md").write_text(
        "# Heizkörper entlüften\n", encoding="utf-8"
    )
    log = household / "logs" / "2026-11-02 Heating bled.md"
    text = log.read_text(encoding="utf-8")
    log.write_text(
        text.replace('"[[Bleed the heating]]"', '"[[Heizkörper entlüfen]]"'), encoding="utf-8"
    )
    run(household, "read")
    findings = json.loads(run(household, "check", "--json").out)
    assert [(f["code"], f["line"], f["message"]) for f in findings] == [
        (
            "E-LINK-TARGET",
            2,
            (
                "Link target [[Heizkörper entlüfen]]: no file found. "
                "Similar name: Heizkörper entlüften"
            ),
        )
    ]
