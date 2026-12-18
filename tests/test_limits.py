"""Limits of read and ask and the comparison of a file with the index."""

import hashlib
import json
import os
import threading
import time
from pathlib import Path

import pyoxigraph as ox
import pytest

from understander import extract, graph
from understander.config import parse

RAW = "wiki/concepts/raw"
MIB = 1024 * 1024
# Runs some seconds on the graph of the demo project: 761 x 761 triples x 18 titles x 10
SLOW = (
    "SELECT (COUNT(*) AS ?n) WHERE { ?a ?b ?c . ?d ?e ?f . ?g u:title ?t . "
    "VALUES ?k { 1 2 3 4 5 6 7 8 9 10 } }"
)
HUNDRED = " ".join(str(i) for i in range(100))
# 100 x 100 values give 10,000 rows, the branch after UNION one more
ROWS = f"VALUES ?a {{ {HUNDRED} }} VALUES ?b {{ {HUNDRED} }} BIND(?a * 100 + ?b AS ?i)"
TOO_MANY_ROWS = (
    "The result has more than {n} rows. `understander ask` prints no result. Add LIMIT to the "
    "query or set another limit with --max-rows.\n"
)


@pytest.fixture
def read_project(project, run):
    run(project, "read")
    return project


def select(*, extra: bool) -> str:
    if extra:
        return f"SELECT ?i WHERE {{ {{ {ROWS} }} UNION {{ BIND(-1 AS ?i) }} }}"
    return f"SELECT ?i WHERE {{ {ROWS} }}"


def construct(*, extra: bool) -> str:
    where = f"{{ {ROWS} }} UNION {{ BIND(-1 AS ?i) }}" if extra else ROWS
    return f"CONSTRUCT {{ <n> u:number ?i }} WHERE {{ {where} }}"


def markdown_file(path, size: int) -> None:
    """Markdown file with exactly size bytes in lines of 64 bytes."""
    head = b"# Big\n\n"
    body = (b"x" * 63 + b"\n") * ((size - len(head)) // 64)
    path.write_bytes(head + body + b"x" * (size - len(head) - len(body)))
    assert path.stat().st_size == size


def set_max_file_size(project, value: str) -> None:
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8") + f"max_file_size_mib: {value}\n"
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.mark.parametrize(
    ("size", "setting", "read"),
    [
        (MIB, None, True),
        (MIB + 1, None, False),
        (MIB + 1, "2", True),
        (2 * MIB + 1, "2", False),
        (2 * MIB + 1, "0", True),
    ],
)
def test_read_reads_file_up_to_limit_of_max_file_size_mib(project, run, size, setting, read):
    if setting is not None:
        set_max_file_size(project, setting)
    markdown_file(project / RAW / "big.md", size)
    assert run(project, "read").code == 0
    # The title from the first line shows that the file was read, not only its first byte
    found = run(project, "ask", f'ASK {{ <doc/{RAW}/big> u:title "Big" }}').out == "true\n"
    lines = [line for line in run(project, "check").out.splitlines() if "big.md" in line]
    assert found == read
    if read:
        assert lines == []
    else:
        [line] = lines
        assert line.startswith(f"E-FILE-SIZE {RAW}/big.md:1 ")
        limit = int(setting or 1) * MIB
        assert f" {size} " in line
        assert f" {limit} " in line
        assert "max_file_size_mib" in line


class RecordedFile:
    """File that records the size argument of each call of read."""

    def __init__(self, file, sizes: list) -> None:
        self.file = file
        self.sizes = sizes

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.file.close()

    def read(self, size: int = -1) -> bytes:
        self.sizes.append(size)
        return self.file.read(size)

    def fileno(self) -> int:
        return self.file.fileno()


def test_read_file_over_limit_keeps_one_byte_more_than_limit_and_hashes_all(tmp_path, monkeypatch):
    # A file of some GB would otherwise be read into memory completely
    path = tmp_path / "big.md"
    content = b"x" * 100
    path.write_bytes(content)
    sizes = []
    open_ = Path.open
    monkeypatch.setattr(Path, "open", lambda *a, **k: RecordedFile(open_(*a, **k), sizes))
    raw, state = extract.read_file("big.md", path, 10)
    assert raw == content[:11]
    # The rest is read in parts only for the checksum
    assert sizes == [11, extract.CHUNK, extract.CHUNK]
    assert (state.size, state.sha256) == (100, hashlib.sha256(content).hexdigest())
    with pytest.raises(extract.FileTooLargeError) as error:
        extract.file_text(raw, state.size, 10)
    assert error.value.size == 100


def test_read_of_file_over_limit_keeps_one_byte_more_than_limit(project, run, monkeypatch):
    markdown_file(project / RAW / "big.md", 2 * MIB)
    kept = {}
    read_file = extract.read_file

    def recorded(rel, path, limit):
        raw, state = read_file(rel, path, limit)
        kept[rel] = len(raw)
        return raw, state

    monkeypatch.setattr(extract, "read_file", recorded)
    run(project, "read")
    assert kept[f"{RAW}/big.md"] == MIB + 1


@pytest.mark.parametrize(("value", "shown"), [("-1", "-1"), ("1.5", "1.5"), ('"2"', "'2'")])
def test_read_with_max_file_size_mib_not_a_whole_number_ends_with_2(project, run, value, shown):
    set_max_file_size(project, value)
    result = run(project, "read")
    assert result.code == 2
    assert "max_file_size_mib" in result.err
    assert f"is {shown}." in result.err


def test_ask_with_query_longer_than_timeout_ends_with_2(read_project, run):
    start = time.monotonic()
    result = run(read_project, "ask", "--timeout", "1", SLOW)
    assert time.monotonic() - start < 10
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        "The query did not finish within 1 second. Simplify it or set another limit with "
        "--timeout.\n"
    )


@pytest.mark.parametrize(("seconds", "unit"), [("1", "second"), ("2", "seconds")])
def test_ask_over_timeout_names_limit_in_singular_or_plural(
    read_project, run, monkeypatch, seconds, unit
):
    def time_up(_seconds, _function):
        raise graph.TimeLimitError

    monkeypatch.setattr(graph, "within", time_up)
    result = run(read_project, "ask", "--timeout", seconds, "ASK { ?s ?p ?o }")
    message = (
        f"The query did not finish within {seconds} {unit}. Simplify it or set another limit "
        "with --timeout.\n"
    )
    assert (result.code, result.err) == (2, message)


@pytest.mark.parametrize("seconds", ["0", "60"])
def test_ask_with_timeout_of_zero_or_more_runs_query(read_project, run, seconds):
    assert run(read_project, "ask", "--timeout", seconds, "ASK { ?s ?p ?o }").out == "true\n"


@pytest.mark.parametrize("option", ["--timeout", "--max-rows"])
@pytest.mark.parametrize("value", ["-1", "x", "1.5", ""])
def test_ask_with_limit_not_a_whole_number_ends_with_2(read_project, run, capsys, option, value):
    with pytest.raises(SystemExit) as info:
        run(read_project, "ask", option, value, "ASK { ?s ?p ?o }")
    assert info.value.code == 2
    assert f"'{value}' is not a whole number of 0 or more" in capsys.readouterr().err


def test_ask_with_10000_rows_prints_them(read_project, run):
    result = run(read_project, "ask", select(extra=False))
    assert result.code == 0
    assert len(result.out.splitlines()) == 2 + 10_000


def test_ask_with_10001_rows_ends_with_2_without_result(read_project, run):
    result = run(read_project, "ask", select(extra=True))
    assert (result.code, result.out) == (2, "")
    assert result.err == TOO_MANY_ROWS.format(n=10000)


# 27 million rows
MANY_ROWS = "SELECT * WHERE { %s }" % " ".join(  # noqa: UP031 - braces of SPARQL
    f"VALUES ?{name} {{ {' '.join(str(i) for i in range(300))} }}" for name in "abc"
)


def test_ask_with_max_rows_and_more_rows_ends_with_2(read_project, run):
    # --timeout ends a call that reads all rows, graph.answer counts the rows it reads
    result = run(read_project, "ask", "--max-rows", "10", "--timeout", "5", MANY_ROWS)
    assert (result.code, result.out) == (2, "")
    assert result.err == TOO_MANY_ROWS.format(n=10)


class CountedRows:
    """Result of a SELECT query that counts the rows read from it in read[0]."""

    def __init__(self, result: ox.QuerySolutions, read: list[int]) -> None:
        self.result = result
        self.variables = result.variables
        self.read = read

    def __iter__(self):
        for row in self.result:
            self.read[0] += 1
            yield row


def test_answer_with_max_rows_reads_one_row_over_limit(monkeypatch):
    # graph.answer runs the query in a thread, and pyoxigraph releases a result only in the
    # thread that created it. The test therefore keeps only the number of rows read.
    read = [0]
    query = graph.query
    monkeypatch.setattr(graph, "query", lambda *args: CountedRows(query(*args), read))
    config = parse({"iri": {"base": "http://x/", "vocabulary": "http://x/o#"}})
    with pytest.raises(graph.TooManyError):
        graph.answer(ox.Store(), config, MANY_ROWS, timeout=0, max_rows=10)
    assert read == [11]


@pytest.mark.parametrize(
    ("max_rows", "max_bytes", "error"),
    [
        # The literals of the three rows have exactly max_bytes bytes
        (0, 3, None),
        (0, 2, graph.TooLargeError),
        # The two rows that answer reads for max_rows 1 fit into max_bytes, the third would not
        (1, 2, graph.TooManyError),
    ],
)
def test_answer_adds_up_bytes_of_literals_of_rows_read(max_rows, max_bytes, error):
    config = parse({"iri": {"base": "http://x/", "vocabulary": "http://x/o#"}})
    query = 'SELECT ?x WHERE { VALUES ?x { "a" "b" "c" } }'

    def answer():
        return graph.answer(
            ox.Store(), config, query, timeout=0, max_rows=max_rows, max_bytes=max_bytes
        )

    if error is None:
        result = answer()
        assert isinstance(result, graph.Solutions)
        assert len(result.rows) == 3
    else:
        with pytest.raises(error):
            answer()


def test_ask_with_max_rows_0_prints_all_rows(read_project, run):
    result = run(read_project, "ask", "--max-rows", "0", select(extra=True))
    assert result.code == 0
    assert len(result.out.splitlines()) == 2 + 10_001


def test_ask_json_with_10000_rows_prints_them(read_project, run):
    result = run(read_project, "ask", "--json", select(extra=False))
    assert len(json.loads(result.out)["results"]["bindings"]) == 10_000


@pytest.mark.parametrize(
    ("limit", "message"),
    [
        ("1", "The result has more than 1 row."),
        ("2", "The result has more than 2 rows."),
    ],
)
def test_ask_with_max_rows_names_limit_in_singular_or_plural(read_project, run, limit, message):
    query = "SELECT ?i WHERE { VALUES ?i { 1 2 3 } }"
    result = run(read_project, "ask", "--max-rows", limit, query)
    assert result.code == 2
    assert result.err.startswith(message + " ")


def test_ask_construct_with_10000_triples_prints_them(read_project, run):
    result = run(read_project, "ask", construct(extra=False))
    assert result.code == 0
    store = ox.Store()
    store.load(result.out, format=ox.RdfFormat.TURTLE, base_iri="https://example.org/")
    assert len(store) == 10_000


@pytest.mark.parametrize(("limit", "noun"), [("10000", "triples"), ("1", "triple")])
def test_ask_construct_over_max_rows_ends_with_2_without_result(read_project, run, limit, noun):
    result = run(read_project, "ask", "--max-rows", limit, construct(extra=True))
    assert (result.code, result.out) == (2, "")
    assert result.err == (
        f"The result has more than {limit} {noun}. `understander ask` prints no result. Add LIMIT "
        "to the query or set another limit with --max-rows.\n"
    )


def test_ask_ask_query_has_no_row_limit(read_project, run):
    query = f"ASK {{ {{ {ROWS} }} UNION {{ BIND(-1 AS ?i) }} }}"
    assert run(read_project, "ask", "--max-rows", "1", query).out == "true\n"


def large(size: int) -> str:
    """Query with one row whose value has size bytes."""
    return f'SELECT ?x WHERE {{ BIND("{"x" * size}" AS ?x) }}'


def too_large(limit: int, command: str = "ask") -> str:
    noun = "byte" if limit == 1 else "bytes"
    return (
        f"The result is larger than {limit} {noun}. `understander {command}` prints no result. "
        "Query fewer columns or shorter values, add LIMIT to the query if it has too many "
        "matches, or set another limit with --max-output-bytes.\n"
    )


def test_ask_over_4_mib_ends_with_2_without_result(read_project, run):
    result = run(read_project, "ask", large(4 * MIB))
    assert (result.code, result.out, result.err) == (2, "", too_large(4 * MIB))


@pytest.mark.parametrize("limit", ["0", str(5 * MIB)])
def test_ask_over_4_mib_with_max_output_bytes_0_or_higher_prints_result(read_project, run, limit):
    result = run(read_project, "ask", "--max-output-bytes", limit, large(4 * MIB))
    assert (result.code, result.err) == (0, "")
    assert len(result.out.encode("utf-8")) > 4 * MIB


@pytest.mark.parametrize("as_json", [False, True])
def test_ask_with_max_output_bytes_counts_bytes_of_output(read_project, run, as_json):
    # ä has two bytes in UTF-8. The output with its frame is longer than the value.
    query = 'SELECT ?x WHERE { BIND("ää" AS ?x) }'
    options = ["--json"] if as_json else []
    size = len(run(read_project, "ask", *options, query).out.encode("utf-8"))
    result = run(read_project, "ask", *options, "--max-output-bytes", str(size), query)
    assert (result.code, result.err) == (0, "")
    result = run(read_project, "ask", *options, "--max-output-bytes", str(size - 1), query)
    assert (result.code, result.out, result.err) == (2, "", too_large(size - 1))


def test_ask_over_max_output_bytes_and_max_rows_names_byte_limit(read_project, run):
    # ask counts the bytes while it reads the rows and stops at the first title over the limit
    query = "SELECT ?t WHERE { ?d u:title ?t }"
    result = run(read_project, "ask", "--max-rows", "1", "--max-output-bytes", "5", query)
    assert (result.code, result.out, result.err) == (2, "", too_large(5))


def test_ask_with_max_output_bytes_1_names_limit_in_singular(read_project, run):
    result = run(read_project, "ask", "--max-output-bytes", "1", "ASK { ?s ?p ?o }")
    assert (result.code, result.err) == (2, too_large(1))


def test_team_command_over_max_output_bytes_ends_with_2_without_result(read_project, run):
    commands = read_project / ".understander" / "commands"
    commands.mkdir(parents=True, exist_ok=True)
    query = "# description: All titles\nSELECT ?t WHERE { ?d u:title ?t }\n"
    (commands / "titles.rq").write_text(query, encoding="utf-8")
    assert run(read_project, "titles").code == 0
    result = run(read_project, "titles", "--max-output-bytes", "10")
    assert (result.code, result.out, result.err) == (2, "", too_large(10, "titles"))


def test_results_json_equals_json_of_pyoxigraph():
    store = ox.Store()
    s = ox.NamedNode("http://x/s")
    objects = [
        ox.Literal("tab\tnew\nline\rcr"),
        ox.Literal('quote"' + chr(92)),
        ox.Literal("\x1b\x7f\x9b\x00"),
        ox.Literal("hallo", language="de"),
        ox.Literal("1", datatype=ox.NamedNode("http://www.w3.org/2001/XMLSchema#integer")),
        ox.NamedNode("http://x/o%20a"),
        ox.BlankNode("b1"),
    ]
    for i, o in enumerate(objects):
        store.add(ox.Quad(s, ox.NamedNode(f"http://x/p{i}"), o))
    query = "SELECT ?p ?o ?none WHERE { ?s ?p ?o OPTIONAL { ?s <http://x/q> ?none } } ORDER BY ?p"
    config = parse(
        {
            "iri": {"base": "http://x/", "vocabulary": "http://x/o#"},
            "document_types": {"page": {"path": "notes", "label": "Page"}},
        }
    )
    answer = graph.answer(store, config, query, timeout=0, max_rows=0)
    assert isinstance(answer, graph.Solutions)
    direct = store.query(query).serialize(format=ox.QueryResultsFormat.JSON)
    assert graph.results_json(answer) == direct


def test_within_raises_error_of_function_in_caller():
    def fail():
        raise SyntaxError("broken")

    with pytest.raises(SyntaxError, match="broken"):
        graph.within(5, fail)


@pytest.mark.parametrize("seconds", [0, 1])
def test_within_with_or_without_limit_returns_result_in_time(seconds):
    def slow():
        time.sleep(0.3)
        return 7

    assert graph.within(seconds, slow) == 7


def test_within_without_limit_waits_in_steps_of_wait_step(monkeypatch):
    # Steps of WAIT_STEP let Ctrl+C end the wait without the main thread keeping a core busy
    joined = threading.Event()
    timeouts = []

    class Recorded(threading.Thread):
        def join(self, timeout=None):
            timeouts.append(timeout)
            joined.set()
            super().join(timeout)

    monkeypatch.setattr(threading, "Thread", Recorded)
    assert graph.within(0, lambda: joined.wait(10)) is True
    assert set(timeouts) == {graph.WAIT_STEP}


def test_within_after_time_limit_leaves_no_thread_that_keeps_process_alive():
    # At exit, Python waits for each thread that is not a daemon
    release = threading.Event()
    with pytest.raises(graph.TimeLimitError):
        graph.within(1, lambda: release.wait(10))
    try:
        main = threading.main_thread()
        assert [t for t in threading.enumerate() if not t.daemon and t is not main] == []
    finally:
        release.set()


def test_check_with_content_changed_at_same_size_and_time_gives_no_warning(read_project, run):
    # Size and modification time decide whether the content is compared
    path = read_project / RAW / "accessibility-concept.md"
    before = path.stat()
    content = path.read_bytes()
    assert b"a" in content
    path.write_bytes(content.replace(b"a", b"b", 1))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert path.stat().st_size == before.st_size
    assert run(read_project, "check").err == ""


def test_check_with_content_changed_at_same_size_and_other_time_warns(read_project, run):
    path = read_project / RAW / "accessibility-concept.md"
    before = path.stat()
    path.write_bytes(path.read_bytes().replace(b"a", b"b", 1))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    assert f"  changed: {RAW}/accessibility-concept.md\n" in run(read_project, "check").err
