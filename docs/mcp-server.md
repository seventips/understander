# MCP server

The server needs understander with its optional package `mcp`:

```sh
pipx install "understander[mcp]"
```

Without this package, `understander-mcp` ends with exit code 2 and names this command with `--force`.

`understander-mcp` makes understander available to AI agents through the Model Context Protocol (MCP). Each command except `join`, `create-folders` and `teach-agents` becomes a tool with the same name, `ask` becomes `ask_sparql`, and each command of your team becomes a tool with its parameters. A tool returns what the command prints with `--json`. An error comes back as an error result with the message of the command. The warning about changed documents, the sentence of `why` and `what-if` without a step, the sentence of `what-if` about its levels and the note of `path` without a path come as a text of their own before the result. For `path`, the note gives the `id` and `depth` with which the tool `about` shows the other end. If no tree of `about` shows it, the note gives the `id` with which `about` shows all relationships.

| Tool                    | Arguments                                                                                                                       |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `list`                  | `type`, `namespace`, `owner` and `tag` as lists, `group_by`                                                                     |
| `search`                | `term`, and `type`, `namespace` and `tag` as lists                                                                              |
| `about`                 | `id`, `depth`, `relation` and `tag` as lists                                                                                    |
| `why`, `what-if`        | `id`, `depth`, `tag` as a list                                                                                                  |
| `path`                  | `from`, `to`, `depth`, `tag` as a list                                                                                          |
| `status`                | `show` and `tag` as lists                                                                                                       |
| `stats`                 | `tag` as a list                                                                                                                 |
| `ask_sparql`            | `query`, `timeout`, `max_rows`                                                                                                  |
| A command of your team  | Its parameters, `timeout`, `max_rows`                                                                                           |
| `visualize`             | `id`, `why`, `what_if`, `with_bindings`, `namespace`, `type` and `tag` as lists, `depth`, `relation` as a list                  |
| `explain`               | `key`, and `types`, `relations`, `registry` and `syntax`, each `true` or `false`                                                |
| `read`, `check`, `tags` | none                                                                                                                            |

`id` without `*`, `why`, `what_if`, `from`, `to` and the arguments of your team's commands that name a document take the name of its file too, as with `about`, and `#^` for a block, and `relation` and `key` take the field name of a relation. `timeout` defaults to 60 seconds and must be at least 1 on the MCP server. The CLI also accepts `--timeout 0` for an unlimited duration. `max_rows` defaults to 10,000 and accepts 0 for unlimited rows. `depth` is 1 by default for `about` and the view `id` of `visualize`, and 20 for the others, as with the commands. The limit of 4 MiB for the size of a result applies to each tool and has no argument.

Each tool except `read` and `explain` runs in a child process of the server, and at most two of them run at the same time. `ask_sparql` and a command of your team end after the seconds in `timeout`, the other tools 60 seconds after the call. A tool that reaches its limit returns an error that names the command with which `understander` prints the result in the project folder.

For an invalid query, `ask_sparql` gives the message of `ask --verbose`, so your agent sees what the SPARQL parser expected and can correct its query.

The server works in the folder that the agent starts it in, so start your agent in the project folder and run `understander read` there first. With `understander-mcp --config FILE`, the server works in the project of that `understander.yml`. Each tool answers from the graph of the last `read`. For `ask_sparql` and the commands of your team, the server keeps the graph in memory and loads it again after each `read`. It reads the commands of your team when it starts, so restart it after you add or change one.

## Set up the server

Claude Code reads `.mcp.json` in the project folder. Add this entry:

```json
{
  "mcpServers": {
    "understander": {
      "command": "understander-mcp"
    }
  }
}
```

Claude Code asks once per project whether to use the servers from `.mcp.json`. To use understander in all your projects, add the server for your user instead:

```sh
claude mcp add --scope user understander -- understander-mcp
```

In the project folder, `claude mcp list` shows whether Claude Code reaches the server, with the line `understander: understander-mcp - ✔ Connected`. Until you approve the servers from `.mcp.json`, the line ends with ``⏸ Pending approval (run `claude` to approve)``.

In VS Code with the Copilot harness, choose the workspace-root `.mcp.json` configuration. For the older Local harness, follow the [VS Code configuration guidance](https://code.visualstudio.com/docs/agent-customization/mcp-servers#_choose-a-configuration-destination). Open the project folder in VS Code and add `type` and `tools` to the entry. Claude Code reads this form as well:

```json
{
  "mcpServers": {
    "understander": {
      "type": "stdio",
      "command": "understander-mcp",
      "tools": ["*"]
    }
  }
}
```

Codex reads `.codex/config.toml` in a project you trust, or `~/.codex/config.toml` for all your projects. It starts the server in the folder you start Codex in.

```toml
[mcp_servers.understander]
command = "understander-mcp"
```
