"""Local files under .understander/local/: graph.ttl, the index index.sqlite and .gitignore.

read writes graph.ttl under a temporary name and renames it, then the whole index in one
transaction. The .gitignore with the pattern * keeps the folder out of Git.
Before every command except join, create-folders, read, explain and
teach-agents the index compares the project with the last read.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from understander import graph
from understander.extract import FileState, Finding, markdown_files
from understander.graph import MENTIONS, dump
from understander.i18n import _
from understander.project import CONFIG_FILE, inside_project, is_link

if TYPE_CHECKING:
    import pyoxigraph as ox

    from understander.config import Config
    from understander.extract import Line
    from understander.graph import Edge, Location, ReadResult, Unresolved

LOCAL_DIR = ".understander/local"
GRAPH_FILE = "graph.ttl"
INDEX_FILE = "index.sqlite"
# Files that SQLite creates next to the index: the journal and the files of WAL mode
SIDE_FILES = ("-journal", "-wal", "-shm")
IGNORE_FILE = ".gitignore"
IGNORE_TEXT = "# Created by understander read. Git ignores all files in this folder.\n*\n"
# Version of the format of the index, in PRAGMA user_version
FORMAT = 3

SCHEMA = (
    (
        "CREATE TABLE reading (read_at TEXT NOT NULL, config_sha256 TEXT NOT NULL, "
        "ontology_sha256 TEXT, graph_sha256 TEXT NOT NULL, documents INTEGER NOT NULL, "
        "sections INTEGER NOT NULL, blocks INTEGER NOT NULL, relationships INTEGER NOT NULL, "
        "mentions INTEGER NOT NULL, triples INTEGER NOT NULL, findings INTEGER NOT NULL)"
    ),
    (
        "CREATE TABLE files (path TEXT NOT NULL, size INTEGER NOT NULL, "
        "mtime_ns INTEGER NOT NULL, sha256 TEXT NOT NULL)"
    ),
    (
        "CREATE TABLE findings (code TEXT NOT NULL, file TEXT NOT NULL, line INTEGER NOT NULL, "
        "message TEXT NOT NULL)"
    ),
    (
        "CREATE TABLE locations (source TEXT NOT NULL, relation TEXT NOT NULL, "
        "target TEXT NOT NULL, file TEXT NOT NULL, line INTEGER NOT NULL, "
        "front_matter_id TEXT NOT NULL)"
    ),
    (
        "CREATE TABLE unresolved (source TEXT NOT NULL, relation TEXT NOT NULL, "
        "file TEXT NOT NULL, line INTEGER NOT NULL)"
    ),
    (
        "CREATE TABLE lines (id INTEGER PRIMARY KEY, file TEXT NOT NULL, number INTEGER NOT NULL, "
        "text TEXT NOT NULL, form TEXT NOT NULL)"
    ),
)
# The full-text index over the comparison form, with the same word boundaries as the word rule
# of search: letters, digits and _ form words, every other character separates them
FTS_TABLE = (
    "CREATE VIRTUAL TABLE lines_fts USING fts5(form, content='lines', content_rowid='id', "
    "tokenize=\"unicode61 remove_diacritics 0 tokenchars '_'\")"
)
# A run of characters other than letters, digits and _
WORD_GAP_RE = re.compile(r"\W+")
# The index cannot be opened as a database: a damaged file or a file of another kind
DAMAGED = frozenset({"SQLITE_NOTADB", "SQLITE_CORRUPT"})


class StaleError(Exception):
    """The graph cannot be used: it is missing or damaged, or the configuration changed."""


class WriteError(Exception):
    """read cannot write the index."""


@dataclass(frozen=True)
class Index:
    """The state of the last read from the index, without the lines of the documents."""

    config_sha256: str
    # Checksum of the file under import.ontology, None without import
    ontology_sha256: str | None
    graph_sha256: str
    # Time of the read in UTC, as ISO 8601
    read_at: str
    files: dict[str, FileState]
    findings: list[Finding]
    locations: dict[Edge, list[Location]]
    # Each link with a field name without a target, for E-REL-REQUIRED
    unresolved: list[Unresolved]


def local_link(project: Path) -> str | None:
    """.understander or .understander/local if it is a symbolic link or a junction."""
    for folder in (".understander", LOCAL_DIR):
        if is_link(project / folder):
            return folder
    return None


def comparison_form(text: str) -> str:
    """The text after casefold, with each run of characters other than letters, digits and _
    replaced by a space."""
    return WORD_GAP_RE.sub(" ", text.casefold())


def write_atomic(path: Path, data: bytes) -> None:
    """Write a file under a new temporary name in the same folder, then rename it.

    mkstemp creates the temporary file under a random name and fails if the name exists, also
    as a link, so the data cannot go through a prepared link into another file. Renaming
    replaces a link at path itself and leaves its target unchanged.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write(project: Path, config: Config, result: ReadResult) -> None:
    """Write graph.ttl and the index for a finished read.

    graph.ttl comes first, then the whole index in one transaction. The index holds the
    checksum of graph.ttl, so a command sees whether both come from the same read. If writing
    stops in between or two reads overlap, the next command asks for a new read.
    """
    local = project / LOCAL_DIR
    turtle = dump(result.store, config)
    if not (local / IGNORE_FILE).exists():
        write_atomic(local / IGNORE_FILE, IGNORE_TEXT.encode("utf-8"))
    write_atomic(local / GRAPH_FILE, turtle)
    try:
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as source:
            checksums = (
                config.source_hashes[CONFIG_FILE],
                config.source_hashes[config.ontology_file] if config.ontology_file else None,
            )
            _fill(source, result, checksums, hashlib.sha256(turtle).hexdigest())
            _replace(source, local / INDEX_FILE)
    except sqlite3.Error as e:
        message = _("{file} cannot be written: {error}")
        raise WriteError(message.format(file=f"{LOCAL_DIR}/{INDEX_FILE}", error=e)) from None


def _fill(
    con: sqlite3.Connection,
    result: ReadResult,
    checksums: tuple[str, str | None],
    graph_sha256: str,
) -> None:
    """The index of a read in an empty database."""
    con.execute("BEGIN")
    for statement in SCHEMA:
        con.execute(statement)
    counts = result.counts
    con.execute(
        "INSERT INTO reading VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            datetime.now(UTC).isoformat(timespec="seconds"),
            *checksums,
            graph_sha256,
            counts.documents,
            counts.sections,
            counts.blocks,
            counts.relationships,
            counts.mentions,
            counts.triples,
            len(result.findings),
        ),
    )
    con.executemany("INSERT INTO files VALUES (?, ?, ?, ?)", map(astuple, result.files))
    con.executemany("INSERT INTO findings VALUES (?, ?, ?, ?)", map(astuple, result.findings))
    con.executemany(
        "INSERT INTO locations VALUES (?, ?, ?, ?, ?, ?)",
        (
            (s, p, o, *location)
            for (s, p, o), locations in sorted(result.edges.items())
            if p != MENTIONS
            for location in locations
        ),
    )
    con.executemany("INSERT INTO unresolved VALUES (?, ?, ?, ?)", result.unresolved)
    con.executemany(
        "INSERT INTO lines (file, number, text, form) VALUES (?, ?, ?, ?)",
        (
            (file, number, text, comparison_form(text))
            for file, lines in result.lines.items()
            for number, text in lines
        ),
    )
    try:
        con.execute(FTS_TABLE)
    except sqlite3.OperationalError:
        # The SQLite of this Python offers no FTS5; search then checks every line
        pass
    else:
        con.execute("INSERT INTO lines_fts (lines_fts) VALUES ('rebuild')")
    # PRAGMA takes no parameters; FORMAT is a constant of this module
    con.execute(f"PRAGMA user_version = {FORMAT}")
    con.execute("COMMIT")


def _replace(source: sqlite3.Connection, path: Path) -> None:
    """Copy the index into path in one step, which is one transaction there.

    A command that reads the index at the same time sees it before or after the step and
    waits while the step finishes. A file that is no SQLite database or is damaged is replaced.
    SQLite writes through a symbolic link at path into its target, so a link there is removed
    first, as write_atomic replaces it. SQLite stops with an error at a link in place of the
    journal or the files of WAL mode, so these links are removed as well.
    """
    for file in (path, *(path.with_name(path.name + suffix) for suffix in SIDE_FILES)):
        if is_link(file):
            file.unlink()
    try:
        copy_index(source, path)
    except sqlite3.DatabaseError as e:
        if e.sqlite_errorname not in DAMAGED:
            raise
        path.unlink()
        copy_index(source, path)


def copy_index(source: sqlite3.Connection, path: Path) -> None:
    """Copy the database of source into the file path with the backup API of SQLite."""
    with closing(sqlite3.connect(path)) as target:
        source.backup(target)


def _index_error(error: sqlite3.Error) -> str:
    """Message for an index that cannot be read."""
    file = f"{LOCAL_DIR}/{INDEX_FILE}"
    if error.sqlite_errorname in DAMAGED:
        return _("{file} is damaged. Run `understander read`.").format(file=file)
    message = _("{file} cannot be read: {error}. Run `understander read`.")
    return message.format(file=file, error=error)


def _usable(project: Path, path: Path) -> bool:
    # Only files whose resolved path lies in the project folder
    return path.is_file() and inside_project(project, path)


def load_index(project: Path) -> Index:
    """The index of the last read, without the lines of the documents.

    Raises StaleError if it or graph.ttl is missing or leads outside the project folder,
    if it cannot be opened or has another version of the format.
    """
    local = project / LOCAL_DIR
    path = local / INDEX_FILE
    file = f"{LOCAL_DIR}/{INDEX_FILE}"
    if _usable(project, local / GRAPH_FILE) and not path.exists():
        # graph.ttl without index: the next read writes the index
        raise StaleError(_("{file} is missing. Run `understander read` first.").format(file=file))
    if not (_usable(project, local / GRAPH_FILE) and _usable(project, path)):
        raise StaleError(_("There is no graph yet. Run `understander read` first."))
    other_format = _("{file} has another format. Run `understander read` first.").format(file=file)
    try:
        with closing(sqlite3.connect(path, isolation_level=None)) as con:
            # One read transaction, so that all parts come from the same read
            con.execute("BEGIN")
            if con.execute("PRAGMA user_version").fetchone()[0] != FORMAT:
                raise StaleError(other_format)
            reading = con.execute(
                "SELECT config_sha256, ontology_sha256, graph_sha256, read_at FROM reading"
            ).fetchone()
            files = {
                row[0]: FileState(*row)
                for row in con.execute(
                    "SELECT path, size, mtime_ns, sha256 FROM files ORDER BY rowid"
                )
            }
            findings = [
                Finding(*row)
                for row in con.execute(
                    "SELECT code, file, line, message FROM findings ORDER BY rowid"
                )
            ]
            locations: dict[Edge, list[Location]] = {}
            for source, relation, target, at, line, pointed in con.execute(
                "SELECT source, relation, target, file, line, front_matter_id FROM locations "
                "ORDER BY rowid"
            ):
                locations.setdefault((source, relation, target), []).append((at, line, pointed))
            unresolved = list(
                con.execute("SELECT source, relation, file, line FROM unresolved ORDER BY rowid")
            )
    except sqlite3.Error as e:
        raise StaleError(_index_error(e)) from None
    if reading is None:
        raise StaleError(other_format)
    return Index(*reading, files, findings, locations, unresolved)


def load_graph(project: Path, index: Index) -> ox.Store:
    """graph.ttl of the last read. Raises StaleError as read_graph does."""
    return read_graph(project, index)[0]


def _mismatch() -> str:
    message = _("{graph} does not match {index}. Run `understander read` first.")
    return message.format(graph=f"{LOCAL_DIR}/{GRAPH_FILE}", index=f"{LOCAL_DIR}/{INDEX_FILE}")


def read_graph(project: Path, index: Index) -> tuple[ox.Store, bytes]:
    """graph.ttl of the last read, loaded and as it is in the file.

    Raises StaleError if the file cannot be read or parsed, or if its checksum differs from
    the index, for example after two reads that overlapped.
    """
    file = f"{LOCAL_DIR}/{GRAPH_FILE}"
    try:
        data = (project / LOCAL_DIR / GRAPH_FILE).read_bytes()
        store = graph.load(data)
    except SyntaxError:
        damaged = _("{file} is damaged. Run `understander read`.")
        raise StaleError(damaged.format(file=file)) from None
    except OSError as e:
        message = _("{file} cannot be read: {error}. Run `understander read`.")
        raise StaleError(message.format(file=file, error=e)) from None
    if hashlib.sha256(data).hexdigest() != index.graph_sha256:
        raise StaleError(_mismatch())
    return store, data


def changed_files(project: Path, config: Config, index: Index) -> list[str]:
    """Compare the project with the last read.

    Raises StaleError if understander.yml or the file under import.ontology changed. Returns a
    line for each Markdown file that changed, is new or was deleted since the last read.
    """
    message = _("{file} changed since the last `read`. Run `understander read`.")
    if config.source_hashes[CONFIG_FILE] != index.config_sha256:
        raise StaleError(message.format(file=CONFIG_FILE))
    if config.ontology_file and config.source_hashes[config.ontology_file] != index.ontology_sha256:
        raise StaleError(message.format(file=config.ontology_file))
    before = index.files
    now = dict(markdown_files(project, config))
    lines = []
    for path in sorted(before.keys() | now.keys()):
        if path not in before:
            lines.append(_("new: {file}").format(file=path))
        elif path not in now:
            lines.append(_("deleted: {file}").format(file=path))
        elif changed(now[path], before[path]):
            lines.append(_("changed: {file}").format(file=path))
    return lines


def changed(path: Path, state: FileState) -> bool:
    """Whether a file differs from its state in the index.

    The content is read only if size or modification time differ, and then its checksum
    decides. A file that cannot be read now counts as changed.
    """
    try:
        status = path.stat()
        if status.st_size == state.size and status.st_mtime_ns == state.mtime_ns:
            return False
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() != state.sha256
    except OSError:
        return True


def search_lines(project: Path, index: Index, term: str) -> dict[str, list[Line]]:
    """The lines of the documents that may hold the term, by file.

    The full-text index preselects the lines that hold the comparison form of the term as a
    phrase; the word rule of search decides. Without a full-text index, or if the comparison
    form of the term is empty, every line. Raises StaleError if the index cannot be read or
    comes from another read than index.
    """
    form = comparison_form(term).strip()
    # With * at the end, the last word of the form is the beginning of a word
    prefix = term.endswith("*")
    found: dict[str, list[Line]] = {}
    try:
        with closing(
            sqlite3.connect(project / LOCAL_DIR / INDEX_FILE, isolation_level=None)
        ) as con:
            con.execute("BEGIN")
            row = con.execute("SELECT graph_sha256 FROM reading").fetchone()
            if row is None or row[0] != index.graph_sha256:
                raise StaleError(_mismatch())
            for file, number, text in _preselected(con, form, prefix=prefix):
                found.setdefault(file, []).append((number, text))
    except sqlite3.Error as e:
        raise StaleError(_index_error(e)) from None
    return found


def _preselected(
    con: sqlite3.Connection, form: str, *, prefix: bool = False
) -> list[tuple[str, int, str]]:
    every = "SELECT file, number, text FROM lines ORDER BY id"
    if not form:
        return con.execute(every).fetchall()
    try:
        # The form holds only letters, digits, _ and spaces, so between quotation marks it is one
        # phrase. A * after the phrase makes its last word a prefix.
        return con.execute(
            "SELECT lines.file, lines.number, lines.text FROM lines_fts "
            "JOIN lines ON lines.id = lines_fts.rowid WHERE lines_fts MATCH ? ORDER BY lines.id",
            (f'"{form}"*' if prefix else f'"{form}"',),
        ).fetchall()
    except sqlite3.OperationalError:
        # The index has no full-text index, or the SQLite of this Python offers no FTS5
        return con.execute(every).fetchall()
