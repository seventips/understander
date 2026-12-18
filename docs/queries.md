# Queries

`ask` answers a question with a SPARQL query on the graph that `read` builds. The graph consists of triples. Each triple states one fact as subject, predicate and object, such as `<FR-01> u:title "Announce form errors"`. A query writes a pattern of triples with variables such as `?fr`, and `ask` returns each combination of values that matches the pattern. The tables below list the names a query uses. Queries to copy shows queries for frequent questions.

## The graph

A prefix stands for the common start of a group of IRIs, so `o:derives-from` is short for the value of `iri.vocabulary` followed by `derives-from`. `ask` declares `u:`, `o:` and `rdfs:`, so a query uses them without `PREFIX` lines. `xsd:` appears only in the output.

| Prefix  | Namespace                               | Content                                                                |
| ------- | --------------------------------------- | ---------------------------------------------------------------------- |
| `u:`    | `https://example.org/understander#`     | Classes and properties of understander                                 |
| `o:`    | `iri.vocabulary`                        | Document types, block types and relations of the project, by their key |
| `rdfs:` | `http://www.w3.org/2000/01/rdf-schema#` | `rdfs:label`                                                           |
| `xsd:`  | `http://www.w3.org/2001/XMLSchema#`     | Data types in the output of CONSTRUCT and DESCRIBE                     |

Each document, section and block is a node of the graph. A query writes a node in angle brackets, relative to `iri.base`:

| Node                                | In a query                                                                                                           | Example                                                                |
| ----------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| Document with `id`                  | The id                                                                                                               | `<FR-01>`                                                              |
| Document without `id`               | `doc/` and the path without `.md`                                                                                    | `<doc/notes/shopping>`                                                 |
| Section                             | Document, `#` and the heading in lower case with `-` for spaces, encoded as described under Identifiers in the graph | `<SR-01#accessible-checkout>`                                          |
| Block                               | Document, `#` and the block ID in lower case without `^`                                                             | `<SR-01#ac-1>`                                                         |
| Document type, block type, relation | `o:` and the key                                                                                                     | `o:functional-requirement`, `o:acceptance-criterion`, `o:derives-from` |

`read` writes the following triples. In the first column, `?d` stands for a document, `?s` for a section, `?b` for a block, `?n` for any of them and `?r` for a relation.

| Triple                                       | Meaning                                                                                              |
| -------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `?d a u:Document , o:functional-requirement` | A document with its document type                                                                    |
| `?s a u:Section`                             | A section                                                                                            |
| `?b a u:Block , o:acceptance-criterion`      | A block with a block ID, with its block type if the abbreviation names one                           |
| `?n u:document ?d`                           | The document a node belongs to. A document belongs to itself.                                        |
| `?n u:partOf ?d`                             | The document of a section or block                                                                   |
| `?n u:file "requirements/needs/SR-01.md"`    | The path of the file relative to the project folder, with `/`                                        |
| `?n u:line 9`                                | The line where the node starts, 1 for a document                                                     |
| `?d u:title "Accessible checkout"`           | The title of a document                                                                              |
| `?d u:tag "release-1"`                       | A tag from the front matter, without `#`                                                             |
| `?d u:owner "product"`                       | The owner from the front matter                                                                      |
| `?s u:heading "Accessible checkout"`         | The text of a heading                                                                                |
| `?b u:text "…"`                              | The text of a block without inline fields, block ID, list markers and checkboxes                     |
| `?b u:inSection ?s`                          | The section the block stands in                                                                      |
| `?source o:derives-from ?target`             | A relationship. The source is a document or block, the target a document, section or block.          |
| `?source u:mentions ?target`                 | A mention                                                                                            |
| `?t a u:DocumentType` or `?t a u:BlockType`  | A document type or block type from the configuration                                                 |
| `?t rdfs:label "Functional requirement"`     | The `label` from the configuration                                                                   |
| `?t u:abbreviation "ac"`                     | The abbreviation of a block type                                                                     |
| `?r a u:Relation`                            | A relation                                                                                           |
| `?r rdfs:label "derives from"`               | The field name of a relation                                                                         |
| `?r u:meaning "…"`                           | The meaning of a relation, for a reserved relation from understander in the language from `language` |

## Queries to copy

The outputs come from the [quick start](../README.md#quick-start) project. Copy a query and swap in your own types and relations.

All documents of a type:

```text
$ understander ask "SELECT ?document ?title WHERE { ?document a o:functional-requirement ; u:title ?title } ORDER BY ?document"
document  title
--------  --------------------
FR-01     Announce form errors
```

All relationships from and to a document and its parts:

```text
$ understander ask "SELECT ?source ?relation ?target WHERE { ?source ?relation ?target . ?relation a u:Relation . { ?source u:document <SR-01> } UNION { ?target u:document <SR-01> } } ORDER BY ?source ?relation ?target"
source       relation        target
-----------  --------------  ----------
FR-01        o:derives-from  SR-01
FR-01#bhv-1  o:fulfills      SR-01#ac-1
```

All blocks of a block type with their text:

```text
$ understander ask "SELECT ?block ?text WHERE { ?block a o:acceptance-criterion ; u:text ?text } ORDER BY ?block"
block       text
----------  -------------------------------------------------------------
SR-01#ac-1  A screen reader announces each error message when it appears.
```

All documents of a type without a given relationship. Without the line `derives from` in FR-01, the query lists FR-01:

```text
$ understander ask "SELECT ?document WHERE { ?document a o:functional-requirement . MINUS { ?document o:derives-from ?target } } ORDER BY ?document"
No results.
```

## `SERVICE` in queries

`ask` rejects a query with the keyword `SERVICE`, in any case and also written with an escape such as `\u0053ERVICE`. `SERVICE` in a comment, a string, an IRI, a variable such as `?service` or a prefixed name such as `o:service` is no keyword. The check also treats a prefix containing `service`, such as `services:`, as a possible keyword. Use another prefix for that namespace.

## Identifiers in the graph

The output shows an identifier as it is written, such as `doc/notes/My plan` for `notes/My plan.md`. In the graph, each character that an IRI does not allow is encoded as `%XX`, such as a space as `%20` and a backtick as `%60`. Letters, digits, umlauts and `-._~!$&'()*+,;=:@/?` stay as they are. A query writes `<doc/notes/My%20plan>` and, for the heading ``## Command `read` `` in SR-01, `<SR-01#command-%60read%60>`. `ask --json`, the commands of your team with `--json`, CONSTRUCT, DESCRIBE and `graph.ttl` contain the full IRIs in encoded form.

## Query time

pyoxigraph evaluates `FILTER NOT EXISTS` once for each row of the outer pattern, so the time of such a query can grow faster than the number of documents. `MINUS` evaluates its block once and then removes the rows that match a row of the block in the shared variables.

The following query lists the functional requirements with a tag that derive from no document with the same tag:

```sparql
SELECT ?tag ?document WHERE {
  ?document a o:functional-requirement ; u:tag ?tag .
  FILTER NOT EXISTS {
    ?document o:derives-from ?target .
    ?target u:tag ?tag .
  }
}
ORDER BY ?tag ?document
```

The same query with `MINUS`:

```sparql
SELECT ?tag ?document WHERE {
  ?document a o:functional-requirement ; u:tag ?tag .
  MINUS {
    ?document o:derives-from ?target .
    ?target u:tag ?tag .
  }
}
ORDER BY ?tag ?document
```

In this example, both forms give the same result: `?document` and `?tag` have a value in each row of the outer pattern, and both stand in the pattern of the block. `MINUS` compares only the variables that have a value on both sides. A block without such a variable removes no row, so the first of the following queries lists every stakeholder requirement:

```sparql
SELECT ?sr WHERE { ?sr a o:stakeholder-requirement . MINUS { ?fr o:derives-from ?target } }
SELECT ?sr WHERE { ?sr a o:stakeholder-requirement . MINUS { ?fr o:derives-from ?sr } }
```

The second query lists the stakeholder requirements from which no document derives. Other queries can give different results in the two forms, for example when a variable comes from `OPTIONAL` and has no value in some rows. If you switch a query from one form to the other, you can save both forms in the project folder and compare their output on your project. The two files should be equal:

```text
$ understander ask --max-rows 0 --max-output-bytes 0 --file old.rq > old.md
$ understander ask --max-rows 0 --max-output-bytes 0 --file new.rq > new.md
$ diff old.md new.md
```

In PowerShell, `fc.exe old.md new.md` compares the files. `fc` alone is a PowerShell alias for `Format-Custom`. For a query that runs longer than 60 seconds, set a higher limit, such as `--timeout 300`.
