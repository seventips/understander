# Writing documents

## Terms

| Term         | Meaning                                                                                                                                                                                                                    |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Document     | Each `.md` file under the `path` of a document type is a document, such as `requirements/features/FR-01.md`.                                                                                                               |
| Front matter | The YAML block between two lines `---` at the start of a document holds `id`, `type`, `title`, `tags`, `owner` and the relationships of the whole document, such as `derives from: "[[SR-01]]"`.                           |
| Section      | Each heading makes a section of its document, such as `# Accessible checkout` in SR-01.                                                                                                                                    |
| Block        | A paragraph, a list item, a table, a quote or a code fence is a block; a list and a heading are blocks when a block ID names them. Only blocks with a block ID stand in the graph, and `read` counts only these.           |
| Block ID     | `^ac-1` at the end of a block gives the block an ID, so that a link such as `[[SR-01#^ac-1]]` can point to it. A block ID consists of the letters A to Z and a to z, digits and hyphens. A table gets its block ID at the end of one of its rows or on a line of its own after it, and a quote, a list and a code fence on a line of its own after the block. If several block IDs name the same block, it carries the last one. A block ID on a line of its own right after the front matter names the document, in a link and in commands such as `about`. |
| Block type   | A block type states how the writer means a block. A block is, for example, a paragraph, a list item or a table. The sentence "The meeting takes place on Mondays." can be a decision that has been made, a proposal that has not been decided yet, or an assumption that is taken as valid without evidence. The wording does not show which of these is meant, so the writer puts a block ID at the end of the block, for a table on a line of its own after it. The abbreviation at the start of a block ID names it, so `^ac-1` marks the block as an acceptance criterion and `^bhv-1` as a behaviour.                                             |
| Relation     | A relation has a key, such as `derives-from`, that stands in `understander.yml` and in queries as `o:derives-from`, and a field name, such as `derives from`, that stands in the documents.                                |
| Relationship | A relationship is an edge in the graph that a document or block marks with the field name of a relation, such as FR-01 derives from SR-01.                                                                                 |
| Inline field | `field:: [[target]]` marks a relationship of the smallest block with a block ID that contains it, such as `(fulfills:: [[SR-01#^ac-1]])` in the block `^bhv-1`.                                                            |
| Mention      | A link without a field name, such as `See [[SR-01]].`, is a mention: it stands in the graph as `u:mentions` of the smallest block with a block ID that contains it, otherwise of the document, and the rules leave it out. |

In a document, you write the field name. With `field: derives from`, the line `derives-from: "[[SR-01]]"` gives the finding `E-FIELD-UNKNOWN`. understander compares field names regardless of upper and lower case and reads several spaces as one.

## Front matter, links and inline fields

In the front matter, `type` is optional, and so is `id` unless the document type requires it with `id_required: true` or `required_metadata`. An empty `id:` or `type:`, such as from a template, counts as a missing key. Without `type`, a document has the type of the folder it is in, and if the folders of several types contain it, the type with the longest `path`. If several types have that same `path`, a document there needs `type`. Without it, you get `E-TYPE-AMBIGUOUS`, and understander doesn't read the file. Without `id`, understander identifies the document by its path, as in `doc/notes/shopping` for `notes/shopping.md`. The title comes from `title`, otherwise from `id`, otherwise from the first level 1 heading without a block ID at its end, otherwise from the file name. `tags` holds a list or a single text, and understander removes a leading `#`. A tag follows the rules of Obsidian: it has no whitespace, isn't only digits and has, of the ASCII characters, only letters, digits, `_`, `-` and `/`, such as `release-1` or `team/web`. Letters with accents and emoji are fine. Obsidian treats `Release-1` and `release-1` as the same tag, so write each tag once per document. `owner` names who is responsible for the document. Other keys without a link, such as `status: draft` or `aliases` and `cssclasses` from Obsidian, stay out of the graph. The part of the `id` before the last `/` is its namespace, `CHK` in `CHK/SR-01`. If the document type has a `prefix`, the part after the last `/` starts with it and a hyphen, `SR-01` for the prefix `SR`.

You write links in the wikilink format of Obsidian, each with an optional alias after `|`:

| Link                            | Target                                                                                                                                                     |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[[SR-01]]`                     | The file `SR-01.md` in the project folder. If no file has this path, the one file whose path ends with `/SR-01.md`, such as `requirements/needs/SR-01.md`. |
| `[[SR-01#^ac-1]]`               | The block with the block ID `ac-1` in this file                                                                                                            |
| `[[SR-01#Accessible checkout]]` | The section with this heading in this file                                                                                                                 |
| `[[#^ac-1]]`                    | The block with the block ID `ac-1` in the same document                                                                                                    |

Upper and lower case do not matter in paths, block IDs and headings, and a path works with and without `.md`. In `[[SR-01#Checkout#Errors]]`, the last heading counts. A link finds a document by its path. The `id` names the document in the graph and in queries, as in `<SR-01>`.

The target of a relationship is a document that `read` reads. A link with a field name to any other file, or to a missing block or heading, gives the finding `E-LINK-TARGET`. If no file fits, the finding names up to three files with a similar name, such as `Link target [[Heizkörper entlüfen]]: no file found. Similar names: Heizkörper entlüften, Heizung entlüften`. If each link under a required field name has no target, `check` reports only `E-LINK-TARGET` and not also the missing relationship. A mention without such a target, such as the image `![[flow.png]]`, stays out of the graph. Inside a code fence, understander reads no headings, block IDs, links and inline fields, and it reads no inline fields in code spans and no links in headings.

You can write an inline field in parentheses or square brackets in the text, or as a line of its own in the block. Square brackets can hold several links, separated by commas.

```markdown
The form announces each error message through a live region. (fulfills:: [[SR-01#^ac-1]]) ^bhv-1

The form moves the focus to an error summary that the screen reader reads aloud. [fulfills:: [[SR-01#^ac-1]]] ^bhv-2

Each error message has the role `alert`, so the screen reader announces it when it appears.
fulfills:: [[SR-01#^ac-1]] ^bhv-3
```

## Tips for writing

1. Put relationships of the whole document in the front matter, and relationships of a part as an inline field in a block with a block ID.
2. Give a statement that other documents link to a block of its own with a block ID. If a paragraph holds several statements, you can split it, so that each statement gets its own address.
3. Start the block ID with the abbreviation of the block type. That's how understander knows the block type of the block.
4. Put a blank line between two blocks, and before and after a block ID on a line of its own. That way Obsidian, GitHub, VS Code and understander draw the same boundaries between blocks.
5. Write a relationship in both directions in one document. The reserved relation `conflicts-with` and a relation with `both_directions: true` apply to both documents. With `write_once: true`, you write such a relationship in one of them, and the same relationship in both documents gives the finding `E-REL-TWICE`.

## Files that `read` reads

`read` reads the files ending in `.md`, in lower case, under the `path` of each document type, and skips files and folders whose name starts with `.`, such as `.obsidian` or `.git`. It reads only files whose resolved path lies in the project folder. A symbolic link to a file in the project folder is read under the name of the link, a link to a file outside is skipped. If the `path` of a document type is a symbolic link or, under Windows, a junction, `read` reads it when its target lies in the project folder. Below it, `read` does not enter a folder that is a link or a junction. If `.understander` or `.understander/local` is a link or a junction, `read` ends with exit code 2 before it writes anything.

The same check applies to `understander.yml`, the files under `import`, the file of `ask --file`, `graph.ttl` and `index.sqlite`. If one of them leads outside the project folder, the command ends with exit code 2. If `graph.ttl` or `index.sqlite` is a symbolic link, `read` replaces the link with the file and leaves the file it points to as it is. A symbolic link at `index.sqlite-journal`, `index.sqlite-wal` or `index.sqlite-shm`, the files that SQLite creates next to the index, `read` removes before it writes.
