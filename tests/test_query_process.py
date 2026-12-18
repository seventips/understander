"""Child process of understander-mcp that runs one query."""

import io
import json
import os
import subprocess
import sys
import threading
import time

import pyoxigraph as ox
import pytest

from understander import cache, graph, query_process
from understander.config import load

QUERY_COMMAND = [sys.executable, "-I", "-m", "understander.query_process"]
# Runs some minutes on the graph of the demo project
SLOW = "SELECT (COUNT(*) AS ?n) WHERE { ?a ?b ?c . ?d ?e ?f . ?g ?h ?i . ?j ?k ?l }"


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def job_for(project, query: str, **changes) -> tuple[dict, bytes]:
    config = load(project)
    data = (project / cache.LOCAL_DIR / cache.GRAPH_FILE).read_bytes()
    job = {
        "iri": {"base": config.base, "vocabulary": config.vocabulary},
        "query": query,
        "substitutions": {},
        "max_rows": graph.MAX_ROWS,
        "max_bytes": graph.MAX_OUTPUT_BYTES,
        **changes,
    }
    return job, data


def deadline_in(seconds: float) -> int:
    return time.monotonic_ns() + int(seconds * 1e9)


@pytest.mark.parametrize(
    "query",
    ["SELECT ?t WHERE { <A11Y/BR-02> u:title ?t }", "CONSTRUCT WHERE { <A11Y/BR-02> u:title ?t }"],
    ids=["select", "construct"],
)
def test_run_select_or_construct_gives_text_of_ask_json(read_project, run, query):
    outcome, text = query_process.run(*job_for(read_project, query))
    assert outcome == {"error": None}
    assert text == run(read_project, "ask", query, "--json").out


def test_run_with_result_of_exactly_max_bytes_gives_it(read_project):
    query = "SELECT ?t WHERE { <A11Y/BR-02> u:title ?t }"
    _outcome, text = query_process.run(*job_for(read_project, query, max_bytes=0))
    job, data = job_for(read_project, query, max_bytes=len(text.encode("utf-8")))
    assert query_process.run(job, data) == ({"error": None}, text)


def test_run_with_literals_over_max_bytes_stops_before_output(read_project, monkeypatch):
    def unexpected(*_args, **_kwargs):
        message = "the result was formatted"
        raise AssertionError(message)

    monkeypatch.setattr(query_process, "result_as_json", unexpected)
    job, data = job_for(read_project, "SELECT ?t WHERE { ?d u:title ?t }", max_bytes=10)
    assert query_process.run(job, data) == ({"error": "too-large"}, "")


def test_run_leaves_time_limit_to_deadline_of_process(read_project, monkeypatch):
    seconds = []
    within = graph.within

    def recorded(limit, function):
        seconds.append(limit)
        return within(limit, function)

    monkeypatch.setattr(graph, "within", recorded)
    outcome, _text = query_process.run(*job_for(read_project, "ASK { ?s ?p ?o }"))
    assert (outcome, seconds) == ({"error": None}, [0])


def test_run_with_substitutions_sets_iri_and_text(read_project):
    query = "SELECT ?d ?x WHERE {}"
    job, data = job_for(
        read_project,
        query,
        substitutions={"d": {"iri": "https://example.org/x"}, "x": {"text": "ä"}},
    )
    outcome, text = query_process.run(job, data)
    assert outcome == {"error": None}
    assert '"value": "https://example.org/x"' in text
    assert '"value": "ä"' in text


@pytest.mark.parametrize(
    ("query", "changes", "outcome"),
    [
        ("SELECT WHERE", {}, "syntax"),
        ("INSERT DATA { <a> <b> <c> }", {}, "syntax"),
        ("SELECT * WHERE { SERVICE <https://example.org/> { ?s ?p ?o } }", {}, "service"),
        ("SELECT ?s WHERE { ?s ?p ?o }", {"max_rows": 1}, "too-many"),
        ("SELECT ?t WHERE { ?d u:title ?t }", {"max_bytes": 10}, "too-large"),
        ("SELECT ?d WHERE { ?d u:title ?t }", {"max_bytes": 10}, "too-large"),
        (
            "SELECT ?s WHERE { ?s ?p ?o }",
            {"substitutions": {"x": {"text": "a"}}},
            "substitution",
        ),
    ],
    ids=[
        "invalid",
        "update",
        "service",
        "too-many",
        "too-large-literals",
        "too-large-output",
        "substitution",
    ],
)
def test_run_with_error_names_it_in_outcome(read_project, query, changes, outcome):
    result, text = query_process.run(*job_for(read_project, query, **changes))
    assert (result["error"], text) == (outcome, "")


@pytest.mark.parametrize(
    ("query", "substitutions"),
    [("SELECT WHERE", {}), ("SELECT ?s WHERE { ?s ?p ?o }", {"x": {"text": "a"}})],
    ids=["syntax", "substitution"],
)
def test_run_with_error_of_query_gives_its_text_as_detail(read_project, query, substitutions):
    job, data = job_for(read_project, query, substitutions=substitutions)
    values: graph.Substitutions = {
        ox.Variable(name): ox.Literal(v["text"]) for name, v in substitutions.items()
    }
    config = load(read_project)
    with pytest.raises((SyntaxError, RuntimeError)) as info:
        graph.answer(
            graph.load(data), config, query, timeout=0, max_rows=0, substitutions=values or None
        )
    assert query_process.run(job, data)[0]["detail"] == str(info.value)


def test_run_too_many_triples_names_triples(read_project):
    job, data = job_for(read_project, "CONSTRUCT WHERE { ?s ?p ?o }", max_rows=1)
    assert query_process.run(job, data)[0] == {"error": "too-many", "triples": True}


class ExitError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class Stream:
    def __init__(self, data: bytes = b"") -> None:
        self.buffer = io.BytesIO(data)


def run_main(monkeypatch, data: bytes) -> tuple[int, bytes]:
    """main with the input data, without the threads that end the process."""
    monkeypatch.setattr(query_process, "end_at", lambda _deadline: None)
    monkeypatch.setattr(query_process, "end_when_closed", lambda _stdin: None)

    def exit_(code: int) -> None:
        raise ExitError(code)

    monkeypatch.setattr(os, "_exit", exit_)
    stdin, stdout = Stream(data), Stream()
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    with pytest.raises(ExitError) as info:
        query_process.main()
    return info.value.code, stdout.buffer.getvalue()


@pytest.mark.parametrize(
    "query",
    [
        "ASK { ?s ?p ?o }",
        # The value of the result spans the ends of the chunks in which main reads the job
        'SELECT ?x WHERE { BIND("' + "x" * (2 * query_process.CHUNK) + '" AS ?x) }',
    ],
    ids=["short", "job-over-several-chunks"],
)
def test_main_writes_outcome_line_and_text(read_project, run, monkeypatch, query):
    expected = run(read_project, "ask", query, "--json").out
    job, data = job_for(read_project, query)
    request = query_process.request(job, len(data), deadline_in(60)) + data
    code, output = run_main(monkeypatch, request)
    head, _, body = output.partition(b"\n")
    assert code == 0
    assert json.loads(head) == {"error": None, "bytes": len(body), "parts": [len(body)]}
    assert body.decode("utf-8") == expected


@pytest.mark.parametrize(
    "cut", [0, 10, -1], ids=["no-header", "part-of-header-or-job", "part-of-graph"]
)
def test_main_with_input_shorter_than_announced_ends_with_3(read_project, monkeypatch, cut):
    job, data = job_for(read_project, "ASK { ?s ?p ?o }")
    request = query_process.request(job, len(data), deadline_in(60)) + data
    code, output = run_main(monkeypatch, request[:cut] if cut else b"")
    assert (code, output) == (query_process.EXIT_INPUT, b"")


def test_main_with_invalid_header_ends_with_3(monkeypatch):
    assert run_main(monkeypatch, b'{"deadline": 1}\n')[0] == query_process.EXIT_INPUT


def ended(monkeypatch) -> threading.Event:
    """Event that a monkeypatched os._exit sets, with the code in its attribute code."""
    event = threading.Event()

    def exit_(code: int) -> None:
        event.code = code  # ty: ignore[unresolved-attribute] - attribute for the test
        event.set()

    monkeypatch.setattr(os, "_exit", exit_)
    return event


def new_threads(start) -> list[threading.Thread]:
    """The threads that start() starts."""
    before = set(threading.enumerate())
    start()
    return [t for t in threading.enumerate() if t not in before]


def test_end_at_deadline_ends_with_4(monkeypatch):
    event = ended(monkeypatch)
    # Python waits at exit for each thread that is not a daemon, also after an uncaught error
    threads = new_threads(lambda: query_process.end_at(deadline_in(0.2)))
    assert [t.daemon for t in threads] == [True]
    assert not event.wait(0.05)
    assert event.wait(5)
    assert event.code == query_process.EXIT_DEADLINE  # ty: ignore[unresolved-attribute]


def test_end_when_closed_ends_with_5_after_end_of_input(monkeypatch):
    event = ended(monkeypatch)
    read_end, write_end = os.pipe()
    with os.fdopen(read_end, "rb") as stdin:
        threads = new_threads(lambda: query_process.end_when_closed(stdin))
        os.write(write_end, b"rest")
        os.close(write_end)
        assert event.wait(5)
    assert [t.daemon for t in threads] == [True]
    assert event.code == query_process.EXIT_CLOSED  # ty: ignore[unresolved-attribute]


# The child process as understander-mcp starts it


def start(cwd, env=None) -> subprocess.Popen:
    return subprocess.Popen(  # noqa: S603 - the command of understander-mcp
        QUERY_COMMAND,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def answer(child: subprocess.Popen, job: dict, data: bytes) -> tuple[int, bytes]:
    """Exit code and output of the child, with the standard input open until it ends."""
    assert child.stdin is not None
    assert child.stdout is not None
    child.stdin.write(query_process.request(job, len(data), deadline_in(60)) + data)
    child.stdin.flush()
    output = child.stdout.read()
    code = child.wait(30)
    child.stdin.close()
    return code, output


def test_child_with_open_input_answers_completely_and_ends_with_0(read_project, run):
    query = "SELECT ?t WHERE { <A11Y/BR-02> u:title ?t }"
    code, output = answer(start(read_project), *job_for(read_project, query))
    assert code == 0
    head, _, body = output.partition(b"\n")
    assert json.loads(head)["bytes"] == len(body)
    assert body.decode("utf-8") == run(read_project, "ask", query, "--json").out


def test_child_ends_with_3_when_input_ends_during_graph(read_project):
    job, data = job_for(read_project, "ASK { ?s ?p ?o }")
    child = start(read_project)
    request = query_process.request(job, len(data), deadline_in(60)) + data[:100]
    _out, _err = child.communicate(request, timeout=30)
    assert child.returncode == query_process.EXIT_INPUT


def test_child_ends_with_5_when_input_closes_during_query(read_project):
    job, data = job_for(read_project, SLOW)
    child = start(read_project)
    assert child.stdin is not None
    child.stdin.write(query_process.request(job, len(data), deadline_in(60)) + data)
    child.stdin.flush()
    # The pipe keeps the written bytes after the close: the child reads the whole request, and
    # only then does the end of the input reach it, while the query runs
    child.stdin.close()
    assert child.wait(10) == query_process.EXIT_CLOSED


def test_child_ends_with_4_at_deadline_during_query(read_project):
    job, data = job_for(read_project, SLOW)
    child = start(read_project)
    assert child.stdin is not None
    child.stdin.write(query_process.request(job, len(data), deadline_in(1)) + data)
    child.stdin.flush()
    assert child.wait(10) == query_process.EXIT_DEADLINE
    child.stdin.close()


def test_child_loads_no_yaml_py_from_project_or_pythonpath(read_project, tmp_path):
    # A yaml.py that wrote the marker on import would stand before PyYAML in sys.path
    marker = tmp_path / "marker"
    fake = f"open({str(marker)!r}, 'w').close()\nraise ImportError('fake yaml')\n"
    (read_project / "yaml.py").write_text(fake, encoding="utf-8")
    folder = tmp_path / "path"
    folder.mkdir()
    (folder / "yaml.py").write_text(fake, encoding="utf-8")
    child = start(read_project, env={**os.environ, "PYTHONPATH": str(folder)})
    code, output = answer(child, *job_for(read_project, "ASK { ?s ?p ?o }"))
    assert code == 0
    assert output.startswith(b'{"error": null')
    assert not marker.exists()
