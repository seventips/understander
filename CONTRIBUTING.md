# Contributing to understander

This file describes how a change gets into understander and what you need to work on the code. How to use understander is in the [README](README.md).

A change to understander begins as an issue on GitHub. Once the maintainers and you agree on the problem and the solution in the issue, a maintainer makes the change, or you make it in a pull request. Typos and corrections to the documentation under `docs/` need no issue and go straight to a pull request.

## Issues

[Open an issue](https://github.com/seventips/understander/issues/new) for a bug, a question or a proposal. Report a vulnerability privately as [SECURITY.md](SECURITY.md) describes, so that it stays hidden until a fix is published.

- **Bug:** what you ran, what happened and what you expected. Add the version from `understander --version`, your operating system and Python version, and the shortest `understander.yml` and documents that reproduce it. Build this example from invented content, without names, data or documents of a real project.
- **Proposal:** describe the problem and how you work around it today. A query with `ask` or a team command under `.understander/commands/` often answers a question without a change to understander. Say why that is not enough.

## Agreement in the issue

In the issue, the maintainers check whether the change fits understander. understander reads documents for any purpose and brings no domain and no process of its own. A change for the needs of one team must therefore leave other teams free in how they write and check their documents. If you want to make the change yourself, write that in the issue. Open the pull request once the maintainers have agreed to the change.

## Pull requests

The description says what changes and how you tested it. For a change that began as an issue, it names the issue with `Closes #` and its number. If the behaviour of understander changes, the reference data under `testsuite/` and the code change in the same pull request. The pull request gives the reason for the change with the documentation under `docs/`, an example or a test.

You can use AI tools to write code, tests or text. You open the pull request, so you have read and tested what it contains and can explain each change.

Section 5 of the [Apache License 2.0](LICENSE) applies to each pull request: the contribution is licensed under the same terms as understander.

## Where to start

| Folder or file | Content |
|---|---|
| [spec/architecture/architecture.md](spec/architecture/architecture.md) | Architecture: context, containers, the modules of the package and deployment |
| [docs/](docs/) | Reference for documents, configuration, commands, queries and the MCP server |
| [testsuite/README.md](testsuite/README.md) | Examples and reference data that the tests check against, and the test strategy |
| `src/understander/` | Code of the package |
| `tests/` | Tests of the package |

## Setup

You need [uv](https://docs.astral.sh/uv/). In the root folder, set up the environment and the Git hook once per clone:

```sh
uv sync
uv tool install prek
prek install
```

The hook runs ruff, ty and the whitespace checks before each commit.

## Tests

```sh
make lint            # ruff and ty
make test            # tests with coverage, fails below 90 %
```

A single test file runs with `uv run pytest tests/test_check.py --no-cov`.

Under Windows without `make`, run the same checks with uv:

```sh
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check src
uv run --locked pytest
```

Pull requests and pushes to `main` skip the tests and audit when all changes are to root Markdown files, the user or architecture documentation, or the testsuite and example READMEs. Markdown documents in the example projects are test inputs, so changing one runs the checks.

Pull requests run the suite with coverage on Windows x64 and Python 3.15. Ubuntu jobs run lint, type checking and the dependency audit. A new commit cancels an older run of the same pull request.

On `main`, the tests also run on macOS with Apple silicon and Intel and on Windows with x64 and ARM, covering the oldest and newest supported Python on each platform. These additional jobs run the suite without coverage. You can also run the Tests workflow manually on `main`.

A release tag must point to a commit on `main` that passed the Tests workflow. The release builds both distributions and checks fresh installations using the dependencies declared by the artifacts. Windows x64 runs the base wheel and Windows ARM runs the source distribution with the MCP extra. Both run `read`, `check` and `ask` on the household example. The MCP installation also answers a query over stdio. PyPI publication follows these checks.

If you change a dependency, commit the `uv.lock` that `uv lock` writes. The other commands are in the `Makefile`.

## Rules that the tests check

- **Translations:** Each text for people is written in English and marked with `_()` or `ngettext`. After changing such a text, run `make extract`, translate it in `src/understander/locale/de/LC_MESSAGES/understander.po` and run `make compile`. Keep its placeholders, and remove the mark `fuzzy` once the translation is checked. Commit the changed `.pot`, `.po` and `.mo` files together. `tests/test_i18n.py` checks the catalogs against the marked texts.
- **No vocabulary of a project in `src/`:** understander serves any purpose, so the types, relations and labels of a team belong in its `understander.yml`. `tests/test_vocabulary.py` checks the strings, comments and docstrings in `src/` and the YAML templates for the keys, prefixes, field names and labels of the requirements example under `testsuite/examples/`. The reserved relations and block types are named only in `config.py`.
- **Regular expressions:** For each compiled regular expression at module level in `extract.py`, `CASES` in `tests/test_patterns.py` holds its name, the method that the code calls and an input on which a regular expression that backtracks needs at least quadratic time. The test runs each case in a child process and fails if it does not end in time.
- **Commands without the extra `mcp`:** The command line works without the packages of the extra `mcp`. `tests/test_cli.py` runs `read` and `check` with these packages blocked. Only `src/understander/mcp.py` imports packages of the extra `mcp`, such as `mcp`, `mcp_types` and `anyio`.

## Pull request checklist

- The branch starts from the current `main`.
- Title the pull request and each commit with an English sentence in the imperative, such as `Report a missing block ID with its line`.
- `make lint` and `make test` pass, or under Windows the four commands with `uv run --locked`.
- New behaviour has tests, and `CHANGELOG.md` names each change in behaviour under the next version.
- Comments, commit messages and the description of the pull request give each reason in their own words. They refer to issues and pull requests by their number and to no other list of requirements or decisions.
- Issues, pull requests, commit messages, code, tests, examples and documentation contain no names, data or documents of a real project, whether your own, your employer's or a customer's.
