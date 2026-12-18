# understander

understander is a command-line tool written in Python that helps you organize knowledge. In your Markdown documents, you mark how single statements relate to each other. understander reads these relationships, checks them against the rules you define and lets you query them.

The project is still in alpha, but we already use it in our daily work. By alpha we only mean that the format of `understander.yml`, the commands and their output can still change from one minor version to the next. [CHANGELOG.md](https://github.com/seventips/understander/blob/main/CHANGELOG.md) names each change.

[Why we built it](#why-we-built-it) · [What it does](#what-it-does) · [Bring your own commands](#bring-your-own-commands) · [What mattered to us](#what-mattered-to-us) · [Installation](#installation) · [Quick start](#quick-start) · [Documentation](#documentation) · [Contributing](#contributing)

## Why we built it

Part of our team works in business analysis and requirements management. Over the years, we've tried several ways to keep track of how requirements, concepts and decisions relate to each other in complex projects.

Links between documents helped at first. As a project grew, they told us less. A link from one document to another says that the two are related. Which statement in one document relates to which statement in the other, and what the relationship means, is left to the reader.

This room for interpretation costs time whenever someone reads the documentation. It shows even more in agentic software development, where an AI agent fills each gap with an assumption.

## What it does

In `understander.yml`, you define your project's **ontology**. It describes the types of documents and text blocks you work with, the relationships between them and what those relationships mean. You can also define rules for understander to check.

You write a relationship where it applies: at a sentence, a list item or a section of a Markdown document. `(fulfills:: [[SR-01#^ac-1]])` after a sentence says that this sentence fulfills the acceptance criterion `ac-1` in the document SR-01. The relationships you write become part of the documentation, and understander builds an RDF graph from them.

- `check` tests the graph against the rules in `understander.yml`. A link with a field name and without a target, a missing relationship or an unmet rule shows up as a finding with file and line.
- `why` and `what-if` follow these relationships. `why` lists what a statement or a document derives from, and `what-if` lists what depends on it.
- `ask` runs SPARQL queries on the graph, for example to list the sentences that you marked as fulfilling a given acceptance criterion.
- The MCP server gives AI agents such as Claude Code, Codex or GitHub Copilot the same commands, so people and agents work from the same relationships.

understander works with the relationships and rules you wrote. Whether a statement is true or complete, and whether a relationship is right, is for your team to judge.

## Bring your own commands

A requirements manager may not be familiar with SPARQL but can define which domain-specific questions need to be answered.

That's why we made understander extensible. A requirements manager describes the question and what the answer should include. A developer writes the query and saves it in `.understander/commands/` in the project repository. The file name becomes the command name.

For example, before a review we might want a list of acceptance criteria that no current functional or non-functional requirement covers. In our [example project](https://github.com/seventips/understander/blob/main/testsuite/examples/requirements/documentation/.understander/commands/open-acs.rq), we saved that query as `open-acs.rq`. Anyone on the team can run it with a single command.

```sh
understander open-acs
```

The queries live alongside the documentation in Git. Over time, your team builds up a set of [commands](https://github.com/seventips/understander/blob/main/docs/commands.md#commands-of-your-team) that reflects how you work and the questions you care about.

You can also [share an ontology and commands across projects](https://github.com/seventips/understander/blob/main/docs/configuration.md#share-types-and-relations-between-projects).

## What mattered to us

When we started building understander, we had a few things in mind based on the way we work.

- **Markdown in Git.** We keep our documentation in Git and use pull requests to review and approve specifications. We wanted to keep that workflow.
- **Choice of editor.** We work with Obsidian and VS Code and wanted to remain free to choose our editor.
- **Flexibility.** We wanted to be able to define our own ontologies and rules and adapt them to the needs of each project.
- **Openness.** Open formats and standards were important to us. We chose Markdown, RDF and SPARQL and released understander under the Apache 2.0 license.

## Installation

understander runs on macOS and Windows. You need Python 3.11 or later, on Windows with an ARM processor Python 3.12 or later, and [pipx](https://pipx.pypa.io/stable/how-to/install-pipx.html). On Windows, understander also needs the [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

```sh
pipx install understander
```

For the MCP server, install `"understander[mcp]"` instead. [Installation](https://github.com/seventips/understander/blob/main/docs/installation.md) describes each step on macOS and Windows and which of them need administrator rights, the installation in a CI pipeline and the update.

## Quick start

This small example serves only to illustrate how understander works. It makes no claim to correctness or completeness.

The head of sales at an online shop wants to encourage customers to add items to their orders. We'll document the sales team's need, the shop's free shipping policy and what customers see in their cart. The cart value is a given input.

### 1. Create the project folder

```text
shop/
├── understander.yml
└── requirements/
    ├── rules/
    │   └── RULE-01.md
    ├── needs/
    │   └── SR-01.md
    └── features/
        └── FR-01.md
```

The folder with `understander.yml` is your project folder. Run all commands there. `understander create-folders` creates the folders from `understander.yml` that are missing.

### 2. Write the configuration

In `understander.yml` you define three document types, four block types and three relations. Each document type has a folder under `path`, and `read` reads its documents from there. A relation has a key, such as `derives-from`, and a field name, such as `derives from`, that you write in the documents. To start from a scaffold with a comment on each key instead, run `understander join` in the project folder.

```yaml
iri:
  base: https://example.org/shop/
  vocabulary: https://example.org/shop/onto#

document_types:
  stakeholder-requirement:
    label: Stakeholder requirement
    path: requirements/needs
  business-rule:
    label: Business rule
    path: requirements/rules
  functional-requirement:
    label: Functional requirement
    path: requirements/features

block_types:
  decision:
    abbreviation: dec
  claim:
    abbreviation: clm
  acceptance-criterion:
    abbreviation: ac
    label: Acceptance criterion
  behaviour:
    abbreviation: bhv
    label: Behaviour

relations:
  derives-from:
    field: derives from
    allowed:
      - { from: [functional-requirement], to: [stakeholder-requirement] }
    required: [functional-requirement]
  constrained-by:
    field: constrained by
    allowed:
      - { from: [functional-requirement], to: [business-rule] }
    required: [functional-requirement]
  fulfills:
    field: fulfills
    meaning: The behaviour fulfills the acceptance criterion in the target.
    allowed:
      - {
          from: [functional-requirement],
          from_block: behaviour,
          to: [stakeholder-requirement],
          to_block: acceptance-criterion,
        }
```

For this project, `required` makes both document links mandatory for each functional requirement. `allowed` specifies the types each relation can connect.

- `derives-from` identifies the stakeholder requirement that motivates the feature.
- `constrained-by` identifies the business rule the feature must respect.
- `fulfills` links a specific behaviour to an acceptance criterion.

The first two are [reserved relations](https://github.com/seventips/understander/blob/main/docs/configuration.md#reserved-relations). We define `fulfills` ourselves.

### 3. Write three documents

#### Stakeholder requirement · `requirements/needs/SR-01.md`

```markdown
---
id: SR-01
type: stakeholder-requirement
title: Encourage larger orders
owner: head-of-sales
---

# Encourage larger orders

## Need

The head of sales wants to use free standard shipping as an incentive for customers to add another item before checkout, with the aim of increasing average order value. ^dec-need

## Context

Sales expects customers to be more willing to add another item if they know how little they need to spend to qualify for free standard shipping. ^clm-context

## Acceptance criteria

AC1: Customers below the threshold can tell exactly how much more they need to spend before they start checkout. ^ac-1

AC2: Customers who have reached or exceeded the threshold can tell that their order qualifies for free standard shipping before they start checkout. ^ac-2
```

#### Business rule · `requirements/rules/RULE-01.md`

```markdown
---
id: RULE-01
type: business-rule
title: Free standard shipping threshold
---

# Free standard shipping threshold

An order qualifies for free standard shipping if and only if its value is at least €50.00. ^dec-threshold
```

#### Functional requirement · `requirements/features/FR-01.md`

We use the state-driven pattern from [EARS (Easy Approach to Requirements Syntax)](https://alistairmavin.com/ears/) to specify what the shop displays while the cart is open.

```markdown
---
id: FR-01
type: functional-requirement
title: Show free shipping status in the cart
derives from: "[[SR-01]]"
constrained by: "[[RULE-01]]"
---

# Show free shipping status in the cart

## Behaviour

While the cart is open and its value is below the free shipping threshold, the shop shall display the difference between the threshold and the current cart value as the amount still needed for free standard shipping. (fulfills:: [[SR-01#^ac-1]]) ^bhv-1

While the cart is open and its value meets or exceeds the free shipping threshold, the shop shall display a message confirming that the order qualifies for free standard shipping. (fulfills:: [[SR-01#^ac-2]]) ^bhv-2
```

For example, a customer with €47.50 in the cart sees “Spend another €2.50 for free standard shipping.” Adding an item worth €2.50 changes the message to “Your order qualifies for free standard shipping”.

### 4. Read the documents

```text
$ understander read
3 documents, 7 sections, 7 blocks, 4 relationships, 0 links without a field name
Check the documents with: `understander check`
```

### 5. Check the documents

```text
$ understander check
No findings.
```

To see a finding, remove the line `derives from` from FR-01 and run `read` and `check` again. `check` reports the missing relationship and ends with exit code 1:

```text
$ understander read
3 documents, 7 sections, 7 blocks, 3 relationships, 0 links without a field name
Check the documents with: `understander check`
$ understander check
E-REL-REQUIRED requirements/features/FR-01.md:1 FR-01 has no relationship 'derives from'. It is required for Functional requirement.
```

Put the line back and run `understander read` again.

### 6. Trace the requirement

If sales changes the threshold, which requirements should we review?

```text
$ understander what-if RULE-01
RULE-01
└─ FR-01 'constrained by' RULE-01
```

To find the exact behaviour that tells customers how much more to spend, follow the link to AC1 in the stakeholder requirement.

```sh
understander ask "SELECT ?block WHERE { ?block o:fulfills <SR-01#ac-1> }"
```

| block |
|---|
| FR-01#bhv-1 |

See [Queries](https://github.com/seventips/understander/blob/main/docs/queries.md#the-graph) for the terms you can use in a query.

## Documentation

- [Installation](https://github.com/seventips/understander/blob/main/docs/installation.md): each step on macOS and Windows, the MCP server, CI pipelines and updates
- [Writing documents](https://github.com/seventips/understander/blob/main/docs/documents.md): terms, front matter, links, inline fields and the files that `read` reads
- [Configuration](https://github.com/seventips/understander/blob/main/docs/configuration.md): the keys of `understander.yml`, the reserved relations and block types, and types shared between projects
- [Commands](https://github.com/seventips/understander/blob/main/docs/commands.md): each command with its options and output, exit codes, findings and warnings
- [Queries](https://github.com/seventips/understander/blob/main/docs/queries.md): the terms of the graph, queries to copy and the time a query takes
- [MCP server](https://github.com/seventips/understander/blob/main/docs/mcp-server.md): the tools and their setup in Claude Code, VS Code and Codex
- [Architecture](https://github.com/seventips/understander/blob/main/spec/architecture/architecture.md): system context, containers, components and deployment

## Contributing

We built understander for our own projects and work with it every day. We share it because we think other teams have the same problem, and we would like to hear how you solve it.

- Open an [issue](https://github.com/seventips/understander/issues) to ask a question, share your experience, report a bug or propose a change.
- [CONTRIBUTING.md](https://github.com/seventips/understander/blob/main/CONTRIBUTING.md) explains how to set up the repository and run the tests.
- [SECURITY.md](https://github.com/seventips/understander/blob/main/SECURITY.md) explains how to report a vulnerability privately.
- [Releases](https://github.com/seventips/understander/releases) and [CHANGELOG.md](https://github.com/seventips/understander/blob/main/CHANGELOG.md) list the changes of each version.

## License

Apache License 2.0
