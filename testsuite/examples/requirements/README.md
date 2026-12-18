# Example project requirements engineering

The example is the demo project that the tests refer to. It describes an accessible registration in the namespace `A11Y`. The configuration follows the chain from BABOK: concept, business goal (BR), stakeholder requirement (SR), functional and non-functional requirement (FR, NFR), architecture decision (ADR), specification (SPEC). This chain is content of the demo project; understander itself knows no types.

The documents, the user interviews and the quote in `accessibility-concept` are made up for this example. `check` checks the formal rules that `understander.yml` configures. It does not confirm that a product conforms to WCAG. The assumption `asm-1` in `accessibility-concept` shows how a team documents an assumption and the result it rests on. Three of twelve interviews are too few to support it for a whole target group.

| Folder | Content |
|---|---|
| `documentation/` | project folder with `understander.yml`, 18 Markdown documents and five team commands under `.understander/commands/` |
| `cases/` | 45 error cases that change a copy of `documentation/`, format in [testsuite/README.md](../../README.md) |
| `expected/` | expected results on `documentation/`, format in [testsuite/README.md](../../README.md) |

Paths in this file are relative to `documentation/`.

## Documents

| Folder | Type | Documents |
|---|---|---|
| `wiki/concepts/raw/` | concept, without front matter | `accessibility-concept` |
| `discovery/goals/` | business goal | BR-01, BR-02 |
| `discovery/needs/` | stakeholder requirement | SR-01 to SR-04 |
| `discovery/features/` | functional requirement | FR-01 to FR-04 |
| `discovery/constraints/` | non-functional requirement | NFR-01, NFR-02 |
| `solution/decisions/` | architecture decision | ADR-01 |
| `solution/specifications/` | specification | SPEC-01 to SPEC-04 |

The documents show each way of writing that understander evaluates:

| What it shows | Where |
|---|---|
| An FR exists because of an SR | A11Y/FR-01, front matter `exists because of` |
| Several SRs exist because of one BR | A11Y/SR-01, A11Y/SR-02, A11Y/SR-03 |
| A SPEC describes the solution for FRs | A11Y/SPEC-01, front matter `describes solution for` |
| An ADR exists because of an FR | A11Y/ADR-01, front matter `exists because of` |
| An ADR constrains the solution of a SPEC | A11Y/SPEC-01, A11Y/SPEC-02, front matter `constrained by` |
| An FR succeeds an FR | A11Y/FR-04 succeeds A11Y/FR-03, A11Y/FR-03 stays unchanged |
| An NFR is in conflict with an NFR | A11Y/NFR-02, front matter `in conflict with` |
| An FR implements acceptance criteria of an SR | A11Y/FR-01, front matter `implements` with links to `^ac-1` to `^ac-3` |
| A BR exists because of a chapter of the concept | A11Y/BR-01, front matter `exists because of` with a link to a heading |
| An acceptance criterion applies if another one applies | A11Y/SR-01, inline field `applies if` in the block `^ac-3` |
| A statement exists because of a statement | A11Y/SR-01 block `^clm-1`, A11Y/SPEC-03 block `^dec-1` |
| A quote reproduces a definition word for word | A11Y/FR-01, inline field `cites` in the block `^quo-1` with a link to `^def-screen-reader` in the concept |
| A rationale speaks for a decision | A11Y/FR-04, inline field `speaks for` in the block `^rat-1` with a link to `^dec-1` |
| Tags | BR-01, SR-01, FR-01, FR-02 and SPEC-01 have `release-1`, the only value under `tags` |
| Owner and namespace | Each document with front matter names an owner from `owners`, each `id` the namespace `A11Y` from `namespaces` |

## Team commands

The five team commands under `.understander/commands/`:

| Command | Result on the demo project |
|---|---|
| `open-srs` | A11Y/SR-03: no valid FR or NFR refers to this SR with `exists because of`. |
| `open-acs` | `^ac-1` in A11Y/SR-03 and `^ac-2` in A11Y/SR-04: no valid FR or NFR implements these acceptance criteria. |
| `open-replaced` | A11Y/SPEC-04 describes the solution for the replaced A11Y/FR-03. |
| `in-conflict ID` | A11Y/NFR-01 and A11Y/NFR-02 are in an unresolved conflict. |
| `release-gaps TAG` | For `release-1` the command reports A11Y/FR-02, because A11Y/FR-02 goes back to A11Y/SR-02 and A11Y/SR-02 does not have the tag. |

A document is valid if no other document replaces it.
