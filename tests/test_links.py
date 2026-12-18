"""Files only from the project folder, also through links and junctions."""

import os
import sys
import unicodedata
from pathlib import Path

import pytest

from tests.conftest import index_rows
from understander.project import inside_project, is_link

RAW = "wiki/concepts/raw"
LOCAL = ".understander/local"

windows = pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only under Windows")


def symlink(link: Path, target: Path) -> None:
    """Symbolic link, or skip the test where the system does not allow it."""
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as e:
        pytest.skip(f"symbolic links cannot be created here: {e}")


def junction(link: Path, target: Path) -> None:
    """Junction under Windows, as the tests of CPython create it for os.walk and os.path."""
    import _winapi  # noqa: PLC0415 — the module exists only under Windows

    _winapi.CreateJunction(str(target), str(link))


@pytest.fixture
def outside(tmp_path) -> Path:
    """Folder next to the project folder, so outside of it."""
    path = tmp_path / "outside"
    path.mkdir()
    return path


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def is_read(project: Path, run, rel: str) -> bool:
    iri = "doc/" + rel.removesuffix(".md")
    return run(project, "ask", f"ASK {{ <{iri}> u:file ?f }}").out == "true\n"


def test_read_with_link_to_file_outside_skips_it(project, run, outside):
    symlink(project / RAW / "out.md", write(outside / "out.md", "# Out\n"))
    assert run(project, "read").code == 0
    assert not is_read(project, run, f"{RAW}/out.md")
    assert is_read(project, run, f"{RAW}/accessibility-concept.md")


def test_read_with_link_to_file_in_project_reads_it_under_name_of_link(project, run):
    target = write(project / "drafts" / "in.md", "# In\n")
    symlink(project / RAW / "in.md", target)
    assert run(project, "read").code == 0
    assert is_read(project, run, f"{RAW}/in.md")


@pytest.mark.parametrize("where", ["project", "outside"])
def test_read_with_link_to_folder_does_not_enter_it(project, run, outside, where):
    folder = (project / "drafts") if where == "project" else outside
    write(folder / "a.md", "# A\n")
    symlink(project / RAW / "sub", folder)
    assert run(project, "read").code == 0
    assert not is_read(project, run, f"{RAW}/sub/a.md")


def test_read_with_read_path_as_link_into_project_reads_it(project, run):
    raw = project / RAW
    raw.rename(project / "elsewhere")
    symlink(raw, project / "elsewhere")
    assert run(project, "read").code == 0
    assert is_read(project, run, f"{RAW}/accessibility-concept.md")


def test_read_with_read_path_as_link_outside_skips_it(project, run, outside):
    raw = project / RAW
    raw.rename(outside / "raw")
    symlink(raw, outside / "raw")
    assert run(project, "read").code == 0
    assert not is_read(project, run, f"{RAW}/accessibility-concept.md")


def test_read_with_first_read_path_as_link_outside_reads_later_paths(project, run, outside):
    constraints = project / "discovery" / "constraints"
    constraints.rename(outside / "constraints")
    symlink(constraints, outside / "constraints")
    assert run(project, "read").code == 0
    assert run(project, "ask", "ASK { <A11Y/NFR-02> u:file ?f }").out == "false\n"
    assert is_read(project, run, f"{RAW}/accessibility-concept.md")


def test_read_with_parent_of_read_path_as_link_outside_reads_only_links_into_project(
    project, run, outside
):
    concepts = project / "wiki" / "concepts"
    concepts.rename(outside / "concepts")
    symlink(concepts, outside / "concepts")
    target = write(project / "drafts" / "in.md", "# In\n")
    symlink(outside / "concepts" / "raw" / "in.md", target)
    assert run(project, "read").code == 0
    assert not is_read(project, run, f"{RAW}/accessibility-concept.md")
    assert is_read(project, run, f"{RAW}/in.md")


def test_read_with_link_naming_project_in_other_case_reads_it(project, run):
    target = write(project / "drafts" / "in.md", "# In\n")
    other_case = project.parent / project.name.upper() / "drafts" / "in.md"
    if not other_case.exists():
        pytest.skip("the file system distinguishes upper and lower case")
    symlink(project / RAW / "in.md", other_case)
    assert target.exists()
    assert run(project, "read").code == 0
    assert is_read(project, run, f"{RAW}/in.md")


def test_inside_project_with_path_in_nfd_of_project_in_nfc_is_true(tmp_path):
    project = tmp_path / unicodedata.normalize("NFC", "Prüfung")
    write(project / "a.md", "# A\n")
    other_form = tmp_path / unicodedata.normalize("NFD", "Prüfung") / "a.md"
    if not other_form.exists():
        pytest.skip("the file system distinguishes Unicode forms")
    assert inside_project(project, other_form)


def test_inside_project_with_missing_path_in_project_named_in_other_case_is_true(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    if not (tmp_path / "PROJECT").exists():
        pytest.skip("the file system distinguishes upper and lower case")
    # The folders below the project folder that do not exist are skipped
    assert inside_project(project, tmp_path / "PROJECT" / "missing" / "a.md")


def test_inside_project_with_missing_project_or_missing_path_outside_is_false(tmp_path, outside):
    assert not inside_project(tmp_path / "missing", outside)
    (tmp_path / "project").mkdir()
    assert not inside_project(tmp_path / "project", outside / "missing" / "a.md")


@pytest.mark.parametrize("folder", [".understander", LOCAL])
def test_read_with_local_folder_as_link_ends_with_2_and_writes_nothing(
    project, run, outside, folder
):
    if folder == ".understander":
        (project / folder).rename(outside / "dot")
        target = outside / "dot"
    else:
        target = outside / "local"
        target.mkdir()
    symlink(project / folder, target)
    before = sorted(p.relative_to(outside) for p in outside.rglob("*"))
    result = run(project, "read")
    assert result.code == 2
    # With .understander outside, the team commands in it come first as warnings
    assert result.err.splitlines()[-1] == (
        f"{folder} is a symbolic link or a junction. `understander read` writes only to "
        "folders in the project folder."
    )
    assert sorted(p.relative_to(outside) for p in outside.rglob("*")) == before


@windows
@pytest.mark.parametrize("folder", [".understander", LOCAL])
def test_read_with_local_folder_as_junction_ends_with_2_and_writes_nothing(
    project, run, outside, folder
):
    if folder == ".understander":
        (project / folder).rename(outside / "dot")
        target = outside / "dot"
    else:
        target = outside / "local"
        target.mkdir()
    junction(project / folder, target)
    before = sorted(p.relative_to(outside) for p in outside.rglob("*"))
    result = run(project, "read")
    assert result.code == 2
    assert result.err.splitlines()[-1].startswith(f"{folder} is a symbolic link or a junction.")
    assert sorted(p.relative_to(outside) for p in outside.rglob("*")) == before


@windows
@pytest.mark.parametrize("where", ["project", "outside"])
def test_read_with_junction_to_folder_does_not_enter_it(project, run, outside, where):
    folder = (project / "drafts") if where == "project" else outside
    write(folder / "a.md", "# A\n")
    junction(project / RAW / "sub", folder)
    assert run(project, "read").code == 0
    assert not is_read(project, run, f"{RAW}/sub/a.md")


@windows
def test_is_link_with_junction_is_true_and_target_outside_is_not_inside(tmp_path, outside):
    project = tmp_path / "project"
    project.mkdir()
    junction(project / "j", outside)
    assert is_link(project / "j")
    assert not inside_project(project, project / "j" / "x")


def test_is_link_with_folder_file_or_missing_path_is_false(tmp_path):
    write(tmp_path / "a.md", "# A\n")
    assert not is_link(tmp_path)
    assert not is_link(tmp_path / "a.md")
    assert not is_link(tmp_path / "missing")


def test_read_with_loop_of_links_skips_it(project, run, outside):
    symlink(project / RAW / "a.md", project / RAW / "b.md")
    symlink(project / RAW / "b.md", project / RAW / "a.md")
    symlink(project / RAW / "c.md", outside / "d.md")
    symlink(outside / "d.md", project / RAW / "c.md")
    assert run(project, "read").code == 0
    assert not is_read(project, run, f"{RAW}/a.md")
    assert not is_read(project, run, f"{RAW}/c.md")


@pytest.mark.parametrize("command", [("read",), ("check",), ("ask", "ASK { ?s ?p ?o }")])
def test_command_with_config_as_link_outside_ends_with_2(project, run, outside, command):
    run(project, "read")
    config = project / "understander.yml"
    config.rename(outside / "understander.yml")
    symlink(config, outside / "understander.yml")
    result = run(project, *command)
    assert result.code == 2
    assert result.err.startswith("understander.yml leads to ")
    assert result.err.endswith(", outside the project folder.\n")


def test_read_with_config_as_link_in_project_reads_it(project, run):
    config = project / "understander.yml"
    config.rename(project / "config.yml")
    symlink(config, project / "config.yml")
    assert run(project, "read").code == 0


def test_language_with_config_as_link_outside_is_english(german_project, run, outside):
    config = german_project / "understander.yml"
    config.rename(outside / "understander.yml")
    symlink(config, outside / "understander.yml")
    assert "outside the project folder" in run(german_project, "read").err


@pytest.mark.parametrize("name", ["graph.ttl", "index.sqlite"])
def test_check_with_local_file_as_link_outside_ends_with_2(project, run, outside, name):
    run(project, "read")
    path = project / LOCAL / name
    path.rename(outside / name)
    symlink(path, outside / name)
    result = run(project, "check")
    assert result.code == 2
    assert result.err == "There is no graph yet. Run `understander read` first.\n"


def test_ask_file_outside_project_ends_with_2(project, run, outside):
    run(project, "read")
    path = write(outside / "query.rq", "ASK { ?s ?p ?o }")
    result = run(project, "ask", "--file", str(path))
    assert result.code == 2
    assert result.err == (f"{path} leads to {path.resolve()}, outside the project folder.\n")


def test_ask_file_as_link_outside_ends_with_2(project, run, outside):
    run(project, "read")
    symlink(project / "query.rq", write(outside / "query.rq", "ASK { ?s ?p ?o }"))
    result = run(project, "ask", "--file", "query.rq")
    assert result.code == 2
    assert result.err.startswith("query.rq leads to ")


@pytest.mark.parametrize("absolute", [False, True])
def test_ask_file_in_project_runs_query(project, run, absolute):
    run(project, "read")
    path = write(project / "queries" / "query.rq", "ASK { ?s ?p ?o }")
    arg = str(path) if absolute else "queries/query.rq"
    assert run(project, "ask", "--file", arg).out == "true\n"


def test_read_writes_index_with_files_only_from_project(project, run, outside):
    symlink(project / RAW / "out.md", write(outside / "out.md", "# Out\n"))
    run(project, "read")
    paths = [f["path"] for f in index_rows(project, "files")]
    assert paths
    assert f"{RAW}/out.md" not in paths
    assert f"{RAW}/out.md" not in {r["file"] for r in index_rows(project, "lines")}


# SQLite would write through the link into its target
def test_read_with_index_as_link_outside_replaces_link_and_leaves_target(project, run, outside):
    target = write(outside / "index.sqlite", "")
    (project / LOCAL).mkdir(parents=True)
    symlink(project / LOCAL / "index.sqlite", target)
    assert run(project, "read").code == 0
    path = project / LOCAL / "index.sqlite"
    assert not is_link(path)
    assert path.is_file()
    assert len(index_rows(project, "files")) == 18
    assert target.stat().st_size == 0
    assert run(project, "check").code == 0


@pytest.mark.parametrize("name", ["graph.ttl", ".gitignore"])
def test_read_with_link_at_temporary_name_of_process_leaves_target(project, run, outside, name):
    # A name made of file name and process number could be prepared as a link
    target = write(outside / "target", "outside\n")
    (project / LOCAL).mkdir(parents=True)
    symlink(project / LOCAL / f".{name}.{os.getpid()}.tmp", target)
    assert run(project, "read").code == 0
    assert target.read_text(encoding="utf-8") == "outside\n"
    assert not is_link(project / LOCAL / name)


def test_read_with_journal_of_index_as_link_outside_removes_link_and_leaves_target(
    project, run, outside
):
    # SQLite stops with an error at a link in place of the journal of an existing index
    target = write(outside / "journal", "")
    assert run(project, "read").code == 0
    journal = project / LOCAL / "index.sqlite-journal"
    symlink(journal, target)
    result = run(project, "read")
    assert (result.code, result.err) == (0, "")
    assert not is_link(journal)
    assert target.stat().st_size == 0


@pytest.mark.parametrize("command", ["why", "what-if"])
def test_help_with_config_linked_outside_names_only_keys_of_relations(
    tmp_path, outside, capsys, monkeypatch, command
):
    from tests.test_help import help_text  # noqa: PLC0415 - only this test needs the helper

    project = tmp_path / "project"
    project.mkdir()
    config = write(
        outside / "understander.yml",
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "relations: {derives-from: {field: needs}}\n",
    )
    symlink(project / "understander.yml", config)
    text = help_text(monkeypatch, capsys, project, command, "--help")
    # The field name 'needs' stays out, because understander reads no file outside the project
    assert "derives-from" in text
    assert "'needs'" not in " ".join(text.split())
