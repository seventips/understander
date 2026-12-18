# Testsuite

The testsuite holds the reference data that every implementation of understander is checked against. The tests of the Python package read it. At run time no package needs anything from this folder.

Each example lives in its own folder under `examples/`:

| File or folder | Content |
|---|---|
| `README.md` | the example, its configuration and the expected results in words |
| `documentation/` | project folder with `understander.yml`, the documents and the team commands under `.understander/commands/` |
| `cases/` | error cases that change a copy of `documentation/`, only in `requirements` |
| `expected/` | expected results on `documentation/`, only in `requirements` |

| Example | Content |
|---|---|
| `examples/requirements/` | demo project from requirements engineering with 18 Markdown documents, five team commands and 45 error cases ([README](examples/requirements/README.md)) |
| `examples/household/` | household example with 9 documents without `id`, with spaces in the file names and three team commands ([README](examples/household/README.md)) |

`requirements` is the reference and the only example with `cases/` and `expected/`. The other examples are there to try things out. One test runs over every folder under `examples/`: it reads the example, expects no finding from `check` and runs each team command with `ask` without an error. For the household, another test compares the results that its README lists under "Results when you try it".

The expected results change only on purpose. If the behaviour of understander changes, the reference data and the implementation change in the same pull request. The pull request gives the reason for each changed expected output, with the documentation under `docs/`, an example or a test.

## Error cases

Each file under `examples/requirements/cases/` changes a copy of `examples/requirements/documentation/` and states which findings and warnings `check` reports afterwards.

```yaml
name: 'Required: ADR-01 without cause'
changes:
- file: solution/decisions/A11Y/ADR-01.md
  replace: |
    exists because of:
      - "[[A11Y/FR-01]]"
      - "[[A11Y/FR-02]]"
  with: ''
expect:
  codes:
  - E-REL-REQUIRED
  findings:
  - code: E-REL-REQUIRED
    file: solution/decisions/A11Y/ADR-01.md
    line: 1
```

| Key | Meaning |
|---|---|
| `name` | description of the case |
| `changes` | changes in the given order. `file` is relative to `documentation/`. `replace` and `with` replace a text that occurs exactly once in the file. `create` creates the file with this content. |
| `expect.codes` | codes of the findings and warnings that `check` reports, without repetition |
| `expect.findings` | each finding with code, file and line, sorted by file, line and code. In `check --json` a finding has `severity` `error`. |
| `expect.warnings` | each warning with code, file and line, sorted by file, line and code. In `check --json` a warning has `severity` `warning`. Without the key, `check` reports no warning. |
| `expect.open_replaced` | only in cases about replaced documents: the documents in the column `source` of the team command `open-replaced` |

A case is met if code, file and line of all findings and warnings match. The text of the message is not part of the comparison.

## Expected results

| File | Content |
|---|---|
| `graph.ttl` | graph of `documentation/` as Turtle. The set of triples is compared. |
| `check.json` | findings on `documentation/`, an empty list |
| `about.json` | details and surroundings of each document with `id`: ID, document, title, document type with label, owner, tags and file, the successors of a replaced document as a list, empty without successor, `heading`, `block_type`, `block_type_label` and `text`, `null` for a document, the two trees `outgoing` and `incoming` with one level and `mentioned_in` with `source`, `source_title` and `target` of each mention. Each entry of the trees has source, relation, target, title and successors of the node at the other end, `see_above`, `cut_off` and `steps`. |
| `why.json` | origin of each document with `id` and of each part that is source or target of a relationship, as a tree: `id` and `replaced_by` of the node, `steps`, the steps below it, `parts`, the trees of the sections and blocks of a document with at least one step in the order in the document, and `followed`, the relations that `why` follows, with field name. Each step has `source`, `relation`, `target`, `replaced_by` of the node it leads to, `see_above`, `cut_off` and `steps`. The steps follow `derives-from`, `resolves` and `quotes` and start exactly at the node above. |
| `what-if.json` | effect on the same nodes as in `why.json`, as a tree in the same format. The steps follow `derives-from`, `resolves`, `constrained-by`, `informed-by`, `conflicts-with`, `quotes`, `supports` and `opposes`, `conflicts-with` also in the opposite direction, and end exactly at the node above. A relationship does not lead back to the node it came from. `replaced_by` of a step applies to its source. |
| `trees.json` | calls of `why` and `what-if` with the options `--depth` and `--tag`: command, request and the tree as in `why.json`. A node at the limit of `--depth` shows no steps and therefore does not count as shown further up. |
| `path.json` | calls of `path` for each pair of different documents with `id` and more with parts, `--depth` and `--tag`: request and the result as with `--json`, a list of paths with `steps` in the direction of writing |
| `commands.json` | calls of the team commands with arguments and the result in the format SPARQL 1.1 Query Results JSON. The set of rows is compared. |
| `visualize.json` | views of `visualize`, the view of an ID also with `--depth`, `--relation` and `--tag`: request, documents, parts, combined edges with all relations between two nodes and `cut_off`, the documents with the hint at a cut-off depth. The views `--why` and `--what-if` contain the trees of the sections and blocks of a document. |
| `list.json` | calls of `list`: request with the filters and `group_by` and the result as with `--json` |
| `tags.json` | result of `tags` as with `--json` |
| `search.json` | calls of `search`: request with the word and the filters and the result as with `--json` |
| `about-calls.json` | calls of `about` for each part that is source or target of a relationship, for patterns with `*`, for each document with `id` with `--depth 2` and more with `--relation`, `--tag` and greater depths: request and the result as with `--json`, a list for a pattern. From `--depth 2`, each document reached also follows the relationships of its sections and blocks. For a part, `heading` holds its heading or `block_type`, `block_type_label` and `text` hold block type and text, with `--relation` `mentioned_in` is `null` |
| `status.json` | calls of `status` without `--show`, with `--show replaced`, with all topics and with all topics and `--tag`: request and the result as with `--json` |
| `stats.json` | calls of `stats`: request with the tag and the result as with `--json`, without `read_at`, because the time changes with every `read` |

IDs are written in the short form: `A11Y/SR-01` for a document with `id`, `A11Y/SR-01#ac-3` for a block, `doc/wiki/concepts/raw/accessibility-concept` for a document without `id`. Relations are written with their key, such as `derives-from`.

## Test strategy

Commands refer to the Python package in the root folder.

### Reference data

The error cases and the expected results in this folder are the reference for every implementation. An error case is met if code, file and line of all findings match. For every other example under `examples/`, `check` reports no finding, and each team command runs without an error.

### Tests through the commands

Most tests copy the demo project into a temporary folder, change a file there and call a command the way a user calls it. They check exit code, output and findings. The other tests call single functions directly, such as reading the configuration or a link. In the Python package, the command runs in the same process through `main()`.

Separate steps check the installed program with the built package: the launcher, the output in terminal and pipe and the MCP server as a child process.

### Rules for each test

- Each change comes with tests. The coverage is at least 90 %, below that `make test` fails.
- Edge cases are tested explicitly: empty file, broken YAML, `\r\n`, BOM, a file that is not saved in UTF-8, and Unicode in headings and IDs.
- Each regular expression that reads Markdown has a test with an input that would cause exponential run time.
- A test checks that no vocabulary of the demo project is in the code.
- A test of a message checks that it appears and names the right values, such as file, line or count. That each message has a translation with the same placeholders in each catalog is checked by the test of the catalogs.

### Platforms

The tests run on macOS with Apple silicon and with an Intel processor, on Windows with an x64 processor and on Windows 11 with an ARM processor. A change to paths, file access, processes, encoding or output is tested on both systems before it is done.

### Mutation tests

Mutation tests run before each release. mutmut changes single places in the code, such as `<=` instead of `<`, and runs the tests that reach the changed function for each change. A change that no test detects appears in the list `mutants/results.txt`, and the list is reviewed.

A change from the list gets a test if it shows behaviour that a user would notice: a crash, a wrong exit code, missing or wrongly formatted output, a wrong finding code, a wrong line number or a wrong value in a message. A change that only affects the wording of a message or a help text stays without a test. mutmut does not change lines that only contain such a text.

Because most tests run through the commands, many tests reach every function that reads configuration and documents. A run of `make mutate` over all functions therefore takes about an hour. It runs before each new minor version. Before the other releases, `make mutate-changed` only checks the functions that have changed since the last uploaded version.
