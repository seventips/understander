# Architecture

The C4 model in [architecture.dsl](architecture.dsl) describes understander in four views: system context, containers, components of the CLI and deployment on the workstation.

## System context

![System context](attachments/architecture-context.svg)

![Key](attachments/architecture-context-key.svg)

understander stands between the people and agents who write documents and the project documentation it reads. The project documentation is the Git working copy of a team with Markdown documents, `understander.yml` and the team commands. It belongs to the team, not to understander. The plugin documentation-workflow is a separate project that calls understander.

## Containers

![Containers](attachments/architecture-container.svg)

![Key](attachments/architecture-container-key.svg)

| Container | Task |
|---|---|
| `understander` | CLI with the 17 built-in commands and the team commands |
| `understander-mcp` | MCP server over stdio. It offers each command except `join`, `create-folders` and `teach-agents` as a tool. It runs `read` and `explain` itself and keeps the graph in memory for SPARQL queries and team commands. |
| Query process | Child process of `understander-mcp` with the module `query_process`. It runs one call of a tool other than `read` and `explain` with a time limit and a limit of 4 MiB for the result and ends afterwards, so that a long call does not block the server. At most two query processes run at the same time. |
| Local cache | `.understander/local/` in the project folder with `graph.ttl`, the index `index.sqlite` and a `.gitignore` that makes Git skip the folder |

Both applications come from the same Python package and use the same modules. `pyproject.toml` creates two entry points for them.

## Components of the CLI

![Components](attachments/architecture-components.svg)

![Key](attachments/architecture-components-key.svg)

The components are the modules under `src/understander/`, with the package `cli` as one component. `cli` runs the commands through `core` and formats their results with `views`, `reports`, `status` and `visualize`. `understander-mcp` uses `core` and the modules behind it with the modules `mcp` and `tools`, the query process with `tools` and `query_process`.

| Module | Task |
|---|---|
| `start.py` | Entry points `understander` and `understander-mcp`: load pyoxigraph, then start `cli` or `mcp`. If Python cannot load pyoxigraph on Windows, the call ends with exit code 2 and a message with the link to the Visual C++ Redistributable. |
| `project.py` | The name `understander.yml`, the check whether a path lies in the project folder, and the language from `language`. The module needs no pyoxigraph, so that `start.py` can print its message in the language of the project. |
| `config.py` | Read and check `understander.yml` and translate it into triples |
| `i18n.py` | Set the language of the call from `language` and translate the texts with `gettext`, including the texts of `argparse` |
| `extract.py` | Read front matter with tags, the type from the path, headings, blocks with ID, inline fields and links, and the text of the blocks without inline fields |
| `graph.py` | Resolve links, build triples, fill the `pyoxigraph.Store`, run queries, shorten IRIs |
| `cache.py` | Write `graph.ttl` under a new random name and rename it, write and read the index in SQLite, detect changes to files since the last `read`, preselect rows for `search` with the full-text index |
| `rules.py` | Rule types as SPARQL queries, findings with code, file and line |
| `views.py` | `about` with parts, patterns, several steps and mentions, `why`, `what-if` and `path` |
| `reports.py` | `list`, `tags`, `search` and `stats` |
| `status.py` | `status` with conflicts, replaced documents and cycles |
| `visualize.py` | Select views, write Mermaid and DOT |
| `commands.py` | Read and check the team commands. They run with their parameters through `graph.py`. |
| `agents.py` | Write the skill for `teach-agents` |
| `core.py` | The work of the commands that the CLI and `understander-mcp` share: reading and checking the project, `explain`, the views of `about`, `why`, `what-if`, `path`, `status` and `visualize`, the filters of `list` and `search`, the JSON of the results, the messages of both programs and their global options |
| `cli/` | Package of the CLI: `application.py` builds the parser with the commands in their order and runs a command, `parser.py` holds the parsers and the format of the help, `options.py` the options that several commands share, `output.py` the output in terminal and pipe and the tables, `state.py` the graph of the last `read`. `commands/` has one module per command with its parser and its function, `documents.py` for `list`, `tags` and `search`, `tree.py` for `why` and `what-if` and `team_commands.py` for the commands of the team. |
| `mcp.py` | MCP server with the package `mcp` |
| `tools.py` | The tools of `understander-mcp` that answer from the graph of the last `read`, with the code of the commands. The module needs neither `mcp` nor `anyio`, so that the query process can import it. |
| `query_process.py` | Query process of `understander-mcp`: read the job from standard input, write the result to standard output. For `ask_sparql` and the team commands it gets the graph from the server and runs the query with the code of `ask`. For the other tools it reads `understander.yml`, the index and `graph.ttl` itself and runs the tool with the code of `tools`. |
| `templates/understander.yml` | Scaffold for `join` |
| `locale/` | The template `understander.pot` and, for each language, the catalog `understander.po` with its compiled form `understander.mo`, created with `make extract` and `make compile` |

## Deployment on the workstation

![Deployment](attachments/architecture-deployment.svg)

![Key](attachments/architecture-deployment-key.svg)

The view shows the installation from PyPI: pipx installs understander with `pipx install understander` and upgrades it with `pipx upgrade understander`. On Windows, Python 3.11 or later, on computers with an ARM processor 3.12 or later, pipx and the Visual C++ Redistributable are installed beforehand. Installing the Redistributable and installing Python for all users need administrator rights. Claude Code starts `understander-mcp` as a child process in the project folder, as entered in `.mcp.json`. `understander-mcp` starts a query process with the Python of the pipx environment for each call of a tool other than `read` and `explain`.

## Regenerating the images

In the root folder of the repository, with `structurizr-cli` 2025.11.09 and `plantuml` 1.2026.6:

```sh
structurizr-cli validate -workspace spec/architecture/architecture.dsl
structurizr-cli export -workspace spec/architecture/architecture.dsl -format plantuml/structurizr -output temp/c4
plantuml -tsvg -SbackgroundColor=white temp/c4/*.puml
```

Then rename the files from `temp/c4/` and copy them to `spec/architecture/attachments/`: `structurizr-Context.svg` becomes `architecture-context.svg`, `structurizr-Context-key.svg` becomes `architecture-context-key.svg`, and likewise for `Container`, `Components` and `Deployment`. `temp/` is not checked in.
