"""Run times of understander on a project folder.

    uv run bench/measure.py FOLDER --what-if ID --why ID [--path FROM TO] [--search WORD]
        [--runs 5]

FOLDER is a project, for example from bench/generate.py. The script runs read first, so the
folder needs no graph from an earlier read. Each value of a command is the median of RUNS calls
of understander with the start of the process and the comparison of the files. ask
counts all triples. what-if, visualize --what-if and visualize --what-if --with-bindings show
the ID after --what-if, visualize --why shows the ID after --why. status runs without --show
and with all topics. path and search run with the values of --path and --search, if given. The
MCP server starts RUNS times. ready is the time until the answer to initialize. Then follow one
call of ask_sparql with the query of ask and one call of what-if. Memory is the highest
resident size of the process of ask, check, status with all topics, path and search. Python has
no module resource under Windows, so the memory stays out there. The parts in one process and
the size of the views come from the process of this script.

Prints the values as JSON: times in seconds, memory in MB.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters

from understander import cache, cli, status, views, visualize

COUNT = "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"
# understander and understander-mcp of the environment that runs this script
BIN = Path(sys.executable).parent
SUFFIX = ".exe" if os.name == "nt" else ""
# Highest resident size of the child process, in bytes under macOS and in KiB under Linux
RSS = (
    "import resource, subprocess, sys; subprocess.run(sys.argv[1:], capture_output=True); "
    "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="project folder")
    parser.add_argument("--what-if", required=True, help="document for what-if")
    parser.add_argument("--why", required=True, help="document or part for visualize --why")
    parser.add_argument("--path", nargs=2, metavar=("FROM", "TO"), help="documents for path")
    parser.add_argument("--search", metavar="WORD", help="word for search")
    parser.add_argument("--runs", type=int, default=5, help="calls per value")
    args = parser.parse_args()
    folder = args.folder.resolve()
    commands = {
        "read": ["read"],
        "check": ["check"],
        "what-if": ["what-if", args.what_if],
        "ask": ["ask", COUNT],
        "visualize": ["visualize"],
        "status": ["status"],
        "status with all topics": ["status", "--show", ",".join(status.TOPICS)],
    }
    if args.path:
        commands["path"] = ["path", *args.path]
    if args.search:
        commands["search"] = ["search", "--", args.search]
    values: dict[str, object] = {
        name: round(median(lambda a=command: call(folder, *a), args.runs), 3)
        for name, command in commands.items()
    }
    if os.name != "nt":
        for name in ("ask", "check", "status with all topics", "path", "search"):
            if name in commands:
                values[f"memory {name}"] = memory(folder, *commands[name])
    values |= anyio.run(server, folder, args.what_if, args.runs)
    values |= in_process(folder, args.what_if, args.runs)
    values["views"] = sizes(folder, args.what_if, args.why)
    print(json.dumps(values, indent=2))  # noqa: T201 - the result


def median(run: Callable[[], object], runs: int) -> float:
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        run()
        times.append(time.perf_counter() - start)
    return statistics.median(times)


def call(folder: Path, *args: str) -> str:
    """Output of understander. Exit code 1 means findings of check and counts as success."""
    result = subprocess.run(  # noqa: S603 - understander of this environment
        [BIN / f"understander{SUFFIX}", *args],
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode not in {0, 1}:
        sys.exit(f"understander {' '.join(args)}: exit code {result.returncode}\n{result.stderr}")
    return result.stdout


def memory(folder: Path, *args: str) -> float:
    result = subprocess.run(  # noqa: S603 - Python and understander of this environment
        [sys.executable, "-c", RSS, BIN / f"understander{SUFFIX}", *args],
        cwd=folder,
        capture_output=True,
        text=True,
        check=True,
    )
    unit = 1 if sys.platform == "darwin" else 1024
    return round(int(result.stdout) * unit / 1e6)


async def server(folder: Path, what_if: str, runs: int) -> dict[str, float]:
    ready, first, tool = [], [], []
    parameters = StdioServerParameters(command=str(BIN / f"understander-mcp{SUFFIX}"), cwd=folder)
    for _ in range(runs):
        start = time.perf_counter()
        async with Client(parameters) as client:
            ready.append(time.perf_counter() - start)
            for times, name, arguments in (
                (first, "ask_sparql", {"query": COUNT}),
                (tool, "what-if", {"id": what_if}),
            ):
                start = time.perf_counter()
                result = await client.call_tool(name, arguments)
                times.append(time.perf_counter() - start)
                if result.is_error:
                    sys.exit(f"{name}: {result.content}")
    return {
        "mcp ready": round(statistics.median(ready), 3),
        "mcp first ask_sparql": round(statistics.median(first), 3),
        "mcp what-if": round(statistics.median(tool), 3),
    }


def in_process(folder: Path, what_if: str, runs: int) -> dict[str, float]:
    """Parts of a command in one process, in seconds."""
    config = cli.load_config(folder)
    index = cache.load_index(folder)
    start = time.perf_counter()
    store, _data = cache.read_graph(folder, index)
    load = time.perf_counter() - start
    model = views.Model(store, config)
    node = cli.find_node(store, config, what_if)
    everything = cli.View()
    parts = {
        "comparison": lambda: cache.changed_files(folder, config, index),
        "model": lambda: views.Model(store, config),
        "tree of what-if": lambda: views.what_if(model, node),
        "rules": lambda: cli.check_findings(store, config, index),
        "visualize": lambda: cli.make_picture(
            store, config, model, visualize.Details(store, model), everything
        ),
    }
    values = {"in process: read graph.ttl": round(load, 3)}
    for name, part in parts.items():
        values[f"in process: {name}"] = round(median(part, runs), 3)
    return values


def sizes(folder: Path, what_if: str, why: str) -> dict[str, dict[str, int]]:
    """Documents, parts and edges of a view and the characters of its Mermaid text."""
    out = {}
    for name, args in {
        "id": [what_if],
        "why": ["--why", why],
        "what-if": ["--what-if", what_if],
        "with-bindings": ["--what-if", what_if, "--with-bindings"],
    }.items():
        picture = json.loads(call(folder, "visualize", *args, "--json"))
        out[name] = {
            "documents": len(picture["documents"]),
            "parts": len(picture["parts"]),
            "edges": len(picture["edges"]),
            "characters": len(call(folder, "visualize", *args)),
        }
    return out


if __name__ == "__main__":
    main()
