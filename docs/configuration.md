# Configuration

In `understander.yml` you define the document types, block types and relations of your project. Field names and labels can be in the language of your team.

| Key                            | Content                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `iri`                          | `base` for the IRIs of the documents, `vocabulary` for the types and relations in the graph. `base` ends with `/` and contains no `?` and no `#`. understander appends each key to `vocabulary`: with `https://example.org/shop/onto#`, the relation `derives-from` becomes `https://example.org/shop/onto#derives-from`.                                                                                                                                                             |
| `language`                     | Language of the messages, findings, help texts and outputs: `de` or `en`, default `en`. The output is the same on every computer, whatever language the system uses.                                                                                                                                                                                                                                                                                                                  |
| `max_file_size_mib`            | Largest file in MiB that `read` reads, a whole number of 0 or more, default `1`. A larger file gives the finding `E-FILE-SIZE`, `0` removes the limit.                                                                                                                                                                                                                                                                                                                                |
| `document_types`               | Types of documents. understander reads the `.md` files under `path`, with subfolders. `path` is relative to the project folder, `.` stands for the whole folder, and `\` counts as `/`. The required `label` names the type in findings, such as `Functional requirement`. With `id_required: true`, each document of the type needs an `id` in the front matter. `required_metadata` lists what each document of the type needs in its front matter, from `id`, `title`, `owner` and `tags`. With `prefix`, such as `FR`, the part of each `id` after the last `/` starts with the prefix and a hyphen, as in `CHK/FR-01`. A prefix starts with a letter and has letters and digits, with a hyphen only between two of them, because in lowercase it is also the name of the file of the type in the skill. `description` and `prefix` appear in `explain`. `color`, such as `#dae8fc`, fills the documents of the type in `visualize`, default `#ffffff`. |
| `block_types`                  | Block types. A block type states how the writer means a block. A block is, for example, a paragraph, a list item or a table. The sentence "The meeting takes place on Mondays." can be a decision that has been made, a proposal that has not been decided yet, or an assumption that is taken as valid without evidence. The wording does not show which of these is meant, so the writer puts a block ID at the end of the block, for a table on a line of its own after it. The `abbreviation` starts the block ID, so `^ac-1` marks the block as an acceptance criterion. `label` is required for a block type with a key of your own. A reserved block type gets its label from understander, and `label` changes it. `description` appears in `explain`. A block type is one of the [reserved block types](#reserved-block-types), without `description`, or has a key of your own. |
| `relations`                    | Relations with the field name used in the documents and their rules: `allowed`, `required`, `acyclic`, `max_incoming`, `max_outgoing`, `incompatible`, `same_type` and `write_once`. A relation is one of the [reserved relations](#reserved-relations) or has a key of your own and a `meaning`. `both_directions: true` marks a relation with a key of your own that applies to both documents.                                                                                                  |
| `owners`, `namespaces`, `tags` | Allowed values of `owner`, of the namespace of an `id` and of the tags, see [Allowed owners, namespaces and tags](#allowed-owners-namespaces-and-tags).                                                                                                                                                                                                                                                                                                                               |
| `warnings`                     | Warnings that `check` prints after the findings, see [Warnings](commands.md#warnings). Without it, `check` prints none. |

A relation takes these keys:

| Key               | Content                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `field`           | Field name in the documents, default the key. `id`, `type`, `title`, `tags`, `owner`, `aliases` and `cssclasses` are keys of the front matter and can't be a field name.                                                                                                                                                                                                                                                                                        |
| `meaning`         | Meaning from the view of the document that holds the relationship. Required for a relation with a key of your own. A reserved relation gets its meaning from understander and gives an error with this key.                                                                                                                                                                                                                                                     |
| `color`           | Colour of the edges in `visualize`, such as `#28a745`, default `#555555`                                                                                                                                                                                                                                                                                                                                                                                        |
| `allowed`         | A list of combinations of source and target. `from` and `to` list document types, `from_block` and `to_block` name a block type. Without `from_block`, the source can be the document or any of its blocks, and the same holds for `to_block` and the target. `from` and `to` are optional, and without them each document type fits. A relationship outside these combinations gives the finding `E-REL-TYPE`. Without `allowed`, each combination is allowed. A combination can also carry `max_outgoing` and `max_incoming`, which count only the relationships that fit the combination. With `required: true`, each document of the types under `from` needs a relationship that fits the combination, otherwise `check` reports `E-REL-REQUIRED`. |
| `required`        | Document types whose documents need at least one relationship of this relation, in the front matter or in one of their blocks                                                                                                                                                                                                                                                                                                                                   |
| `acyclic`         | `true`: no chain of this relation leads back to its start. A relationship from a document to itself counts as a cycle. A block counts as a node of its own, so a relationship from a block of A to B and one from B to A form no cycle. |
| `max_incoming`    | Largest number of relationships of this relation to the same target. More give the finding `E-REL-MAX`.                                                                                                                                                                                                                                                                                                                                                         |
| `max_outgoing`    | Largest number of relationships of this relation from the same source, a document or a block. More give the finding `E-REL-MAX-OUT`.                                                                                                                                                                                                                                                                                                                            |
| `incompatible`    | Relations that conflict with this one: if both connect the same source and target, `check` reports `E-REL-CONFLICT`                                                                                                                                                                                                                                                                                                                                             |
| `same_type`       | `true`: source and target of each relationship have the same document type. For a block, the type of its document counts. Otherwise `check` reports `E-REL-TYPE`. |
| `both_directions` | `true`: the relationship applies to both documents. Only for a relation with a key of your own.                                                                                                                                                                                                                                                                                                                                                                 |
| `write_once`      | `true`, only for a relation that applies in both directions: the relationship stands in one of the two documents. As with `acyclic`, a block counts as a node of its own. |

For example, a business goal derives from at most one higher business goal, so that the goals form a tree, while a functional requirement can derive from several stakeholder requirements:

```yaml
allowed:
  - { from: [business-requirement], to: [business-requirement], max_outgoing: 1 }
  - { from: [functional-requirement], to: [stakeholder-requirement] }
```

understander checks `understander.yml` before each command. An error ends the command with exit code 2 and a message that names the type or relation. Errors are, among others:

- a missing `iri.base` or `iri.vocabulary`,
- a key that understander doesn't know, on any level,
- a key of a type or relation with other characters than lowercase letters, digits and hyphens, or one that doesn't start with a letter,
- an `abbreviation` with other characters than lowercase letters, or the same abbreviation twice,
- a `prefix` that doesn't start with a letter or has other characters than letters and digits, with a hyphen only between two of them,
- a document type without `path` or `label`, a `path` that is absolute or contains `..`, and a block type without `abbreviation` or `label`,
- a value under `required_metadata` other than `id`, `title`, `owner` and `tags`, or under `warnings` other than `description`,
- `meaning` or `both_directions` at a reserved relation, and `description` at a reserved block type,
- a combination with `required: true` without `from`,
- two relations with the same field name,
- the same key under `document_types` and `block_types`, such as `decision` for a document type and for the reserved block type, because both would become `o:decision` in the graph and each block of the block type would count as a document of the type,
- `acyclic` together with `both_directions: true` or at `conflicts-with`, because a relation in both directions always forms a cycle,
- an `owner` of a namespace that is missing under `owners`,
- a `color` other than `#` with 3 or 6 hexadecimal digits.

## Reserved relations

understander reserves nine keys of relations. For each of them, understander sets the meaning and whether `why` and `what-if` follow it. You use a reserved relation by listing its key under `relations`, with the field name, colour and rules your project needs, such as `allowed`, `required` and `acyclic`. `meaning` and `both_directions` give an error there. `why` and `what-if` follow only the reserved relations. Relations with a key of your own count in `about`, `path`, `visualize`, `check`, queries and the commands of your team.

| Key              | Meaning                                                                                                                              | `why` | `what-if` | Connects                |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------ | ----- | --------- | ----------------------- |
| `derives-from`   | The source exists because the target exists.                                                                                         | yes   | yes       | documents and parts     |
| `resolves`       | The source describes the solution to a problem or the answer to a question stated in the target.                                    | yes   | yes       | documents and parts     |
| `constrained-by` | The target sets binding limits that the source must keep to.                                                                         | no    | yes       | documents and parts     |
| `informed-by`    | The source received hints or context from the target without depending on it.                                                        | no    | yes       | documents and parts     |
| `conflicts-with` | The source and the target contradict each other, and the contradiction is not resolved. The relationship applies in both directions. | no    | yes       | documents and parts     |
| `supersedes`     | The source takes the place of the target. The target is replaced from then on.                                                       | no    | no        | target is a document    |
| `quotes`         | The source reproduces a passage from the target word for word.                                                                       | yes   | yes       | documents and parts     |
| `supports`       | The source is an argument for the statement in the target.                                                                           | no    | yes       | parts                   |
| `opposes`        | The source is an argument against the statement in the target. Both can hold at the same time.                                      | no    | yes       | parts                   |

The source of a relationship is the document if it stands in the front matter, and the block if it stands as an inline field. The target is a part if the link has a block ID or a heading after `#`, such as `[[FR-01#^dec-1]]`, otherwise the whole document. A relationship `supersedes` with a part as target, and a relationship `supports` or `opposes` in the front matter or with a whole document as target, gives the finding `E-RELATION-LEVEL`.

A document that a relationship `supersedes` points to is replaced, and `about`, `why` and `what-if` name each of its successors. With `language: de`, `explain` and the graph give the meanings in German.

## Reserved block types

understander reserves ten keys of block types. For each of them, understander sets the meaning. You use a reserved block type by listing its key under `block_types`, with the `abbreviation` your project needs. understander gives it the label from the table, in German with `language: de`, and `label` changes it. `description` gives an error there. `explain` marks the block type as reserved and gives its meaning from understander, in German with `language: de`. Your project lists only the block types it uses, and block types with a key of your own work as before.

| Key            | Label        | Meaning                                                                                                                          |
| -------------- | ------------ | -------------------------------------------------------------------------------------------------------------------------------- |
| `decision`     | Decision     | A decision that has been made.                                                                                                   |
| `rationale`    | Rationale    | A reason for or against a statement. This includes the reason for a decision, a proposal or a claim, a purpose and an objection. |
| `proposal`     | Proposal     | A decision that someone recommends and that has not been made yet.                                                               |
| `claim`        | Claim        | A statement that needs evidence.                                                                                                 |
| `assumption`   | Assumption   | A statement that is taken as valid without evidence.                                                                             |
| `quote`        | Quote        | A passage taken word for word from a source.                                                                                     |
| `definition`   | Definition   | Sets what a term means in the project.                                                                                           |
| `question`     | Question     | A question that the text asks, open or answered.                                                                                 |
| `out-of-scope` | Out of scope | A matter that explicitly does not belong to a named subject. The subject can be a document, a process, a project or a service.   |
| `statement`    | Statement    | A statement that another text can rely on.                                                                                       |

understander takes the block type of a block only from the abbreviation at the start of its block ID, such as `^dec-1` for a block type with the abbreviation `dec`.

A key names either a document type or a block type. If your project has a document type `decision`, rename it, such as to `decision-record`, before you use the reserved block type `decision`.

## Allowed owners, namespaces and tags

With the sections `owners`, `namespaces` and `tags` you list the values that your documents may use. Each key is an allowed value and can carry a `label` and a `description`. An entry under `namespaces` can also name its `owner`, a key from `owners`.

```yaml
owners:
  product: { label: Product, description: Requirements and business rules. }
namespaces:
  CHK: { label: Checkout, description: Payment and order completion., owner: product }
tags:
  release-1: { description: Scope of the first release. }
```

For each section you set, `read` reports a value outside it: `E-OWNER-UNKNOWN` for `owner`, `E-NAMESPACE-UNKNOWN` for the namespace of an `id` and `E-TAG-UNKNOWN` for a tag, each at the line of the key in the front matter. So with the sections above, `id: CHK/SR-01` is fine and `id: CO/SR-01` gives `E-NAMESPACE-UNKNOWN`. An `id` without `/` and a document without `owner` give no finding. A section without entries, such as `tags:` or `tags: {}`, counts as a section you have not set. `explain` prints the allowed values.

## Share types and relations between projects

If several projects use the same document types, block types and relations, you can keep them in one file in a repository of its own, which each project includes as a Git submodule. The file holds `iri.vocabulary`, `document_types` without `path`, `block_types` and `relations`, here with the types and relations of the [quick start](../README.md#quick-start):

```yaml
iri:
  vocabulary: https://example.org/shared/onto#

document_types:
  stakeholder-requirement: { label: Stakeholder requirement, id_required: true }
  functional-requirement: { label: Functional requirement, id_required: true }

block_types:
  acceptance-criterion: { abbreviation: ac, label: Acceptance criterion }
  behaviour: { abbreviation: bhv, label: Behaviour }

relations:
  derives-from:
    field: derives from
    acyclic: true
    allowed:
      - { from: [functional-requirement], to: [stakeholder-requirement] }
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

In `understander.yml`, `import.ontology` names this file, and `paths` gives each document type its folder in your project. `import.commands` names a folder with commands of your team, which count in addition to those under `.understander/commands/`:

```yaml
iri:
  base: https://example.org/shop/
import:
  ontology: shared/ontology.yml
  commands: shared/commands
paths:
  stakeholder-requirement: requirements/needs
  functional-requirement: requirements/features
```

understander reads only files in the project folder, so the paths under `import` are relative to it and lie inside it. Add the shared repository as a submodule in the folder `shared`:

```sh
git submodule add <URL of the shared repository> shared
```

To take over a new version, run `git submodule update --remote shared`, commit the change in your project and run `understander read`. To clone a project with a submodule, use `git clone --recurse-submodules`.

With `import.ontology`, `understander.yml` holds only `iri.base`, `language`, `max_file_size_mib`, `import`, `paths`, `owners`, `namespaces` and `tags`. A document type without an entry in `paths` has no folder of its own. `read` reads only the folders under `paths`, so its documents lie in the folder of another type and name their type with `type:` in the front matter. If the folder under `import.commands` and `.understander/commands/` both hold a file with the same name, understander shows a warning with both paths, and the command is not available. After a change to the imported file, run `understander read`, as after a change to `understander.yml`.
