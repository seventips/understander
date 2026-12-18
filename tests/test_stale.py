"""Answers use the last read and warn about changed documents."""

import hashlib
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from understander import cache, graph
from understander.cache import FORMAT
from understander.cli.state import current_graph
from understander.config import load
from understander.core import CommandError

LOCAL = Path(".understander/local")
INDEX = LOCAL / "index.sqlite"
FEATURES = Path("discovery/features/A11Y")


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def execute(project: Path, *statements: str) -> None:
    with closing(sqlite3.connect(project / INDEX, isolation_level=None)) as con:
        for statement in statements:
            con.execute(statement)


def io_error() -> sqlite3.OperationalError:
    """An error as SQLite raises it when it cannot write the file."""
    error = sqlite3.OperationalError("disk I/O error")
    error.sqlite_errorcode = sqlite3.SQLITE_IOERR
    error.sqlite_errorname = "SQLITE_IOERR"
    return error


def test_current_graph_without_graph_asks_for_read(project):
    with pytest.raises(CommandError, match="Run `understander read` first"):
        current_graph(project, load(project))


@pytest.mark.parametrize("version", [*range(FORMAT), FORMAT + 1])
def test_current_graph_with_other_format_asks_for_read(read_project, version):
    execute(read_project, f"PRAGMA user_version = {version}")
    with pytest.raises(CommandError, match=r"index\.sqlite has another format"):
        current_graph(read_project, load(read_project))


def test_current_graph_index_without_state_of_read_names_other_format(read_project):
    execute(read_project, "DELETE FROM reading")
    with pytest.raises(CommandError, match=r"index\.sqlite has another format"):
        current_graph(read_project, load(read_project))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        # SQLite opens an empty file as an empty database, of version 0
        (b"", "has another format. Run `understander read` first."),
        (b"{" * 200, "is damaged. Run `understander read`."),
    ],
    ids=["empty", "no-database"],
)
def test_current_graph_damaged_index_asks_for_read(read_project, content, message):
    (read_project / INDEX).write_bytes(content)
    with pytest.raises(CommandError) as error:
        current_graph(read_project, load(read_project))
    assert str(error.value) == f".understander/local/index.sqlite {message}"


def test_current_graph_index_without_tables_names_error(read_project):
    (read_project / INDEX).unlink()
    execute(read_project, f"PRAGMA user_version = {FORMAT}")
    with pytest.raises(CommandError) as error:
        current_graph(read_project, load(read_project))
    assert str(error.value) == (
        ".understander/local/index.sqlite cannot be read: no such table: reading. "
        "Run `understander read`."
    )


def test_current_graph_unchanged_project_gives_no_warning(read_project, capsys):
    store, _ = current_graph(read_project, load(read_project))
    assert len(store) == 793
    assert capsys.readouterr().err == ""


def test_current_graph_changed_documents_are_named_in_warning(read_project, capsys):
    features = read_project / FEATURES
    with (features / "FR-01.md").open("a", encoding="utf-8") as f:
        f.write("\nNew paragraph.\n")
    (features / "FR-09.md").write_text(
        "---\nid: A11Y/FR-09\ntype: functional-requirement\n---\n", encoding="utf-8"
    )
    (read_project / "solution" / "specifications" / "A11Y" / "SPEC-04.md").unlink()
    store, _ = current_graph(read_project, load(read_project))
    err = capsys.readouterr().err
    assert "Warning: documents changed since the last `read`" in err
    assert "  changed: discovery/features/A11Y/FR-01.md" in err
    assert "  new: discovery/features/A11Y/FR-09.md" in err
    assert "  deleted: solution/specifications/A11Y/SPEC-04.md" in err
    # The answer uses the last read
    assert len(store) == 793


def test_current_graph_changed_time_with_same_content_gives_no_warning(read_project, capsys):
    path = read_project / FEATURES / "FR-01.md"
    before = path.stat()
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    current_graph(read_project, load(read_project))
    assert capsys.readouterr().err == ""


def test_current_graph_reads_only_files_with_other_size_or_time(read_project, monkeypatch):
    touched = read_project / FEATURES / "FR-01.md"
    status = touched.stat()
    os.utime(touched, ns=(status.st_atime_ns, status.st_mtime_ns + 1_000_000_000))
    with (read_project / FEATURES / "FR-02.md").open("a", encoding="utf-8") as f:
        f.write("\nNew paragraph.\n")
    read = []
    file_digest = hashlib.file_digest

    def record(file, digest):
        read.append(Path(file.name).name)
        return file_digest(file, digest)

    monkeypatch.setattr(hashlib, "file_digest", record)
    current_graph(read_project, load(read_project))
    assert sorted(read) == ["FR-01.md", "FR-02.md"]


def test_current_graph_file_that_cannot_be_read_counts_as_changed(read_project, monkeypatch):
    path = read_project / FEATURES / "FR-01.md"
    with path.open("a", encoding="utf-8") as f:
        f.write("\n")

    def unreadable(*_args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(hashlib, "file_digest", unreadable)
    assert cache.changed(
        path, cache.load_index(read_project).files[(FEATURES / "FR-01.md").as_posix()]
    )


def test_current_graph_changed_config_asks_for_read(read_project):
    with (read_project / "understander.yml").open("a", encoding="utf-8") as f:
        f.write("\n# changed\n")
    with pytest.raises(CommandError, match=r"understander\.yml changed since the last `read`"):
        current_graph(read_project, load(read_project))


def test_current_graph_damaged_graph_ttl_asks_for_read(read_project):
    with (read_project / LOCAL / "graph.ttl").open("a", encoding="utf-8") as f:
        f.write("@prefix damaged\n")
    with pytest.raises(CommandError, match=r"graph\.ttl is damaged\. Run `understander read`\."):
        current_graph(read_project, load(read_project))


def test_check_with_graph_ttl_of_other_read_ends_with_2(read_project, run):
    """Two overlapping reads: graph.ttl from the first, the index from the second."""
    graph_ttl = read_project / LOCAL / "graph.ttl"
    first = graph_ttl.read_bytes()
    (read_project / FEATURES / "FR-09.md").write_text(
        "---\nid: A11Y/FR-09\ntype: functional-requirement\n---\n# FR-09\n", encoding="utf-8"
    )
    assert run(read_project, "read").code == 0
    assert graph_ttl.read_bytes() != first
    graph_ttl.write_bytes(first)
    for args in (["check"], ["ask", "ASK { ?s ?p ?o }"], ["search", "FR-09"]):
        result = run(read_project, *args)
        assert result.code == 2
        assert result.out == ""
        assert result.err == (
            ".understander/local/graph.ttl does not match .understander/local/index.sqlite. "
            "Run `understander read` first.\n"
        )


def test_check_with_damaged_index_ends_with_2(read_project, run):
    (read_project / INDEX).write_bytes(b"{" * 200)
    result = run(read_project, "check")
    assert result.code == 2
    assert "Traceback" not in result.err
    assert "is damaged" in result.err


@pytest.mark.parametrize(
    "statement", ["UPDATE reading SET graph_sha256 = 'other'", "DELETE FROM reading"]
)
def test_search_lines_after_other_read_asks_for_read(read_project, statement):
    # Another read replaces the index between loading it and searching its lines
    index = cache.load_index(read_project)
    execute(read_project, statement)
    message = r"graph\.ttl does not match .*index\.sqlite\. Run `understander read` first\."
    with pytest.raises(cache.StaleError, match=message):
        cache.search_lines(read_project, index, "screen")


def test_search_with_index_without_lines_ends_with_2_and_names_index(read_project, run):
    execute(read_project, "DROP TABLE lines_fts", "DROP TABLE lines")
    result = run(read_project, "search", "screen")
    assert result.code == 2
    assert result.err == (
        ".understander/local/index.sqlite cannot be read: no such table: lines. "
        "Run `understander read`.\n"
    )


def test_current_graph_unreadable_graph_asks_for_read(read_project, monkeypatch):
    def unreadable(_path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(graph, "load", unreadable)
    with pytest.raises(CommandError) as error:
        current_graph(read_project, load(read_project))
    assert str(error.value) == (
        ".understander/local/graph.ttl cannot be read: [Errno 13] Permission denied. "
        "Run `understander read`."
    )


# A project with graph.ttl and without index
@pytest.mark.parametrize("args", [["check"], ["list"], ["ask", "ASK { ?s ?p ?o }"]])
def test_command_with_graph_and_without_index_asks_for_read(read_project, run, args):
    (read_project / INDEX).unlink()
    result = run(read_project, *args)
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        ".understander/local/index.sqlite is missing. Run `understander read` first.\n"
    )
    assert run(read_project, "read").code == 0
    assert (read_project / INDEX).exists()
    assert run(read_project, *args).code in {0, 1}


def test_read_with_failing_index_leaves_old_one_and_next_command_asks_for_read(
    read_project, run, monkeypatch
):
    def fails(_source, _path):
        raise io_error()

    (read_project / FEATURES / "FR-09.md").write_text(
        "---\nid: A11Y/FR-09\ntype: functional-requirement\n---\n# FR-09\n", encoding="utf-8"
    )
    monkeypatch.setattr(cache, "copy_index", fails)
    result = run(read_project, "read")
    assert (result.code, result.out) == (2, "")
    assert result.err == ".understander/local/index.sqlite cannot be written: disk I/O error\n"
    monkeypatch.undo()
    result = run(read_project, "check")
    assert result.code == 2
    assert "graph.ttl does not match" in result.err


def test_read_without_index_and_failing_index_asks_for_read(project, run, monkeypatch):
    def fails(_source, _path):
        raise io_error()

    monkeypatch.setattr(cache, "copy_index", fails)
    assert run(project, "read").code == 2
    monkeypatch.undo()
    result = run(project, "check")
    assert (result.code, result.err) == (
        2,
        ".understander/local/index.sqlite is missing. Run `understander read` first.\n",
    )


@pytest.mark.parametrize("content", [b"{" * 200, b"SQLite format 3\x00" + b"\xff" * 200])
def test_read_replaces_damaged_index(read_project, run, content):
    (read_project / INDEX).write_bytes(content)
    assert run(read_project, "read").code == 0
    assert run(read_project, "check").code == 0
