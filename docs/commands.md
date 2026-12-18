# Commands

Run the commands in your project folder. From another folder, `--config` names the `understander.yml` of the project, such as `understander --config shop/understander.yml check`. `understander --version` prints the version. `understander --help` lists the commands in seven groups, with the commands of your team in the last one, and `understander COMMAND --help` shows the options of one command. The sections below follow the same order. Results go to stdout, including the configured warnings reported by `check`. Diagnostic messages, such as a reminder to run `read`, and errors go to stderr. A control character from the documents, such as ESC, appears as `\x1b` in text and as `\u001b` in JSON and Turtle.

| Group                                               | Commands                                            |
| --------------------------------------------------- | --------------------------------------------------- |
| Set up the project                                  | `join`, `explain`, `create-folders`, `teach-agents` |
| Read and check documents                            | `read`, `check`                                     |
| Find and count documents                            | `list`, `search`, `tags`, `stats`                   |
| Show connections                                    | `about`, `path`, `visualize`                        |
| Answer domain questions                             | `why`, `what-if`, `status`                          |
| Your own queries                                    | `ask`                                               |
| Commands of the team from `.understander/commands/` | the commands of your team, sorted by name           |

`about`, `path` and `visualize` show each relationship as it stands in your documents, for every relation, and you judge what it means. `why`, `what-if` and `status` answer from the meaning of the [reserved relations](configuration.md#reserved-relations). `understander explain --relations` shows which of them your project uses, and the help of `why` and `what-if` names each relation they follow with the field name your project gives it.

`check`, `list`, `search`, `tags`, `stats`, `about`, `path`, `visualize`, `why`, `what-if`, `status`, `ask` and the commands of your team answer from the graph of the last `read`. If documents changed since then, they print a warning that names the files. A file counts as changed if its size or modification time differs from the last `read` and its content differs as well. If `understander.yml` changed, they end with exit code 2 and ask you to run `read`.

## `understander join`

Sets up the project folder. If there is no `understander.yml` yet, `join` writes a scaffold with a comment on each key and an example of a document type, a block type and a relation, which you replace with your own. Under `block_types` and `relations`, it lists the reserved block types and relations as commented-out entries, each with its meaning, and for a relation whether `why` and `what-if` follow it and what it may connect. To use one, remove the `#` and the space after it in front of its key. A reserved block type needs only its `abbreviation`, because its label comes from understander. An existing `understander.yml` stays as it is, `join` says so, and `join --force` replaces it with the scaffold. You add the MCP server yourself, in the file that your AI tool reads, as shown under [MCP server](mcp-server.md).

```text
$ understander join
created: understander.yml
Next: adapt understander.yml to the documents, check it with `understander explain`, create the folders with `understander create-folders` and read the documents with `understander read`.
```

Without `understander.yml`, each other command ends with exit code 2 and points you to `understander join`.

## `understander explain`

Explains your configuration. Each section has a heading, a short paragraph on what it means and a table: document types with the metadata they require, block types, relations with whether `why` and `what-if` follow them, owners, namespaces, tags, the commands of your team and the syntax. After the block types and after the relations come the reserved ones that your project doesn't list, so you can check whether one fits before you add one of your own. Under "Rules", each relation with rules gets its field name as a heading, a table with the source and target of each allowed reference and its other rules as sentences, worded like the findings that `check` reports. The last section, "Syntax", shows how understander reads front matter, blocks, block IDs, inline fields and links, and which findings `check` reports when a document departs from it. Its rows go from the file over the front matter to the text of a document, and its examples use a field name and a block type of your project. The other tables are sorted by their first column, and the rows under "Rules" by the document type of source and target. If several document types share a folder, a sentence after the table of document types names the folder and its types, and `explain` with the key of such a type names the other types after the path. If `understander.yml` has no `owners`, `namespaces` or `tags`, the section says that understander doesn't check these values. `--types` shows only the document types and block types, `--relations` only the relations with their rules, `--registry` only the owners, namespaces and tags and `--syntax` only the syntax. `explain` reads the current `understander.yml` and needs no `read`.

```text
$ understander explain --types
Document types

A document type groups documents of the same kind, such as logs, instructions or requirements. The same required metadata and rules apply to them. understander reads only the files in the folders under path and their subfolders. It recognizes the type by the folder or by type: in the front matter, which names the key of the type and takes precedence over the folder. If the type has a prefix, the id begins with this prefix and a hyphen, for an id with / the part after the last /.

key                      label                    prefix  required  path                   description
-----------------------  -----------------------  ------  --------  ---------------------  -----------
functional-requirement   Functional requirement           id        requirements/features
stakeholder-requirement  Stakeholder requirement          id        requirements/needs

Block types

A block type states how the writer means a block. A block is, for example, a paragraph, a list item or a table. The sentence "The meeting takes place on Mondays." can be a decision that has been made, a proposal that has not been decided yet, or an assumption that is taken as valid without evidence. The wording does not show which of these is meant, so the writer puts a block ID at the end of the block, for a table on a line of its own after it. It begins with the abbreviation of the block type and a hyphen, such as `^ac-1`. Rules and commands of the team can refer to a block type. For a reserved block type, understander sets the key and the meaning, the same in every project, so that agents and queries find it under the same key in every project. The column description then shows the meaning from understander. The project chooses the abbreviation and can change the label from understander; otherwise understander handles it like any other block type.

key                   abbreviation  label                 reserved  description
--------------------  ------------  --------------------  --------  -----------
acceptance-criterion  ac            Acceptance criterion  no
behaviour             bhv           Behaviour             no

Reserved block types that the project does not use

To use one, add its key under block_types, with abbreviation. label changes the label from understander.

key           label         meaning
------------  ------------  --------------------------------------------------------------------------------------------------------------------------------
assumption    Assumption    A statement that is taken as valid without evidence.
claim         Claim         A statement that needs evidence.
decision      Decision      A decision that has been made.
definition    Definition    Sets what a term means in the project.
out-of-scope  Out of scope  A matter that explicitly does not belong to a named subject. The subject can be a document, a process, a project or a service.
proposal      Proposal      A decision that someone recommends and that has not been made yet.
question      Question      A question that the text asks, open or answered.
quote         Quote         A passage taken word for word from a source.
rationale     Rationale     A reason for or against a statement. This includes the reason for a decision, a proposal or a claim, a purpose and an objection.
statement     Statement     A statement that another text can rely on.
```

With a key, `explain` explains the document type, block type or relation with that key, also a reserved one that your project doesn't list. For a document type or block type, you get the rows of each relation that apply to it, with the sentences of the relation. For a reserved block type, a part "Wording and block type" follows its details: the rule that a block type does not contradict the wording of its block, three notes on it, the wording that fits the block type and the wording that contradicts it, its neighbours and examples. The part helps you and your agent choose the block type. understander itself doesn't check the wording. For a relation, you get its rules and an example in the front matter and as an inline field. `supports` and `opposes` connect only parts, so for them you get only the inline field, with a block as target, such as `(supports:: [[target#^ID]])`. If each combination under `allowed` has `to_block`, both examples point to a block:

```text
$ understander explain derives-from
derives-from: derives from, reserved relation
Meaning from understander: The source exists because the target exists.
why: yes
what-if: yes
Rules:
If the source or the target names only a document type or any document, the row applies to the document and to every section and block with an ID in it. If the source or the target names a block type, the row applies only to blocks of this type. The sentences below a table can restrict its rows. For a relation without a table, any source may point to any target unless its sentences say otherwise. For a reserved relation, understander sets whether it applies in both directions and whether it connects only parts or only a document as target. All other rules are in understander.yml.
Allowed references: the source may refer to the target with 'derives from'.
source                  target
----------------------  -----------------------
Functional requirement  Stakeholder requirement
Each document of the type Functional requirement needs at least one relationship 'derives from'. It can stand in the front matter or in one of its blocks.
Chains of 'derives from' do not lead back to their start. A chain continues only at the document or block that the previous reference points to.
In the front matter: `derives from: "[[target]]"`
As an inline field: `(derives from:: [[target]])`
```

If no entry has the key, `explain` also looks for it as the label of a document type or block type, without regard to case, and as the field name of a relation. So `understander explain "acceptance criterion"` and `understander explain "derives from"` work too, and you get each entry that matches. A value that is no key, label or field name ends with exit code 2, and the message points you to `about` for documents. A key together with `--types`, `--relations`, `--registry` or `--syntax` ends with exit code 2 as well. Written to a file or a pipe, the output is Markdown. With a key, the first line is a heading, the details and the examples are list items, and "Wording and block type" with "Neighbours" and "Examples", "Relations" or "Rules" and each field name are headings. The examples stand in backticks, so you can keep the output as a note in your documents without adding a relationship or a block ID.

`--json` prints the configuration as JSON, with every key and `null` for a value that is not set, and the commands of your team with their parameters. For each relation, `reserved` is `true` for a reserved relation, and its `meaning` comes from understander in the language from `language`. `why` and `what_if` say whether these commands follow the relation. `level` says what a reserved relation connects, `documents_and_parts`, `parts` or `target_document`, and is `null` for a relation with a key of your own. In the same way, each block type has `reserved`, and the `description` of a reserved block type comes from understander. A reserved block type without `label` has the label from understander. `unused_reserved_block_types` and `unused_reserved_relations` hold the reserved entries that your project doesn't list, a block type with `label` and `description`, a relation with `meaning`, `why`, `what_if` and `level`. Each reserved block type has `wording` with `fits`, `contradicts`, `text`, `neighbors` and `examples`, any other block type `wording: null`, and `wording_rule` holds the rule for all of them with `rule`, `words` and `notes`. `read_paths` lists the folders that `read` reads. A script can read the document types and their folders from it. With filters, the JSON holds only the keys of the chosen sections. With a key, `--json` prints a list with an object for each entry: `kind`, `key`, `in_use`, the keys of the entry and the `combinations` under `allowed` from which the rows of its table come. A document type also has `required_by`, the relations that its documents need. A document type and a block type have `relations_without_allowed`, the relations without `allowed`. A reserved block type also has `wording_rule`.

## `understander create-folders`

Creates the folder from `path` of each document type that is missing and names each folder it creates. In the project folder of the [quick start](../README.md#quick-start) with only `understander.yml`:

```text
$ understander create-folders
created: requirements/features
created: requirements/needs
```

`--json` prints the folders created as a list.

## `understander teach-agents`

Writes short instructions that help AI agents read and understand your documents with understander:

- the skill `.agents/skills/understander/SKILL.md`. It points your agent to `understander --help` for the commands, to `understander explain --json` for the document types, block types and relations of your project and to `understander explain --syntax` before it writes or changes a document, tells it to run `read` and `check` after each change to documents and to tell you the findings, and explains how to read the answers of `why`, `what-if` and `about`,
- a block in `AGENTS.md` that points to the skill and to `understander explain --syntax` and holds the instruction to run `read` and `check` after each change.

The instructions hold nothing from your `understander.yml`, so they are the same in each project. If the skill folder holds `references/format.md`, `teach-agents` removes it and names it with `removed:`.

Codex and GitHub Copilot read `AGENTS.md` and load skills from `.agents/skills/`. For Claude Code, `--claude-code` also writes the block to `CLAUDE.md`. A new `CLAUDE.md` gets the line `@AGENTS.md` instead, so that Claude Code loads `AGENTS.md`. If `CLAUDE.md` holds a line `@AGENTS.md` or `@./AGENTS.md` outside the block, `--claude-code` removes the block from `CLAUDE.md`. `--claude-code` also links `.claude/skills/understander` to the skill. Where no link is possible, such as on Windows without Developer Mode, `teach-agents` copies the folder there and marks the copy with the file `.understander-copy`. A later run replaces the copy with the link once a link is possible. Before it creates the link or the copy, `teach-agents` checks the skill, because a copy follows links: if a file or folder in the skill leads outside the project folder, or a folder leads back to a folder that contains it, `teach-agents` changes no file and ends with exit code 2.

```text
$ understander teach-agents --claude-code
created: .agents/skills/understander/SKILL.md
linked: .claude/skills/understander to ../../.agents/skills/understander
created: AGENTS.md
created: CLAUDE.md
```

Run `teach-agents` again after you update understander. It replaces its block and keeps the rest of `AGENTS.md` and `CLAUDE.md`, and other files in the skill folder stay as they are. It writes a file only if its content changes, and names it with `changed:`. `teach-agents` ends with exit code 2 and changes no file if the start or end of its block in `AGENTS.md` or `CLAUDE.md` is missing or doubled, if `.claude/skills/understander` holds something other than the link or its copy, or if `AGENTS.md` or `CLAUDE.md` is not saved as UTF-8.

## `understander read`

Reads all documents and writes the graph to `.understander/local/graph.ttl`. The state of the read and the text of the documents for `search` go to the index `.understander/local/index.sqlite`, a SQLite file. `read` also writes `.understander/local/.gitignore`, so Git ignores the folder.

`read` counts the documents, sections, blocks, relationships and links without a field name. It also counts the findings from reading, such as a file that is not UTF-8 or a link without a target. `understander check` checks the rules in `understander.yml`. With findings from reading, the last line is ``1 finding while reading. `understander check` lists it with the violations of the rules.``

If `read` finds no document, it names the folders it reads instead of the counts:

```text
$ understander read
No documents found. understander reads the .md files in the folders under path in understander.yml: notes
```

`understander read --json` prints the counts, the number of triples in the graph and the number of findings from reading as JSON.

## `understander check`

Lists the findings from reading the documents and from the rules in `understander.yml`, sorted by file, line and code. A finding on a relationship names each line where it stands, a finding on a document line 1. Without findings, `check` prints `No findings.` and ends with exit code 0, with findings it ends with exit code 1.

If you switch on warnings under `warnings` in `understander.yml`, `check` prints them after the findings in the same form. A warning names the line of the document type in `understander.yml` and leaves the exit code as it is. Without findings, `No findings.` comes first. With `warnings: [description]` at the end of the configuration from the [quick start](../README.md#quick-start):

```text
$ understander check
No findings.
W-DESCRIPTION-MISSING understander.yml:6 The document type 'stakeholder-requirement' has no description.
W-DESCRIPTION-MISSING understander.yml:10 The document type 'functional-requirement' has no description.
```

`understander check --json` prints the findings and then the warnings as a list of objects with `code`, `file`, `line`, `message` and `severity`, which is `error` for a finding and `warning` for a warning.

## `understander list`

Lists the documents with their name in the output, document type, title and owner, sorted by name. Like the result of `ask`, the list is a table with aligned columns in the terminal and a Markdown table in a file or pipe. If no document shown has an owner, the column `owner` is left out:

```text
$ understander list
id     type                     title
-----  -----------------------  --------------------
FR-01  Functional requirement   Announce form errors
SR-01  Stakeholder requirement  Accessible checkout
```

`--type`, `--namespace`, `--owner` and `--tag` choose the documents. `--type` takes the key of a document type, and `--namespace NS` chooses the documents whose name starts with `NS/`. You can repeat each option or separate several values with commas, so `--tag a,b` is the same as `--tag a --tag b`. A document needs one of the values of an option and has to match each option you give. An unknown document type ends `list` with exit code 2.

`--group-by type`, `namespace`, `owner` or `tag` splits the list into groups. Each group starts with its value and the number of its documents, and the groups are sorted by value, a document type by its label. With `--group-by type` or `--group-by owner`, the tables leave out the column the list is split by. Documents without the value come last in the group `(none)`, and a document with two tags appears in both groups. The namespace is the part of the `id` before the last `/`, so a document without `id` belongs to `(none)`.

If no document matches, `list` prints `No results.` `--json` prints a list of objects with `id`, `title`, `type`, `type_label`, `owner`, `tags` and `file`. With `--group-by` it prints a list of objects with `group` and `documents`, and `group` is `null` for `(none)`.

## `understander search`

Finds the documents with a word in their name in the output, their title or their text after the front matter. The word counts as a whole word, in any case: `ATS` finds `ATS`, `ATS-module` and `recruiting-ats`, and not `stats`. A hyphen or other character at the start or end of the word is part of it, so `NS/` finds each name that contains `NS/`. For a word that starts with a hyphen, write `--` before it, such as `understander search -- -ats`. With `*` at the end, `search` also finds words that begin like this: `understander search "scree*"` finds `screen`. The quotes keep your shell from reading the `*`. `search` finds the text as it was at the last `read`.

Each document appears with its name and title, and below it each line with the word, with its line number in the file:

```text
$ understander search screen
SR-01 "Accessible checkout"
  9: - A screen reader announces each error message when it appears. ^ac-1
```

If the word is only in the name or title, the document appears without lines. `--type`, `--namespace` and `--tag` choose the documents as in `list`. If no document matches, `search` prints `No results.` and, for a word that ends with a letter, digit or `_`, a note on stderr:

```text
$ understander search scree
No results.

`search` finds whole words. `understander search "scree*"` finds words that begin like this.
```

 `--json` prints a list of objects with `id`, `title`, `type`, `file` and `matches`, a list of objects with `line` and `text`.

## `understander tags`

Lists each tag of a document with the number of its documents, sorted by tag. The last row `(none)` counts the documents without a tag.

```text
$ understander tags
tag     documents
------  ---------
(none)  2
```

`--json` prints an object with `tags`, a list of objects with `tag` and `documents`, and `untagged`.

## `understander stats`

Counts the documents, blocks and relationships, the documents by document type, namespace, owner and tag, the blocks by block type and the relationships by relation. The last line names the time of the last `read` in your local time, with its offset from UTC.

```text
$ understander stats
documents: 2
blocks: 2
relationships: 2

Documents by type
type                     documents
-----------------------  ---------
Functional requirement   1
Stakeholder requirement  1

Documents by namespace
none

Documents by owner
none

Documents by tag
tag     documents
------  ---------
(none)  2

Blocks by block type
block type            blocks
--------------------  ------
Acceptance criterion  1
Behaviour             1

Relationships by relation
relation      field         relationships
------------  ------------  -------------
derives-from  derives from  1
fulfills      fulfills      1

read at: 2026-12-08T21:47:13+01:00
```

With `--tag TAG`, `stats` counts the documents with the tag, their blocks and the relationships whose two ends belong to these documents. `blocks` counts each block with a block ID, also one without a block type in `understander.yml`, so the blocks by block type can add up to less. `--json` prints an object with `documents`, `blocks`, `relationships`, `by_type`, `by_namespace`, `by_owner`, `by_tag`, `untagged`, `by_block_type`, `by_relation` and `read_at` in UTC.

## `understander about`

Shows a document, section or block with the details of its document and all its relationships in both directions, for every relation. Each line is a relationship as it stands in a document, and you judge what it means.

```text
$ understander about SR-01
SR-01
  title: Accessible checkout
  type: Stakeholder requirement
  file: requirements/needs/SR-01.md
  links to:
    none
  linked from:
    ├─ FR-01 "Announce form errors" 'derives from' SR-01
    └─ FR-01#bhv-1 'fulfills' SR-01#ac-1
  mentions:
    none
  mentioned in:
    none
```

"links to" holds the relationships that start at the document or one of its parts, and "linked from" those that end there. Each line names the source, the field name and the target, so it reads like a sentence, as with `path`. The title of a document at the other end stands in quotes right after its name, if it differs from the name. A part appears with the name of its document, `#` and its ID. "mentions" holds the links without a field name that start at the document or one of its blocks, and "mentioned in" those that point to the document or one of its parts. Each mention is a line such as `FR-01 mentions SR-01#ac-1`, on the first level only. A mention within the document, such as `[[#Accessible checkout]]`, stands only under "mentions". A link in a section outside a block with a block ID belongs to the document. The lines `owner` and `tags` appear when the document has them. If a relationship `supersedes` points to a document, the document is replaced, and the output names each successor of it.

You name the document by its ID: its `id` or, for a document without `id`, `doc/` and its path, as in a query without the angle brackets. The path of its file works too, as in a link, so `understander about "My plan"` finds `notes/My plan.md`. `understander list` shows a name for each document that works here. If the name fits several files, `about` ends with exit code 2 and shows a call for each, with the shortest path that fits only that file. If it fits none, the message tells you how to name a document, and if a document has that name as its title, you get the call for it. You can write a character as it is or encoded, such as `"doc/notes/My plan"` or `doc/notes/My%20plan`. You name a part with `#` and its ID, such as `SR-01#ac-1` for a block and `SR-01#accessible-checkout` for a section. For a block, `#^` works too, as in a link, such as `SR-01#^ac-1`, and it finds only blocks. For a part, `about` shows the details of its document, then the heading of a section or the block type and text of a block, and the relationships of just this part. The text stands on one line, because understander turns each line break of a block into a space.

With `*` at the end, `about` shows each document whose name starts with the text before it, sorted by name and separated by an empty line, such as `understander about "SR-*"`. The quotes keep your shell from reading the `*`. If no document matches, `about` prints `No results.`

`--depth N` shows up to N steps in each tree, 1 by default. Each further step starts from the node at the other end, keeps the direction of its tree and follows each relation. For each document it reaches, a step also follows the relationships of the document's sections and blocks, and a relationship within that document appears once, under "links to". A part it reaches follows only its own relationships. From the second step on, `conflicts-with` and each relation with `both_directions: true` also count in the other direction. The relationship that led to a node doesn't lead back from there. A node that already stands further up with its steps appears again with `(see above)`. From `--depth 2` on, a node at the limit with further steps gets `(cut off at depth N)`. `--relation RELATION` keeps the relations you name in each step, by field name or key, and leaves out "mentions" and "mentioned in". `--tag TAG` shows only the nodes whose document has the tag, and a way ends before the others; for a mention, the document at the other end counts. You can repeat both or separate values with commas. An unknown name without `*`, a block ID after `#^` that the document doesn't have, or an unknown relation ends `about` with exit code 2. `--json` prints the details with `heading`, `block_type`, `block_type_label` and `text`, the trees `outgoing` and `incoming`, with the titles in `target_title` and `source_title`, and the mentions in `mentions`, each with `source`, `target` and `target_title`, and in `mentioned_in`, each with `source`, `source_title` and `target`, both `null` with `--relation`. For a name with `*`, you get a list of these objects.

## `understander path`

Lists the paths between two documents or parts over the relationships of each relation. A path is a chain of relationships in the same direction and passes each node at most once. `path` first looks for the paths that lead from the first name back from target to source, as in `what-if`. If there are none, it looks for the paths from source to target, as in `why`. Each path is a line in writing direction, with the source of each relationship on its left, so each step reads like a sentence. The lines are sorted by the number of relationships and then by text.

```text
$ understander path SR-01 FR-01
FR-01 'derives from' SR-01
```

`FR-01` derives from `SR-01`, so the path from `SR-01` leads back as in `what-if` and starts at `FR-01` in writing direction. `--depth N` allows at most N relationships on a path, 20 by default. `--tag TAG` keeps the paths whose documents all have the tag, the two you name included. You can repeat `--tag` or separate values with commas. If there are more than 1,000 paths, `path` prints the first 1,000 and a note on stderr about `--depth` and `--tag`. If there is no path, it prints `No results.` `--json` prints a list of objects with `steps`, each step with `source`, `relation` and `target`.

`path` follows only relationships that start or end exactly at a node of the path, so the relationships of the sections and blocks of a document count only when you name the section or block itself. `about` also follows the relationships of the sections and blocks of each document it reaches, so it can show a connection that `path` doesn't find. Without a path, a note on stderr gives the `about` call that shows the other end, with the smallest depth up to `--depth`:

```text
$ understander path FR-01#bhv-1 SR-01
No results.

`about` also follows the relationships of sections and blocks and shows SR-01#ac-1 with depth 1:
  understander about "FR-01#bhv-1"
```

`path` looks in the trees of `about` from the first name and then from the second. If neither shows the other end, the note gives the call that shows all relationships of the first name. With `--tag`, the call has the same tags.

## `understander visualize`

Draws documents and their relationships as a Mermaid diagram or in the DOT format of Graphviz.

| View                     | Shows                                                                                                                                                                                                    |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `visualize`              | All documents with their relationships. `--namespace NS` shows only the documents whose name in the output starts with `NS/`, so `--namespace doc` shows the documents without `id`, `--type TYPE` only the documents of a type and `--tag TAG` only the documents with a tag. You can repeat each filter or separate values with commas. A filter shows the relationships between the documents it shows. |
| `visualize ID`           | The two trees of `about` with all relationships between the documents shown and their parts, with the parts involved inside their document. `--depth`, 1 by default, `--relation` and `--tag` work as with `about`. |
| `visualize --why ID`     | The documents from the trees of `why`, for a document also from the trees of its sections and blocks, with all relationships between them and their parts |
| `visualize --what-if ID` | The documents from the trees of `what-if`, for a document also from the trees of its sections and blocks, with all relationships between them and their parts |
| `visualize --what-if ID --with-bindings` | The documents from the tree of `what-if` and each document from the tree of `why` of one of them, with all relationships between them and their parts. This shows what else the affected documents have to meet. |

Each view draws a relationship at the document, section or block where it starts and ends, as `why` and `what-if` follow it. A part appears as `^block-id` or `#Heading` inside a frame for its document, and a relationship of the document itself starts or ends at the node `document` in this frame:

```text
$ understander visualize
flowchart BT
  subgraph n0_frame["FR-01<br/>Announce form errors"]
    n0["document"]
    style n0 fill:#ffffff
    n1["^bhv-1"]
    style n1 fill:#ffffff
  end
  style n0_frame fill:#ffffff
  subgraph n2_frame["SR-01<br/>Accessible checkout"]
    n2["document"]
    style n2 fill:#ffffff
    n3["^ac-1"]
    style n3 fill:#ffffff
  end
  style n2_frame fill:#ffffff
  n0 -->|"derives from"| n2
  linkStyle 0 stroke:#555555
  n1 -->|"fulfills"| n3
  linkStyle 1 stroke:#555555
```

`ID` names a document, and after `--why` and `--what-if` also a part, as with `why` and `what-if`. After `--why` and `--what-if`, `--depth` and `--tag` work as with `why` and `what-if`. With `--with-bindings`, they apply to the trees of `why` too. Without `--depth`, the views `--why` and `--what-if` show at most 20 steps, as `why` and `what-if` do, and the view of an ID shows one step in each direction, as `about` does. A document where a tree is cut off at it or one of its parts gets the line `(cut off at depth N)` in its node or in the title of its frame, unless each further step leads to a document in the picture, because the picture then shows that relationship as an edge. In the view of an ID, this starts at `--depth 2`, as with `about`. `--json` lists these documents in `cut_off`. These end with exit code 2: an unknown type, a part without `--why` or `--what-if`, `--namespace` or `--type` together with an ID, `--depth` in the view without ID, `--relation` without an ID or together with `--why` or `--what-if`, and `--with-bindings` without `--what-if`.

`--format markdown` puts the Mermaid diagram into a code block, so that Obsidian shows it as a diagram in a note. `--format dot` prints DOT. `--output FILE` writes to a file instead of the terminal and replaces an existing file, `--no-edge-labels` leaves out the field names and `--json` prints the nodes and edges. The `color` of a document type fills its documents, the `color` of a relation colours its edges. An edge with several relations is `#555555` in Mermaid and carries the colours of all its relations in DOT.

```text
$ understander visualize --what-if SR-01 --format markdown --output what-if-SR-01.md
```

By default, Mermaid draws a diagram with up to 50,000 characters of text and 500 edges. For a larger diagram, Obsidian shows an error message instead. Filters and the views of one ID give smaller diagrams. Graphviz also draws larger ones:

```text
$ understander visualize --format dot --output graph.dot
$ dot -Tsvg graph.dot -o graph.svg
```

## `understander why` and `understander what-if`

`why` shows what a document or part goes back to, and `what-if` shows what is affected when it changes. Both answer from the meaning of the [reserved relations](configuration.md#reserved-relations) and show the way as a tree. `why` follows `derives-from`, `resolves` and `quotes` from the source to the target. `what-if` follows `derives-from`, `resolves`, `constrained-by`, `informed-by`, `conflicts-with`, `quotes`, `supports` and `opposes` from the target back to the source, and `conflicts-with` in both directions.

For the documents of the [quick start](../README.md#quick-start):

```text
$ understander why FR-01
FR-01
└─ FR-01 'derives from' SR-01
$ understander what-if SR-01
SR-01
└─ FR-01 'derives from' SR-01
```

Each line is a relationship as it stands in a document, with source, field name and target, as with `about` and `path`. In `why`, each step starts exactly at the node above, and in `what-if` it ends there. A document and its parts are separate nodes, so the tree of a document holds the relationships in its front matter, and the tree of a part those in its block. For a document, the trees of its sections and blocks that have steps follow its own tree, in the order of the document and separated by an empty line. A node that already stands further up with its steps appears again with `(see above)`. You name a part as with `about`, such as `FR-01#bhv-1`.

If there is no step at all, a sentence names the field names that the command follows in your project, and a call of `about` shows all relationships:

```text
$ understander why SR-01
SR-01
The document refers to nothing with 'derives from'.
All relationships:
  understander about SR-01
```

If the document you name has no step itself but one of its sections or blocks has, the sentence stands below its name without the call of `about`, and the trees of the parts follow. With `--tag`, the sentence and the call are left out, because a relationship can lead to a node without the tag.

`fulfills` has a key of your own, so you see its relationship with `about`:

```text
$ understander about SR-01#ac-1
SR-01#ac-1
  title: Accessible checkout
  type: Stakeholder requirement
  file: requirements/needs/SR-01.md
  block type: Acceptance criterion
  text: A screen reader announces each error message when it appears.
  links to:
    none
  linked from:
    └─ FR-01#bhv-1 'fulfills' SR-01#ac-1
  mentions:
    none
  mentioned in:
    none
```

In `what-if`, the first level is affected directly, and each further level only if the entry above it changes. If a tree has more than one level, a sentence after the trees says so.

Without `--depth`, a tree shows at most 20 steps below the node you name, and `--depth N` shows at most N, for any whole number from 1. If a node at the limit has further steps, `(cut off at depth N)` follows its name, and with `--json` its step has `cut_off: true`. If the tree below a node is cut off and the node comes again closer to the node you name, it shows its steps there once more, so the tree holds each node that is at most N steps away. `--tag TAG` shows only the nodes whose document has the tag. If the document you name doesn't have it, you see only that node and a note on stderr. You can repeat `--tag` or separate values with commas. `--json` prints the tree in its own direction, with the trees of the parts in `parts` and the relations that the command follows in `followed`.

## `understander status`

Shows the conflicts, replaced documents and cycles that follow from the [reserved relations](configuration.md#reserved-relations). `status` reads only `conflicts-with`, `resolves`, `supersedes` and `derives-from`, so it works the same in each project. If your project doesn't use one of them, the first line that depends on it says so, and the lines that depend only on it are left out. Without `resolves` or `supersedes`, the line `conflicts` ends with a sentence on how a conflict counts as resolved in your project. The quick start uses only `derives-from`:

```text
$ understander status --show cycles
Summary
conflicts: understander.yml has no relation conflicts-with.
replaced documents: understander.yml has no relation supersedes.
cycles: 0

Cycles

Chains of 'derives from' that lead back to where they start.

No results.
```

The lines of the summary mean this:

- `conflicts`: Two documents with a `conflicts-with` between them. The conflict is resolved by a solution if one document resolves both with `resolves`, resolved by replacement if one of the two is replaced, and open otherwise.
- `replaced documents`: Documents that a `supersedes` points to. A `supersedes` that points to a part replaces no document and gives `E-RELATION-LEVEL`.
- `cycles`: Ways along `derives-from` that lead back to where they start, whether the relation has `acyclic` or not.

`--show TOPIC` adds a section for each topic: `conflicts`, `replaced` and `cycles`. A sentence under each heading explains the topic. You can name several after one `--show`, separate them with commas or repeat the option. With `--tag TAG`, a replaced document counts if it has the tag, a conflict if one of its two documents has it, and a cycle if the document of one of its nodes has it. An unknown topic ends `status` with exit code 2. `--json` prints an object with `summary` and a key for each topic you show.

Whether a document still needs a solution, whether anyone takes it up, or whether a reference to a replaced document has to move to its successor depends on how your team works. Ask these questions with [commands of your team](#commands-of-your-team).

## `understander ask`

Runs a SPARQL query on the graph of the last `read`. The prefixes `u:`, `o:` and `rdfs:` are declared, and `iri.base` is the `BASE`, so `<SR-01>` names the document with the id `SR-01`.

Redirected to a file or piped to another command, the result of SELECT is a Markdown table:

```text
$ understander ask "SELECT ?fr ?title WHERE { ?fr o:derives-from <SR-01> ; u:title ?title }" > result.md
$ cat result.md
| fr | title |
|---|---|
| FR-01 | Announce form errors |
```

| Query               | Output                                                                                                                                 |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| SELECT              | Aligned columns in a terminal, a Markdown table in a file or pipe, `No results.` without results                                       |
| ASK                 | `true` or `false`                                                                                                                      |
| CONSTRUCT, DESCRIBE | Turtle with the prefixes `u:`, `o:`, `rdfs:` and `xsd:`, nothing without triples                                                       |
| INSERT, DELETE      | Error with exit code 2. `ask` runs queries only and leaves the graph as it is.                                                         |
| SERVICE             | Error with exit code 2 before the query runs. `ask` queries only the graph of the project and sends no data to other SPARQL endpoints. |

A text that starts with something other than a word of SPARQL, such as a question in words, ends with exit code 2, and the message lists `list`, `search`, `about`, `why` and `what-if`, which answer questions in words.

An invalid query ends with exit code 2 and a message with the line and column where the SPARQL parser gave up. The error is at that point or before it, so if you don't see it there, look a little further back. With `--verbose`, `ask` adds the message of the SPARQL parser, which lists what it expected at that point:

```text
$ understander ask --verbose "SELECT ?s WHERE { ?s ?p }"
The query contains an error at or before line 1, column 26.
Message of the SPARQL parser: error at 1:26: expected one of LATERAL, SERVICE, [_]
```

A query of only blank space and comments ends with exit code 2 and `The query is empty.`

The rows appear in the order that `ORDER BY` sets. Without `ORDER BY`, the order can differ between systems and versions of pyoxigraph. `understander ask --file query.rq` reads the query from a file in UTF-8 in the project folder, with the path relative to the current folder. With `--json`, SELECT and ASK print SPARQL 1.1 Query Results JSON.

A triple term from SPARQL 1.2, such as the result of `TRIPLE(?s, ?p, ?o)`, appears in the table as `<<( s p o )>>`. An IRI in it looks like a single value in the table. A literal stands in double quotes, with a backslash before each `"` and `\` in it, so you can tell the three parts apart, such as `<<( SR-01 u:title "Checkout form" )>>`. With `--json`, it has the form of SPARQL 1.2 with `"type": "triple"` and the parts `subject`, `predicate` and `object`.

A query stops after 60 seconds with exit code 2. For a result with more than 10,000 rows or triples, `ask` ends with exit code 2 and suggests adding `LIMIT` to the query. A result larger than 4 MiB also ends with exit code 2, and `ask` suggests fewer columns, shorter values or `LIMIT`. `--timeout SECONDS`, `--max-rows N` and `--max-output-bytes N` set other limits, and `0` removes a limit:

```text
$ understander ask --timeout 300 --max-rows 50000 --file query.rq
```

## Commands of your team

Each file `NAME.rq` under `.understander/commands/` becomes the command `understander NAME`. The file holds a SPARQL query as for `ask`, after comment lines that describe the command:

```sparql
# description: Documents that derive from a document
# param: target  ID of a document, such as SR-01
SELECT ?target ?document ?title WHERE {
  ?document o:derives-from ?target ; u:title ?title .
}
ORDER BY ?document
```

Saved as `.understander/commands/derived-from.rq`:

```text
$ understander derived-from SR-01
target  document  title
------  --------  --------------------
SR-01   FR-01     Announce form errors
```

| Line                        | Meaning                                                                                                                                                                    |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `# description: TEXT`       | Required. The description in `understander --help`, in `explain` and in the MCP server                                                                                     |
| `# param: NAME TEXT`        | An argument that names a document by its ID or by the name of its file, as with `about`. understander checks that the document exists and uses it as `?NAME` in the query. |
| `# param: NAME (text) TEXT` | An argument with a text, such as a tag, that understander uses as `?NAME` in the query                                                                                     |

The arguments follow in the order of these lines. understander hands each value to the query engine as the value of its variable, so the variable needs a place in the result. In a SELECT query, list it after `SELECT`, or use `SELECT *` with the variable in a pattern of the `WHERE` clause. In ASK and CONSTRUCT, a pattern of the `WHERE` clause binds it, and CONSTRUCT also uses it in its template. In DESCRIBE, it follows `DESCRIBE`. A variable that appears only in `FILTER` or `MINUS` has no place in the result, and the command ends with exit code 2 and a message that names the file. A part, such as `SR-01#ac-1`, for a parameter without `(text)` ends the command with exit code 2 as well.

The file name has lowercase letters, digits and hyphens, starts with a letter, has a hyphen only between two letters or digits and differs from the names of the commands above. A file without `# description:`, with a `# param:` line without a valid name or with the same name twice shows up as a warning with its name, and the other commands keep working. If the folder under `import.commands` is missing, a warning names it. If a team command folder resolves outside the project, understander warns and skips the folder before listing its files. A command of your team prints its result like `ask` and takes the same options: `--json`, `--timeout`, `--max-rows` and `--max-output-bytes`. If the query in a file has an error, the command ends with exit code 2, names the file with the line and column at or before which the error is and adds the message of the SPARQL parser. The lines count in the whole file, comment lines included.

## Exit codes

| Exit code | Meaning                                                                                                                                                                                                                                                                                                           |
| --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0         | Success. `read` also ends with 0 when it reports findings.                                                                                                                                                                                                                                                        |
| 1         | `check` reported findings                                                                                                                                                                                                                                                                                         |
| 2         | Error: `understander.yml` is missing or invalid or changed since the last `read`, the command or an option is invalid, there is no graph, an ID is unknown, the query or the query file is invalid, a file cannot be read or written, under Windows pyoxigraph cannot be loaded, for example without the Visual C++ Redistributable |
| 130       | Interrupted with Ctrl+C                                                                                                                                                                                                                                                                                           |

## Findings

| Code                   | Meaning                                                                                              |
| ---------------------- | ---------------------------------------------------------------------------------------------------- |
| `E-ENCODING`           | The file is not saved as UTF-8. The file stays out of the graph.                                     |
| `E-FILE-SIZE`          | The file is larger than `max_file_size_mib`, default 1 MiB, and is not read.                         |
| `E-FRONT-MATTER`       | The front matter is not valid YAML or not a mapping. The file stays out of the graph. If the line that YAML names holds `[[`, such as `derives from: [[SR-01]], [[SR-02]]`, the message adds that a wikilink stands in quotation marks, several as a list with one link per line. |
| `E-TYPE-UNKNOWN`       | The type in the front matter is not a document type. The file stays out of the graph.               |
| `E-TYPE-AMBIGUOUS`     | The file has no `type` and lies in a folder that several document types share. The message names the folder and, for each of its types, `type:` with its key and label. The file stays out of the graph. |
| `E-ID-DUPLICATE`       | Two files get the same identifier, from id or from the path. The second file in the order of the paths gets the finding and stays out of the graph. |
| `E-ID-MISSING`         | A document of a type with `id_required: true` or with `id` under `required_metadata` has no id. It stands in the graph under its path. |
| `E-ID-PREFIX`          | The part of the id after the last `/` doesn't start with the `prefix` of the document type and a hyphen. |
| `E-METADATA-MISSING`   | A document lacks `title`, `owner` or `tags`, which its type requires under `required_metadata`.      |
| `E-NAMESPACE-UNKNOWN`  | The namespace of the id is not under `namespaces`.                                                   |
| `E-OWNER-UNKNOWN`      | `owner` is not under `owners`.                                                                       |
| `E-TAG-UNKNOWN`        | A tag is not under `tags`.                                                                           |
| `E-TAG-FORMAT`         | An entry under `tags` is no tag by the rules of Obsidian.                                            |
| `E-TAG-DUPLICATE`      | A tag stands twice in a document, in any case.                                                       |
| `E-FRAGMENT-DUPLICATE` | Two headings or blocks of a document have the same fragment.                                         |
| `E-FIELD-UNKNOWN`      | A field with a link is not a relation.                                                               |
| `E-FIELD-NO-LINK`      | The field of a relation contains no link. For a wikilink without quotation marks in the front matter, such as `derives from: [[SR-01]]`, the message says that the quotation marks are missing. |
| `E-FIELD-NO-BLOCK`     | The inline field is in no block with a block ID.                                                     |
| `E-FIELD-IN-HEADING`   | An inline field of a relation, or with a link, is in a heading, where understander doesn't read it.  |
| `E-BLOCK-TYPE`         | The block ID names no declared block type.                                                           |
| `E-BLOCK-ID-POSITION`  | A block ID stands where it names no block, such as at the end of a table row or before a line of text. |
| `E-LINK-TARGET`        | The target of a relationship is missing or ambiguous. If the link finds a file that a finding such as `E-TYPE-AMBIGUOUS` keeps out of the graph, the message names the file and the finding. |
| `E-RELATION-LEVEL`     | A relationship of a reserved relation connects a level the relation doesn't allow, see [Reserved relations](configuration.md#reserved-relations). |
| `E-REL-TYPE`           | The combination of source and target is not in `allowed`, or a relation with `same_type: true` connects two document types. |
| `E-REL-REQUIRED`       | A required relationship is missing, by `required` of the relation or of a combination.              |
| `E-REL-CYCLE`          | The relationship is part of a cycle.                                                                 |
| `E-REL-MAX`            | More relationships point to a target than `max_incoming` of the relation or of a combination allows. |
| `E-REL-MAX-OUT`        | More relationships start at a source than `max_outgoing` of the relation or of a combination allows. |
| `E-REL-CONFLICT`       | Two incompatible relations connect the same source and target.                                       |
| `E-REL-TWICE`          | A relationship with `write_once: true` is in both documents.                                         |

## Warnings

You switch on each warning with its value under `warnings` in `understander.yml`, such as `warnings: [description]`. A warning is a hint for the way your team works and leaves the exit code of `check` as it is.

| Code                    | Value         | Meaning                                                                                                                                       |
| ----------------------- | ------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `W-DESCRIPTION-MISSING` | `description` | A document type has no `description`, so AI agents don't learn what the type means.                                                          |

## PowerShell on Windows

understander writes UTF-8. In PowerShell 5.1, set the output encoding once per session before you redirect the output to a file or pipe it to another command, so that PowerShell reads umlauts and other characters correctly. `>` then writes the file in UTF-16. For a UTF-8 file, use `Out-File -Encoding utf8`, which in PowerShell 5.1 starts the file with a byte order mark:

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
understander check > findings.txt
understander check | Out-File -Encoding utf8 findings.txt
```

PowerShell 5.1 removes double quotes inside an argument before understander receives it. You can write string literals in a query with single quotes, which SPARQL accepts too, or read the query from a file with `--file`:

```powershell
understander ask "SELECT ?fr WHERE { ?fr u:title 'Announce form errors' }"
```
