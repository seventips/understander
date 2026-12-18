"""Query the installed MCP server from the repository root after reading the household example."""

import json
import sys
import sysconfig
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.types import TextContent


async def check() -> None:
    executable = "understander-mcp.exe" if sys.platform == "win32" else "understander-mcp"
    server = StdioServerParameters(
        command=str(Path(sysconfig.get_path("scripts")) / executable),
        cwd="testsuite/examples/household/documentation",
    )
    with anyio.fail_after(60):
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            result = await client.call_tool("ask_sparql", {"query": "ASK { ?s ?p ?o }"})
    if result.is_error or len(result.content) != 1:
        raise RuntimeError(f"MCP query failed: {result.content}")
    item = result.content[0]
    if not isinstance(item, TextContent) or json.loads(item.text).get("boolean") is not True:
        raise RuntimeError(f"Expected a true ASK result, got {item}")


if __name__ == "__main__":
    anyio.run(check)
