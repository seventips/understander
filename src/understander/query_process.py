"""Child process of understander-mcp that runs one query or one tool.

understander-mcp starts it with sys.executable -I -m understander.query_process for each call of a
tool besides read and explain. Its standard input carries a header line with the deadline and the
lengths in bytes, then the job and, for ask_sparql and the team commands, graph.ttl as the server
holds it. For a query the child loads the graph and runs the query with the code of ask. For the
other tools it reads understander.yml, the index and graph.ttl itself and runs the tool with the
code of understander.tools. It writes a line with the outcome, the length of the result and the
length of each of its parts, and then the parts: the warnings and the text of the result.

Two threads end the child with os._exit: one at the deadline, also while the input arrives, the
other when the standard input closes after the transfer. So the child also ends when the server
ends without cleaning up. The server keeps the standard input open until the child has ended.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import BinaryIO

import pyoxigraph as ox

from understander import graph, i18n, tools
from understander.config import OutsideError, parse
from understander.core import CommandError, load_config, result_as_json
from understander.project import language

# Exit codes of the child besides 0, 1 for an unexpected error as with Python itself
EXIT_FAILED = 1
EXIT_INPUT = 3
EXIT_DEADLINE = 4
EXIT_CLOSED = 5
# Longest header line that the child reads
HEADER_LIMIT = 1024
CHUNK = 64 * 1024


def request(job: dict, size: int, deadline: int) -> bytes:
    """Header line and job for the standard input, followed by graph.ttl with size bytes.

    deadline is a value of time.monotonic_ns(), whose clock is the same for all processes under
    macOS and Windows.
    """
    data = json.dumps(job, ensure_ascii=False).encode("utf-8")
    header = {"deadline": deadline, "job": len(data), "graph": size}
    return json.dumps(header).encode("ascii") + b"\n" + data


def main() -> None:
    stdin = sys.stdin.buffer
    try:
        header = read_header(stdin)
        end_at(header["deadline"])
        job, data = read_job(stdin, header)
    except (ValueError, KeyError, TypeError, EOFError):
        os._exit(EXIT_INPUT)
    end_when_closed(stdin)
    try:
        answer = respond(job, data)
    except BaseException:  # noqa: BLE001 - the traceback goes to the log of the server
        # Also Ctrl+C and SystemExit end the child without a result. os._exit, because the
        # thread on the standard input would abort the end of Python.
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(EXIT_FAILED)
    output = sys.stdout.buffer
    output.write(answer)
    output.flush()
    os._exit(0)


def read_header(stream: BinaryIO) -> dict:
    """The header line of the request. Raises ValueError for a line that is not JSON."""
    return json.loads(stream.readline(HEADER_LIMIT))


def read_job(stream: BinaryIO, header: dict) -> tuple[dict, bytes]:
    """The job and graph.ttl after the header line, with the lengths that the header names.

    Raises ValueError, KeyError, TypeError or EOFError for an input that does not fit the header.
    """
    job = json.loads(_read(stream, header["job"]))
    return job, _read(stream, header["graph"])


def respond(job: dict, data: bytes) -> bytes:
    """The output for the server: a line with the outcome, the length of the result and the
    length of each of its parts, then the parts."""
    if "tool" in job:
        outcome, texts = run_tool(job)
    else:
        outcome, text = run(job, data)
        texts = [text]
    parts = [text.encode("utf-8") for text in texts]
    body = b"".join(parts)
    head = {**outcome, "bytes": len(body), "parts": [len(part) for part in parts]}
    return json.dumps(head).encode("ascii") + b"\n" + body


def run(job: dict, data: bytes) -> tuple[dict, str]:
    """Outcome and text of the query in job on the graph in data, as ask --json prints it.

    The outcome names the error that the server turns into the message of the command.
    """
    config = parse({"iri": job["iri"]})
    store = graph.load(data)
    substitutions: graph.Substitutions = {
        ox.Variable(name): ox.NamedNode(value["iri"])
        if "iri" in value
        else ox.Literal(value["text"])
        for name, value in job["substitutions"].items()
    }
    max_bytes = job["max_bytes"]
    try:
        result = graph.answer(
            store,
            config,
            job["query"],
            timeout=0,
            max_rows=job["max_rows"],
            max_bytes=max_bytes,
            substitutions=substitutions or None,
        )
    except (
        SyntaxError,
        graph.ServiceError,
        graph.TooManyError,
        graph.TooLargeError,
        RuntimeError,
    ) as e:
        return _failure(e), ""
    text = result_as_json(config, result)
    if max_bytes and len(text.encode("utf-8")) > max_bytes:
        return {"error": "too-large"}, ""
    return {"error": None}, text


def run_tool(job: dict) -> tuple[dict, list[str]]:
    """Outcome and texts of the tool in job, as understander.tools.run returns them.

    The outcome names the message of the command for an error, and the error itself for an
    unexpected one, whose traceback goes to the standard error for the log of the server.
    """
    project = Path(job["project"])
    i18n.activate(language(project))
    # JSON has no tuples; the tools take a list of texts as a tuple, as the server passes it
    values = {
        name: tuple(value) if isinstance(value, list) else value
        for name, value in job["values"].items()
    }
    try:
        config = load_config(project)
        store, index, warnings = tools.current(project, config)
        texts = tools.run(
            project, job["tool"], values, (store, config, index, warnings), job["max_bytes"]
        )
    except (CommandError, OutsideError) as e:
        return {"error": "command", "detail": str(e)}, []
    except OSError as e:
        # File errors of the system, such as a file locked by another program
        return {"error": "command", "detail": f"understander: {e}"}, []
    except Exception as e:  # noqa: BLE001 — an error result instead of the end of the process
        traceback.print_exc()
        return {"error": "failed", "detail": str(e)}, []
    return {"error": None}, texts


def _failure(error: Exception) -> dict:
    """Outcome for an error of the query."""
    if isinstance(error, SyntaxError):
        return {"error": "syntax", "detail": str(error)}
    if isinstance(error, graph.ServiceError):
        return {"error": "service"}
    if isinstance(error, graph.TooManyError):
        return {"error": "too-many", "triples": error.triples}
    if isinstance(error, graph.TooLargeError):
        return {"error": "too-large"}
    # pyoxigraph checks the substitutions before it evaluates the query
    return {"error": "substitution", "detail": str(error)}


def _read(stream: BinaryIO, size: int) -> bytes:
    """Exactly size bytes. Raises EOFError if the input ends before."""
    parts: list[bytes] = []
    left = size
    while left:
        part = stream.read(min(left, CHUNK))
        if not part:
            raise EOFError
        parts.append(part)
        left -= len(part)
    return b"".join(parts)


def end_at(deadline: int) -> None:
    """End the process at the deadline, a value of time.monotonic_ns()."""

    def wait() -> None:
        while (left := deadline - time.monotonic_ns()) > 0:
            time.sleep(left / 1e9)
        os._exit(EXIT_DEADLINE)

    threading.Thread(target=wait, daemon=True).start()


def end_when_closed(stdin: BinaryIO) -> None:
    """End the process when the server closes the standard input or ends."""

    def wait() -> None:
        while stdin.read(CHUNK):
            pass
        os._exit(EXIT_CLOSED)

    threading.Thread(target=wait, daemon=True).start()


if __name__ == "__main__":
    main()
