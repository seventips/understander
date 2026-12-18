# Changelog

## 0.2.0

First release from the GitHub repository. Version 0.1.0 on PyPI is a preview and is not supported.

- `read` builds an RDF graph from Markdown documents with front matter, block IDs, wikilinks and inline fields as Obsidian writes them.
- `check` tests the graph against the rules in `understander.yml` and reports each finding with its code, file and line.
- `about`, `path` and `visualize` show the relationships of a document. `why`, `what-if` and `status` answer from the meaning of the reserved relations.
- `list`, `search`, `tags` and `stats` find and count documents. `ask` runs SPARQL queries, and a team adds commands of its own under `.understander/commands/`.
- `join`, `explain`, `create-folders` and `teach-agents` set up a project and a skill for AI agents.
- `understander-mcp` offers the commands as tools to AI agents over the Model Context Protocol (MCP).
- Messages, help texts and output are available in English and German.
- understander runs on macOS and Windows with Python 3.11 or later, on Windows with an ARM processor with Python 3.12 or later.
- Team command discovery skips folders outside the project before listing them.
- Invalid YAML dates produce configuration errors or front matter findings. Command help remains available.
- The index records checksums of the configuration and ontology used to build the graph.
- The MCP response limit includes warnings and error messages. Queries blocked by the SERVICE check now explain how to rename a matching prefix.
