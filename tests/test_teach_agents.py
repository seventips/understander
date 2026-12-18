"""teach-agents."""

import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest
import yaml

from tests.conftest import DOCUMENTATION, TESTSUITE
from tests.test_help import help_text
from tests.test_links import junction, symlink, windows
from understander import agents

HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"

SKILL = Path(".agents/skills/understander")
CLAUDE_SKILL = Path(".claude/skills/understander")
FORMAT = SKILL / "references" / "format.md"
BLOCK_START = "<!-- understander:start -->"
BLOCK_END = "<!-- understander:end -->"


def agents_texts() -> tuple[str, str]:
    """SKILL.md and the block as agents.py has them, each line ending with \\n."""
    return agents.SKILL_TEXT, "\n".join(agents.BLOCK_LINES) + "\n"


def no_symlinks(monkeypatch):
    """A system where no symbolic link can be created, such as Windows without developer mode."""

    def refuse(*_args, **_kwargs):
        raise OSError(1314, "A required privilege is not held by the client")

    monkeypatch.setattr(Path, "symlink_to", refuse)


def files(project: Path) -> dict[str, bytes]:
    return {
        p.relative_to(project).as_posix(): p.read_bytes()
        for p in sorted(project.rglob("*"))
        if p.is_file() and ".understander" not in p.parts
    }


def copy_of(source: Path, root: Path) -> Path:
    shutil.copytree(source, root, ignore=shutil.ignore_patterns("local"))
    return root


def test_skill_md_is_text_of_agents_module(project, run):
    assert run(project, "teach-agents").code == 0
    skill, _block = agents_texts()
    assert (project / SKILL / "SKILL.md").read_bytes() == skill.encode("utf-8")


def test_skill_md_front_matter_is_yaml_with_name_and_description(project, run):
    # The description contains ": " and stands in double quotes
    run(project, "teach-agents")
    text = (project / SKILL / "SKILL.md").read_text(encoding="utf-8")
    front = yaml.safe_load(text.split("---\n")[1])
    assert front["name"] == "understander"
    assert front["description"].startswith(
        "Answer questions about the Markdown documents of this project and their relationships "
        "with understander: how a document is connected,"
    )
    assert front["description"].endswith("Run read and check after a change to documents.")


def test_projects_with_other_configuration_get_same_skill_and_block(tmp_path, run):
    created = []
    for source in (DOCUMENTATION, HOUSEHOLD):
        root = copy_of(source, tmp_path / source.parent.name)
        assert run(root, "teach-agents").code == 0
        created.append(
            ((root / SKILL / "SKILL.md").read_bytes(), (root / "AGENTS.md").read_bytes())
        )
    assert created[0] == created[1]


def test_changed_configuration_changes_no_file_of_next_call(project, run):
    run(project, "teach-agents", "--claude-code")
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    assert text.count("field: exists because of\n") == 1
    path.write_text(text.replace("field: exists because of\n", "field: folgt aus\n"), "utf-8")
    before = files(project)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out, result.err) == (0, "", "")
    assert files(project) == before


# AGENTS.md gets exactly one block between the markers, and text outside it stays unchanged


def test_agents_md_gets_block_of_agents_module(project, run):
    result = run(project, "teach-agents")
    assert result.out == "created: .agents/skills/understander/SKILL.md\ncreated: AGENTS.md\n"
    _skill, block = agents_texts()
    assert (project / "AGENTS.md").read_text(encoding="utf-8") == block


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("text_before", [True, False])
def test_text_outside_block_stays_unchanged(project, run, newline, text_before):
    # Without text before the block, the byte order mark stands right before its first line
    before = f"# Project{newline}{newline}Own text.{newline}" if text_before else ""
    after = f"{newline}## More{newline}"
    path = project / "AGENTS.md"
    block = BLOCK_START + newline + "old" + newline + BLOCK_END + newline
    path.write_bytes(b"\xef\xbb\xbf" + (before + block + after).encode())
    for _ in range(2):
        run(project, "teach-agents")
        raw = path.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf" + before.encode() + BLOCK_START.encode())
        assert raw.endswith((BLOCK_END + newline + after).encode())
        assert raw.decode("utf-8-sig").count(BLOCK_START) == 1
        assert "\nold" not in raw.decode("utf-8-sig")
    assert raw.count(b"\r\n") == (raw.count(b"\n") if newline == "\r\n" else 0)


def test_empty_agents_md_gets_only_block(project, run):
    run(project, "teach-agents")
    created = (project / "AGENTS.md").read_bytes()
    assert created.startswith(BLOCK_START.encode() + b"\n")
    (project / "AGENTS.md").write_bytes(b"")
    assert run(project, "teach-agents").out == "changed: AGENTS.md\n"
    assert (project / "AGENTS.md").read_bytes() == created


@pytest.mark.parametrize("ending", ["", "\n"])
def test_file_without_block_gets_it_appended(project, run, ending):
    path = project / "AGENTS.md"
    path.write_text(f"# Project{ending}", encoding="utf-8", newline="")
    run(project, "teach-agents")
    text = path.read_text(encoding="utf-8")
    assert text.startswith(f"# Project\n\n{BLOCK_START}\n")


def test_second_call_prints_nothing_and_changes_nothing(project, run):
    run(project, "teach-agents", "--claude-code")
    before = files(project)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out, result.err) == (0, "", "")
    assert files(project) == before


# With --claude-code the block stands in CLAUDE.md, unless CLAUDE.md imports AGENTS.md


def test_claude_code_writes_block_in_claude_md(project, run):
    (project / "CLAUDE.md").write_text("# Claude\n", encoding="utf-8")
    run(project, "teach-agents", "--claude-code")
    claude = (project / "CLAUDE.md").read_text(encoding="utf-8")
    agents_md = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert claude == "# Claude\n\n" + agents_md


@pytest.mark.parametrize("line", ["@AGENTS.md", "@./AGENTS.md", "  @AGENTS.md  "])
def test_claude_md_importing_agents_md_has_no_block(project, run, line):
    path = project / "CLAUDE.md"
    path.write_text(f"{line}\n\n{BLOCK_START}\nold\n{BLOCK_END}\n# Claude\n", encoding="utf-8")
    result = run(project, "teach-agents", "--claude-code")
    assert "changed: CLAUDE.md\n" in result.out
    assert path.read_text(encoding="utf-8") == f"{line}\n\n# Claude\n"
    assert BLOCK_START in (project / "AGENTS.md").read_text(encoding="utf-8")


def test_appending_and_removing_block_twice_restores_file(project, run):
    path = project / "CLAUDE.md"
    path.write_bytes(b"# Projekt\r\n\r\nRegel A.\r\n")
    for _ in range(2):
        run(project, "teach-agents", "--claude-code")
        path.write_bytes(b"@AGENTS.md\r\n" + path.read_bytes())
        run(project, "teach-agents", "--claude-code")
        assert path.read_bytes() == b"@AGENTS.md\r\n# Projekt\r\n\r\nRegel A.\r\n"
        path.write_bytes(path.read_bytes().removeprefix(b"@AGENTS.md\r\n"))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("A\n\n{block}\n\nB\n", "A\n\nB\n"),
        ("A\n\n{block}\nB\n", "A\n\nB\n"),
        ("A\n{block}\n\nB\n", "A\n\nB\n"),
        ("{block}\n", ""),
    ],
    ids=["blank-lines-around", "blank-line-before", "blank-line-after", "only-block"],
)
def test_removing_block_keeps_one_blank_line_between_text(project, run, before, after):
    path = project / "CLAUDE.md"
    block = "<!-- understander:start -->\nold\n<!-- understander:end -->"
    path.write_text("@AGENTS.md\n" + before.format(block=block), encoding="utf-8")
    run(project, "teach-agents", "--claude-code")
    assert path.read_text(encoding="utf-8") == "@AGENTS.md\n" + after


def test_import_inside_block_does_not_count(project, run):
    path = project / "CLAUDE.md"
    path.write_text(f"{BLOCK_START}\n@AGENTS.md\n{BLOCK_END}\n", encoding="utf-8")
    run(project, "teach-agents", "--claude-code")
    _skill, block = agents_texts()
    assert path.read_text(encoding="utf-8") == block


def test_missing_claude_md_is_created_with_import_of_agents_md(project, run):
    # Claude Code reads AGENTS.md only as long as there is no CLAUDE.md
    result = run(project, "teach-agents", "--claude-code")
    assert result.out.startswith("created: .agents/skills/understander/SKILL.md\n")
    assert result.out.endswith("created: AGENTS.md\ncreated: CLAUDE.md\n")
    assert (project / "CLAUDE.md").read_text(encoding="utf-8") == "@AGENTS.md\n"


def test_without_claude_code_claude_files_stay_unchanged(project, run):
    (project / "CLAUDE.md").write_text("# Claude\n", encoding="utf-8")
    run(project, "teach-agents")
    assert (project / "CLAUDE.md").read_text(encoding="utf-8") == "# Claude\n"
    assert not (project / ".claude").exists()


# With --claude-code, .claude/skills/understander is a relative link to the skill, or a copy
# where no link can be created


def test_claude_code_links_skill_relatively(project, run):
    result = run(project, "teach-agents", "--claude-code")
    path = project / CLAUDE_SKILL
    if not path.is_symlink():
        pytest.skip("symbolic links cannot be created here")
    assert (
        "linked: .claude/skills/understander to ../../.agents/skills/understander\n" in result.out
    )
    assert str(path.readlink()).replace("\\", "/") == "../../.agents/skills/understander"
    assert (path / "SKILL.md").read_bytes() == (project / SKILL / "SKILL.md").read_bytes()


def test_without_links_skill_is_copy_with_mark_that_next_call_renews(project, run, monkeypatch):
    no_symlinks(monkeypatch)
    result = run(project, "teach-agents", "--claude-code")
    assert (
        "copied: .agents/skills/understander to .claude/skills/understander, because a symbolic "
        "link cannot be created here\n"
    ) in result.out
    copy = project / CLAUDE_SKILL
    assert not copy.is_symlink()
    assert (copy / ".understander-copy").is_file()
    assert (copy / "SKILL.md").read_bytes() == (project / SKILL / "SKILL.md").read_bytes()
    assert run(project, "teach-agents", "--claude-code").out == ""
    # A changed SKILL.md reaches the copy with the next call
    (project / SKILL / "SKILL.md").write_text("old\n", encoding="utf-8")
    run(project, "teach-agents", "--claude-code")
    assert (copy / "SKILL.md").read_bytes() == (project / SKILL / "SKILL.md").read_bytes()


def test_copy_becomes_link_where_links_are_possible(project, run, monkeypatch):
    with monkeypatch.context() as m:
        no_symlinks(m)
        run(project, "teach-agents", "--claude-code")
    result = run(project, "teach-agents", "--claude-code")
    path = project / CLAUDE_SKILL
    if not path.is_symlink():
        pytest.skip("symbolic links cannot be created here")
    assert (
        result.out == "linked: .claude/skills/understander to ../../.agents/skills/understander\n"
    )
    assert sorted(p.name for p in (project / ".claude/skills").iterdir()) == ["understander"]


def test_link_read_with_backslashes_stays_and_next_call_prints_nothing(project, run, monkeypatch):
    # Under Windows readlink gives the target with \ as separator
    run(project, "teach-agents", "--claude-code")
    if not (project / CLAUDE_SKILL).is_symlink():
        pytest.skip("symbolic links cannot be created here")
    target = Path("..\\..\\.agents\\skills\\understander")
    monkeypatch.setattr(Path, "readlink", lambda _self: target)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out, result.err) == (0, "", "")


class WindowsOs:
    """The module os with the separator of Windows."""

    sep = "\\"

    def __getattr__(self, name: str):
        return getattr(os, name)


def test_link_target_with_separator_of_windows_has_backslashes(project, run, monkeypatch):
    # Under Windows a link whose target has / as separator cannot be resolved
    targets = []
    monkeypatch.setattr(Path, "symlink_to", lambda _self, target, **_kw: targets.append(target))
    monkeypatch.setattr(agents, "os", WindowsOs())
    assert run(project, "teach-agents", "--claude-code").code == 0
    assert targets == ["..\\..\\.agents\\skills\\understander"]


# A file of the team in the skill, with a byte order mark, \r\n and an umlaut
TEAM_FILE = Path("references/notes.md")
TEAM_BYTES = "\ufeff# Notizen\r\n\r\nGilt für alle Überschriften.\r\n".encode()


@pytest.mark.parametrize("links", [True, False])
def test_other_file_in_skill_stays_unchanged_and_reaches_claude_skill(
    project, run, monkeypatch, links
):
    if not links:
        no_symlinks(monkeypatch)
    (project / SKILL / TEAM_FILE).parent.mkdir(parents=True)
    (project / SKILL / TEAM_FILE).write_bytes(TEAM_BYTES)
    assert run(project, "teach-agents", "--claude-code").code == 0
    assert (project / SKILL / TEAM_FILE).read_bytes() == TEAM_BYTES
    assert (project / CLAUDE_SKILL / TEAM_FILE).read_bytes() == TEAM_BYTES
    # The copy is renewed from the skill, so a change there reaches it with the next call
    changed = TEAM_BYTES + b"Neu.\r\n"
    (project / SKILL / TEAM_FILE).write_bytes(changed)
    assert run(project, "teach-agents", "--claude-code").code == 0
    assert (project / CLAUDE_SKILL / TEAM_FILE).read_bytes() == changed


def test_teach_agents_writes_only_skill_md_in_skill(tmp_path, run):
    root = copy_of(DOCUMENTATION, tmp_path / "demo")
    assert run(root, "teach-agents").code == 0
    skill = root / SKILL
    assert sorted(p.relative_to(skill).as_posix() for p in skill.rglob("*")) == ["SKILL.md"]


def test_teach_agents_with_type_docs_ends_with_2_and_writes_nothing(project, run, capsys):
    # argparse ends with 2 for --type-docs as for each unknown option
    with pytest.raises(SystemExit) as info:
        run(project, "teach-agents", "--type-docs")
    assert info.value.code == 2
    assert "--type-docs" in capsys.readouterr().err
    assert not (project / SKILL).exists()


@pytest.mark.parametrize(
    "content", ["../../.agents/skills/understander", "..\\..\\.agents\\skills\\understander\n"]
)
def test_text_file_with_target_of_link_is_replaced(project, run, monkeypatch, content):
    # Git for Windows writes a link as such a file without the right to create links
    path = project / CLAUDE_SKILL
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    no_symlinks(monkeypatch)
    run(project, "teach-agents", "--claude-code")
    assert (path / ".understander-copy").is_file()


# Damaged markers of the block, or other content under .claude/skills/understander, end the
# command with exit code 2, and no file changes


@pytest.mark.parametrize(
    "text",
    [
        f"{BLOCK_START}\n",
        f"{BLOCK_END}\n",
        f"{BLOCK_END}\n{BLOCK_START}\n",
        f"{BLOCK_START}\n{BLOCK_END}\n{BLOCK_START}\n{BLOCK_END}\n",
        f"{BLOCK_START}\n{BLOCK_START}\n{BLOCK_END}\n",
    ],
    ids=["start", "end", "order", "twice", "start-twice"],
)
@pytest.mark.parametrize("name", ["AGENTS.md", "CLAUDE.md"])
def test_damaged_markers_end_with_2_and_change_no_file(project, run, name, text):
    (project / name).write_text(text, encoding="utf-8")
    before = files(project)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(f"{name} must contain the lines {BLOCK_START} and {BLOCK_END}")
    assert files(project) == before
    assert not (project / ".claude").exists()


def test_marker_within_text_of_line_does_not_count(project, run):
    path = project / "AGENTS.md"
    path.write_text(f"The block starts with `{BLOCK_START}`.\n", encoding="utf-8")
    assert run(project, "teach-agents").code == 0
    assert path.read_text(encoding="utf-8").count(BLOCK_START) == 2


def other_folder(path: Path) -> None:
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text("own skill", encoding="utf-8")


def other_file(path: Path) -> None:
    path.parent.mkdir(parents=True)
    path.write_text("own file", encoding="utf-8")


def other_bytes(path: Path) -> None:
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe")


def other_link(path: Path) -> None:
    path.parent.mkdir(parents=True)
    (path.parent / "own").mkdir()
    symlink(path, path.parent / "own")


@pytest.mark.parametrize("make", [other_folder, other_file, other_bytes, other_link])
def test_other_content_at_claude_skill_ends_with_2_and_changes_no_file(project, run, make):
    make(project / CLAUDE_SKILL)
    before = files(project)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(
        ".claude/skills/understander is neither the link to ../../.agents/skills/understander "
        "nor a copy with the file .understander-copy. "
    )
    assert files(project) == before


@windows
def test_junction_at_claude_skill_ends_with_2(project, run):
    (project / SKILL).mkdir(parents=True)
    (project / CLAUDE_SKILL).parent.mkdir(parents=True)
    junction(project / CLAUDE_SKILL, project / SKILL)
    result = run(project, "teach-agents", "--claude-code")
    assert result.code == 2


def test_agents_md_outside_project_ends_with_2(project, run, tmp_path):
    outside = tmp_path / "AGENTS.md"
    outside.write_text("outside", encoding="utf-8")
    symlink(project / "AGENTS.md", outside)
    result = run(project, "teach-agents")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith("AGENTS.md leads to ")
    assert "outside the project folder" in result.err
    assert outside.read_text(encoding="utf-8") == "outside"
    assert not (project / SKILL).exists()


@pytest.mark.parametrize(
    ("folder", "named"),
    [
        (SKILL / "references", f"{SKILL.as_posix()}/references/format.md"),
        (CLAUDE_SKILL.parent, CLAUDE_SKILL.as_posix()),
    ],
)
def test_folder_outside_project_ends_with_2_and_names_file(project, run, tmp_path, folder, named):
    outside = tmp_path / "outside"
    outside.mkdir()
    (project / folder).parent.mkdir(parents=True)
    symlink(project / folder, outside)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(f"{named} leads to ")
    assert list(outside.iterdir()) == []
    assert not (project / "AGENTS.md").exists()


@pytest.mark.parametrize("name", ["secret.md", "shared"])
def test_copy_with_link_outside_in_skill_ends_with_2_and_copies_nothing(
    project, run, tmp_path, monkeypatch, name
):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret\n", encoding="utf-8")
    (project / SKILL).mkdir(parents=True)
    symlink(project / SKILL / name, outside / "secret.md" if name == "secret.md" else outside)
    no_symlinks(monkeypatch)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(f"{SKILL.as_posix()}/{name} leads to ")
    assert "outside the project folder" in result.err
    assert not os.path.lexists(project / CLAUDE_SKILL)
    assert not (project / "AGENTS.md").exists()


@pytest.mark.parametrize("target", [".", "..", "../.."])
def test_copy_with_folder_link_back_to_folder_above_ends_with_2_and_changes_nothing(
    project, run, monkeypatch, target
):
    (project / SKILL / "notes").mkdir(parents=True)
    symlink(project / SKILL / "notes" / "loop", Path(target))
    no_symlinks(monkeypatch)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(
        f"{SKILL.as_posix()}/notes/loop leads back to a folder that contains it."
    )
    assert not (project / SKILL / "SKILL.md").exists()
    assert not (project / "AGENTS.md").exists()
    assert not os.path.lexists(project / CLAUDE_SKILL)


def test_copy_with_two_links_to_same_folder_copies_it_twice(project, run, monkeypatch):
    (project / "shared").mkdir()
    (project / "shared" / "a.md").write_text("a\n", encoding="utf-8")
    (project / SKILL).mkdir(parents=True)
    symlink(project / SKILL / "one", project / "shared")
    symlink(project / SKILL / "two", project / "shared")
    no_symlinks(monkeypatch)
    assert run(project, "teach-agents", "--claude-code").code == 0
    for name in ("one", "two"):
        assert (project / CLAUDE_SKILL / name / "a.md").read_text(encoding="utf-8") == "a\n"


def test_failed_copy_keeps_old_copy_and_leaves_no_partial_copy(project, run, monkeypatch):
    no_symlinks(monkeypatch)
    run(project, "teach-agents", "--claude-code")
    (project / SKILL / "extra.md").write_text("extra\n", encoding="utf-8")
    copy = shutil.copytree

    def fail(source, target, **kwargs):
        copy(source, target, **kwargs)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(agents.shutil, "copytree", fail)
    assert run(project, "teach-agents", "--claude-code").code == 2
    skills = project / CLAUDE_SKILL.parent
    assert [p.name for p in skills.iterdir()] == ["understander"]
    assert (project / CLAUDE_SKILL / ".understander-copy").is_file()
    assert not (project / CLAUDE_SKILL / "extra.md").exists()


def test_failed_copy_with_temporary_folder_not_removable_reports_error_of_copy(
    project, run, monkeypatch
):
    no_symlinks(monkeypatch)
    remove = shutil.rmtree

    def fail(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    def rmtree(path, *, ignore_errors=False, **kwargs):
        # A folder in the partial copy that cannot be removed
        if not ignore_errors:
            raise PermissionError(13, "Permission denied", str(path))
        remove(path, ignore_errors=True, **kwargs)

    monkeypatch.setattr(agents.shutil, "copytree", fail)
    monkeypatch.setattr(agents.shutil, "rmtree", rmtree)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.err) == (2, "understander: [Errno 28] No space left on device\n")


def test_copy_with_link_in_skill_to_file_in_project_copies_its_content(project, run, monkeypatch):
    (project / SKILL).mkdir(parents=True)
    (project / "notes.md").write_text("notes\n", encoding="utf-8")
    symlink(project / SKILL / "notes.md", project / "notes.md")
    no_symlinks(monkeypatch)
    assert run(project, "teach-agents", "--claude-code").code == 0
    copied = project / CLAUDE_SKILL / "notes.md"
    assert not copied.is_symlink()
    assert copied.read_text(encoding="utf-8") == "notes\n"


def test_copy_with_link_outside_is_renewed_without_reading_target(project, run, monkeypatch):
    create = Path.symlink_to
    no_symlinks(monkeypatch)
    run(project, "teach-agents", "--claude-code")
    copied = project / CLAUDE_SKILL / "SKILL.md"
    # The target outside has the content of SKILL.md, so a comparison through the link finds
    # no difference
    outside = project.parent / "SKILL.md"
    outside.write_bytes(copied.read_bytes())
    copied.unlink()
    try:
        create(copied, outside)
    except OSError as e:
        pytest.skip(f"symbolic links cannot be created here: {e}")
    result = run(project, "teach-agents", "--claude-code")
    assert "copied: .agents/skills/understander to .claude/skills/understander" in result.out
    assert not copied.is_symlink()
    assert outside.read_bytes() == copied.read_bytes()


def test_agents_md_not_in_utf8_ends_with_2(project, run):
    (project / "AGENTS.md").write_bytes(b"# Projekt\n\xe4\n")
    result = run(project, "teach-agents")
    assert result.code == 2
    assert result.err == (
        "AGENTS.md is not saved as UTF-8. The first invalid byte is in line 2. `understander "
        "teach-agents` changed no file.\n"
    )


def test_invalid_configuration_ends_with_2(project, run):
    (project / "understander.yml").write_text("document_types: []\n", encoding="utf-8")
    result = run(project, "teach-agents")
    assert result.code == 2
    assert not (project / "AGENTS.md").exists()


# references/format.md belongs to understander and goes
OLD_FORMAT = b"# Format of the documents\n\n## Writing rules\n"


@pytest.mark.parametrize("team_file", [True, False], ids=["with-team-file", "without"])
def test_old_format_md_is_removed_with_folder_unless_team_file_is_in_it(project, run, team_file):
    (project / FORMAT).parent.mkdir(parents=True)
    (project / FORMAT).write_bytes(OLD_FORMAT)
    if team_file:
        (project / SKILL / TEAM_FILE).write_bytes(TEAM_BYTES)
    result = run(project, "teach-agents")
    assert result.out == (
        "created: .agents/skills/understander/SKILL.md\n"
        "removed: .agents/skills/understander/references/format.md\n"
        "created: AGENTS.md\n"
    )
    assert not (project / FORMAT).exists()
    assert (project / FORMAT).parent.is_dir() == team_file
    if team_file:
        assert (project / SKILL / TEAM_FILE).read_bytes() == TEAM_BYTES
    assert run(project, "teach-agents").out == ""


def test_old_format_md_is_removed_in_german(german_project, run):
    (german_project / FORMAT).parent.mkdir(parents=True)
    (german_project / FORMAT).write_bytes(OLD_FORMAT)
    result = run(german_project, "teach-agents")
    assert "entfernt: .agents/skills/understander/references/format.md\n" in result.out


def test_old_format_md_is_removed_from_copy_too(project, run, monkeypatch):
    no_symlinks(monkeypatch)
    run(project, "teach-agents", "--claude-code")
    for skill in (SKILL, CLAUDE_SKILL):
        (project / skill / "references").mkdir()
        (project / skill / "references" / "format.md").write_bytes(OLD_FORMAT)
    result = run(project, "teach-agents", "--claude-code")
    assert result.out == (
        "removed: .agents/skills/understander/references/format.md\n"
        "copied: .agents/skills/understander to .claude/skills/understander, because a symbolic "
        "link cannot be created here\n"
    )
    assert not (project / CLAUDE_SKILL / "references").exists()
    assert (project / CLAUDE_SKILL / "SKILL.md").is_file()


def test_teach_agents_with_language_de_prints_german_and_writes_english(german_project, run):
    result = run(german_project, "teach-agents")
    assert result.out.startswith("angelegt: .agents/skills/understander/SKILL.md\n")
    skill, _block = agents_texts()
    assert (german_project / SKILL / "SKILL.md").read_bytes() == skill.encode("utf-8")


# explain and --help give what the skill points to


def test_explain_and_help_in_household_give_what_skill_leaves_out(
    tmp_path, run, monkeypatch, capsys
):
    root = copy_of(HOUSEHOLD, tmp_path / "household")
    data = json.loads(run(root, "explain", "--json").out)
    assert {key: t["path"] for key, t in data["document_types"].items()}["instruction"] == (
        "instructions"
    )
    assert all("prefix" in t for t in data["document_types"].values())
    assert data["block_types"]["claim"]["abbreviation"] == "observation"
    derives = data["relations"]["derives-from"]
    assert (derives["field"], derives["required"]) == ("based on", ["decision"])
    assert derives["meaning"] == "The source exists because the target exists."
    assert derives["allowed"]
    assert "question" in data["unused_reserved_block_types"]
    assert "opposes" in data["unused_reserved_relations"]
    assert data["commands"]["logs-for"]["description"]
    text = help_text(monkeypatch, capsys, root, "--help")
    assert all(name in text for name in data["commands"])


def test_copy_with_link_outside_below_linked_folder_ends_with_2(
    project, run, tmp_path, monkeypatch
):
    # The check follows the folder link one, as the copy does, and finds the link below it
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret\n", encoding="utf-8")
    (project / "shared").mkdir()
    symlink(project / "shared" / "secret.md", outside / "secret.md")
    (project / SKILL).mkdir(parents=True)
    symlink(project / SKILL / "one", project / "shared")
    no_symlinks(monkeypatch)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.out) == (2, "")
    assert result.err.startswith(f"{SKILL.as_posix()}/one/secret.md leads to ")
    assert not os.path.lexists(project / CLAUDE_SKILL)


def test_copy_of_skill_without_temporary_folder_of_system_succeeds(
    project, run, tmp_path, monkeypatch
):
    # Under Windows the temporary folder can lie on another drive than the project
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
    no_symlinks(monkeypatch)
    assert run(project, "teach-agents", "--claude-code").code == 0
    assert (project / CLAUDE_SKILL / "SKILL.md").is_file()


def test_existing_link_to_skill_stays_with_link_outside_in_skill(project, run, tmp_path):
    # understander reads nothing from the skill when it only keeps the link
    first = run(project, "teach-agents", "--claude-code")
    if not (project / CLAUDE_SKILL).is_symlink():
        pytest.skip("symbolic links cannot be created here")
    assert first.code == 0
    outside = tmp_path / "outside"
    outside.mkdir()
    symlink(project / SKILL / "shared", outside)
    result = run(project, "teach-agents", "--claude-code")
    assert (result.code, result.err) == (0, "")
