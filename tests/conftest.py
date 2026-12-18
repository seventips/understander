import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import traceback
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pyoxigraph as ox
import pytest
import yaml

from understander import graph, i18n, mcp, query_process
from understander.cli import main

# The repository is the nearest folder above the tests that contains testsuite/, also for the
# copy of the tests that mutmut runs under mutants/.
REPO = next(p for p in Path(__file__).resolve().parents if (p / "testsuite").is_dir())
TESTSUITE = REPO / "testsuite"
# The example from requirements engineering: documentation/, cases/ and expected/
REQUIREMENTS = TESTSUITE / "examples" / "requirements"
DOCUMENTATION = REQUIREMENTS / "documentation"
EXPECTED = REQUIREMENTS / "expected"
CASES_DIR = REQUIREMENTS / "cases"
CASES = sorted(CASES_DIR.glob("*.yaml"))
# Every example under testsuite/examples/, each with README.md and documentation/
EXAMPLES = sorted(p for p in (TESTSUITE / "examples").iterdir() if (p / "documentation").is_dir())
# The household: instructions, logs, notes and decisions of a household
HOUSEHOLD = TESTSUITE / "examples" / "household" / "documentation"


@pytest.fixture(autouse=True)
def english():
    """Each test starts with English texts, as a new call of understander does."""
    i18n.activate(i18n.DEFAULT_LANGUAGE)


@pytest.fixture(autouse=True)
def query_in_test_process(request, monkeypatch):
    """understander-mcp runs the job of its query process in the test process, so that mutmut
    counts the tests of the tools for the functions that the query process runs.
    mutmut chooses the tests of a mutant by the functions that they call in the test process.
    The replacement reads the request, answers and keeps to the limits of the output as the
    child does, with its exit codes. A test marked child_process keeps the child process, for
    the time limit, the end of the process, its start and the isolation of -I. Output that goes
    to a file descriptor directly, such as os.write(1, …) or from a native library, passes the
    replacement by; the tests marked child_process see it."""
    if request.node.get_closest_marker("child_process"):
        return

    async def run_process(self, job_request: bytes, data: bytes) -> tuple[dict, list[str]]:
        stream = io.BytesIO(job_request + data)
        try:
            header = query_process.read_header(stream)
            # main reads the deadline before the job
            header["deadline"]
            job, graph_data = query_process.read_job(stream, header)
        except (ValueError, KeyError, TypeError, EOFError):
            return mcp.read_output(b"", b"", query_process.EXIT_INPUT)
        printed = io.StringIO()
        errors = io.StringIO()
        code = 0
        with (
            contextlib.chdir(self.project),
            contextlib.redirect_stdout(printed),
            contextlib.redirect_stderr(errors),
        ):
            try:
                answer = query_process.respond(job, graph_data)
            # main ends the child with the traceback, Ctrl+C still ends the tests
            except (Exception, SystemExit):  # noqa: BLE001
                errors.write(traceback.format_exc())
                answer, code = b"", query_process.EXIT_FAILED
        # Text that the code under respond prints stands in the output of the child before it
        output = printed.getvalue().encode("utf-8") + answer
        error_bytes = errors.getvalue().encode("utf-8")
        # _exchange ends the child when one of its outputs exceeds its limit
        if (
            len(output) > graph.MAX_OUTPUT_BYTES + mcp.OUTCOME_LIMIT
            or len(error_bytes) > mcp.STDERR_LIMIT
        ):
            # -9: the signal of kill under macOS and Linux
            return mcp.read_output(b"", b"", -9)
        return mcp.read_output(output, error_bytes, code)

    monkeypatch.setattr(mcp.Tools, "_run_process", run_process)


@pytest.fixture
def demo_project() -> Path:
    return DOCUMENTATION


@pytest.fixture
def project(tmp_path) -> Path:
    """Copy of the demo project without .understander/local. It sets language: en."""
    root = tmp_path / "project"
    shutil.copytree(DOCUMENTATION, root, ignore=shutil.ignore_patterns("local"))
    return root


@pytest.fixture
def german_project(project) -> Path:
    """Copy of the demo project with language: de, for the tests of German texts."""
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    assert text.count("\nlanguage: en\n") == 1
    path.write_text(
        text.replace("\nlanguage: en\n", "\nlanguage: de\n"), encoding="utf-8", newline="\n"
    )
    return project


def request_id(request: dict) -> str:
    """Test id of a request in the reference files, in ASCII without backslash.

    pytest escapes an id from an ids function a second time when it collects the tests again in
    the same process, as mutmut does after its stats run. An id with a backslash or another
    character than ASCII then no longer matches, and mutmut ends with an error. A ? stands for
    such a character.
    """
    text = json.dumps(request, ensure_ascii=False).replace("\\", "?")
    return text.encode("ascii", "replace").decode("ascii")


# Emergency stop for in_child: the run fails instead of hanging if the code never ends
CHILD_STOP_SECONDS = 60

# Runs in the child before the code: standard input and output in UTF-8, without translation of
# line breaks, which text mode under Windows adds
CHILD_STREAMS = (
    "import sys\n"
    "sys.stdin.reconfigure(encoding='utf-8', newline='')\n"
    "sys.stdout.reconfigure(encoding='utf-8', newline='\\n')\n"
)


def in_child(code: str, *args: str, data: str = "") -> str:
    """Standard output of Python code in a child process, with data as its standard input.

    A test of a regular expression asks whether it ends at all. re offers no limit, and a match
    holds the thread until it ends. In a child process subprocess ends the code after
    CHILD_STOP_SECONDS, and the test fails. The child has the sys.path of the tests, so under
    mutmut it runs the mutated code. Input and output are UTF-8 bytes, without translation of
    line breaks.
    """
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    result = subprocess.run(  # noqa: S603 - this Python with code of the tests
        [sys.executable, "-c", CHILD_STREAMS + code, *args],
        input=data.encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=CHILD_STOP_SECONDS,
        check=True,
    )
    return result.stdout.decode("utf-8")


def household_with_shared_folder(tmp_path: Path) -> Path:
    """Copy of the household in which notes and maintenance logs lie under logs, the notes
    with type: note."""
    root = tmp_path / "household"
    shutil.copytree(HOUSEHOLD, root, ignore=shutil.ignore_patterns("local"))
    config = root / "understander.yml"
    text = config.read_text(encoding="utf-8")
    assert text.count("    path: notes\n") == 1
    config.write_text(text.replace("    path: notes\n", "    path: logs\n"), "utf-8")
    for note in (root / "notes").iterdir():
        text = note.read_text(encoding="utf-8")
        assert text.startswith("---\n")
        (root / "logs" / note.name).write_text("---\ntype: note\n" + text[4:], "utf-8")
        note.unlink()
    (root / "notes").rmdir()
    return root


def load_case(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def apply_changes(root: Path, changes: list[dict]) -> None:
    """Apply the changes of a case in cases/ of an example, format in testsuite/README.md."""
    for change in changes:
        path = root / change["file"]
        if "create" in change:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(change["create"], encoding="utf-8", newline="\n")
            continue
        text = path.read_text(encoding="utf-8")
        assert text.count(change["replace"]) == 1, change
        path.write_text(
            text.replace(change["replace"], change["with"]), encoding="utf-8", newline="\n"
        )


def index_rows(project: Path, table: str) -> list[dict]:
    """The rows of a table in the index of the last read, in the order of writing."""
    with closing(sqlite3.connect(project / ".understander/local/index.sqlite")) as con:
        con.row_factory = sqlite3.Row
        # table is a name from the test
        rows = con.execute(f"SELECT * FROM {table} ORDER BY rowid")  # noqa: S608
        return [dict(row) for row in rows]


def triples(path: Path) -> set[ox.Triple]:
    store = ox.Store()
    store.load(path=str(path), format=ox.RdfFormat.TURTLE)
    return {quad.triple for quad in store}


@dataclass
class Result:
    code: int
    out: str
    err: str


@pytest.fixture
def run(monkeypatch, capsys):
    """Run a command of understander in a project folder."""

    def _run(folder: Path, *args: str) -> Result:
        monkeypatch.chdir(folder)
        code = main(list(args))
        captured = capsys.readouterr()
        return Result(code, captured.out, captured.err)

    return _run
