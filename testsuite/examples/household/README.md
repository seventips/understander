# Example project household

The example shows understander for a purpose outside requirements engineering. A household documents in Markdown how recurring tasks are done, what was noticed during maintenance and why a purchase was decided. The files are named the way people name notes in Obsidian, with spaces. No document has an `id`, each one has its path as its ID.

The documents, logs and observations are made up for this example.

The example is there to try things out. `documentation/` is the project folder with `understander.yml`, the documents and the team commands under `.understander/commands/`. Paths in this file are relative to `documentation/`.

```sh
cd testsuite/examples/household/documentation
understander read
understander check
understander ask --file .understander/commands/open-observations.rq
```

## Configuration

| Document type | Folder | Block type |
|---|---|---|
| Instruction | `instructions/` | Step, such as `^step-1` |
| Note | `notes/` | – |
| Maintenance log | `logs/` | Observation, such as `^observation-1` |
| Decision | `decisions/` | Reason, such as `^reason-1` |

The block type in maintenance logs is called Observation and not Finding, so that it differs from the findings that `check` reports. Observation and Reason use the reserved block types `claim` and `rationale`, whose meaning understander sets. Step is the block type `step` with its own key.

| Field name | Relation | Rules |
|---|---|---|
| `performed per` | `performed-per` | from the maintenance log to the instruction. Every maintenance log needs it. |
| `based on` | `derives-from` | from a decision or instruction to an observation or a note. Every decision needs it, from the front matter or from one of its reasons. |
| `informed by` | `informed-by` | from a decision or instruction to an observation or a note |
| `prerequisite` | `requires` | from one instruction to another, without a cycle |
| `replaces` | `supersedes` | between instructions and between decisions. A document has at most one successor, and `contradicts` does not stand between the same documents at the same time. |
| `contradicts` | `conflicts-with` | between instructions and notes. The relationship applies in both directions and stands in only one of the two documents. |
| `speaks for` | `supports` | from a reason in a decision to a part of a decision |

`derives-from`, `informed-by`, `supersedes`, `conflicts-with` and `supports` are reserved relations. understander sets their meaning, and `why` and `what-if` follow only them. `performed-per` and `requires` are relations with their own key.

## Documents

| What it shows | Where |
|---|---|
| An instruction requires another one | `instructions/Descale washing machine.md`, front matter |
| A step mentions an instruction without a field name | `instructions/Descale washing machine.md`, `^step-1` |
| An instruction replaces an older one | `instructions/Bleed radiators.md` replaces `instructions/Bleed the heating.md`. The old instruction stays unchanged. |
| A note informs an instruction | `instructions/Bleed radiators.md`, front matter |
| A note contradicts a step | `notes/Tip from the plumber.md`, link to `^step-1` of the old instruction |
| A maintenance log follows an instruction | all three files under `logs/`, front matter |
| A reason is based on two observations from two logs | `decisions/Buy new washing machine.md`, `^reason-1` with an inline field in square brackets |
| Reasons speak for the decision | `decisions/Buy new washing machine.md`, `^reason-1` to `^reason-3` with `speaks for` on the section of the heading `# Buy new washing machine` |

## Results when you try it

- `read` reads 9 documents with 17 sections, 23 blocks, 13 relationships and one mention.
- `check` reports no finding.
- `open-observations` names three observations that nothing refers to: `^observation-1` in `logs/2026-03-14 Washing machine descaled.md` and `^observation-1` and `^observation-2` in `logs/2026-11-02 Heating bled.md`.
- `after-replaced-instruction` names `logs/2026-11-02 Heating bled.md`. It follows `instructions/Bleed the heating.md`, and `instructions/Bleed radiators.md` replaces this instruction.
- `logs-for` with the instruction `instructions/Descale washing machine.md` names the four observations from the two logs of the washing machine.
