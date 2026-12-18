"""understander explain: explain the configuration or one of its entries."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import commands, rules, status
from understander.cli.output import (
    EXIT_OK,
    joined,
    output_table,
    print_json,
    say,
    section,
    stdout_is_terminal,
    table_block,
)
from understander.config import (
    BLOCK_TYPE_EXPLANATION,
    REQUIRED_METADATA,
    RESERVED,
    RESERVED_BLOCK_TYPES,
    RESERVED_WORDING,
    WORDING_RULE,
    Config,
    Relation,
    Value,
    folder_name,
)
from understander.core import (
    Entry,
    Sections,
    by_key,
    explain_data,
    explained,
    level,
    load_config,
    printable,
    syntax_rows,
)
from understander.i18n import N_, _, all_of

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(
    subparsers: argparse._SubParsersAction[CommandParser],
    team: list[commands.TeamCommand],
) -> None:
    explain = subparsers.add_parser(
        "explain",
        help=_("explain the configuration or one of its entries"),
        description=_(
            "Explain the current understander.yml with the team commands: each section with a "
            "paragraph and a table, the rules as sentences, the reserved block types and "
            "relations that the project does not use and the syntax that understander reads. "
            "With KEY only the document type, block type or relation with this key, a document "
            "type or block type also by its label, a relation also by its field name."
        ),
    )
    explain.add_argument(
        "key",
        nargs="?",
        metavar=_("KEY"),
        help=_(
            "key of a document type, block type or relation, also of a reserved one that the "
            "project does not list"
        ),
    )
    explain.add_argument(
        "--types",
        action="store_true",
        help=_("only the document types and block types"),
    )
    explain.add_argument(
        "--relations",
        action="store_true",
        help=_("only the relations"),
    )
    explain.add_argument(
        "--registry",
        action="store_true",
        help=_("only the owners, namespaces and tags"),
    )
    explain.add_argument(
        "--syntax",
        action="store_true",
        help=_("only the syntax that understander reads"),
    )
    explain.add_argument(
        "--json",
        action="store_true",
        help=_("print the configuration as JSON"),
    )
    explain.set_defaults(handler=run_explain, team_commands=team)


def run_explain(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    sections = Sections.of(
        types=args.types, relations=args.relations, registry=args.registry, syntax=args.syntax
    )
    if args.json:
        print_json(explain_data(config, args.team_commands, args.key, sections))
    elif args.key is not None:
        entries = explained(config, args.key, sections)
        say("\n".join(joined([entry_lines(config, e) for e in entries])))
    else:
        say("\n".join(explain_lines(config, args.team_commands, sections)))
    return EXIT_OK


# What a reserved relation connects, the value of level in JSON
LEVELS = {
    "documents_and_parts": N_("documents and parts"),
    "parts": N_("only parts"),
    "target_document": N_("only a document as target"),
}


def yes(value: bool) -> str:  # noqa: FBT001 - one value, shown as yes or no
    return _("yes") if value else _("no")


# Babel finds _() inside an f-string only from Python 3.12 on, so each text stands outside of one


def front_example(field: str, *, block: bool = False) -> str:
    """A relationship in the front matter, with the field name of the project; with block, the
    target is a block, as for a relation whose every combination has to_block."""
    # Translators: placeholder for the target of a link in an example
    target = _("target") + ("#^ID" if block else "")
    # In backticks, so that the output saved as a note gives no relationship
    return f'`{field}: "[[{target}]]"`'


def inline_example(field: str, *, part: bool = False) -> str:
    """A relationship as an inline field, with the field name of the project; with part, the
    target is a block, as for a relation that connects only parts."""
    target = _("target") + ("#^ID" if part else "")
    return f"`({field}:: [[{target}]])`"


SYNTAX_PARAGRAPH = N_(
    "understander reads Markdown the way Obsidian does. The table shows how to write front "
    "matter, blocks, block IDs, inline fields and links so that understander reads them, and "
    "which findings `check` reports when a document departs from it."
)


def explain_lines(
    config: Config, team: list[commands.TeamCommand], sections: Sections
) -> list[str]:
    """Each section with heading, paragraph and table, like the result of ask."""
    blocks: list[list[str]] = []
    if sections.types:
        blocks += _type_blocks(config)
    if sections.relations:
        blocks += _relation_blocks(config)
    if sections.registry:
        for title, values, owner, paragraph in (
            (
                _("Owners"),
                config.owners,
                False,
                _("Values that owner may have in the front matter."),
            ),
            (
                _("Namespaces"),
                config.namespaces,
                True,
                _(
                    "Values that the part of an id before the last / may have. The column owner "
                    "names the owner from owners that is responsible for the namespace. For the "
                    "owner of a document, `check` only tests whether it is listed under owners."
                ),
            ),
            (_("Tags"), config.tags, False, _("Values that tags may have in the front matter.")),
        ):
            blocks.append(registry_block(title, values, owner=owner, paragraph=paragraph))
    if sections.rest:
        rows = [
            [
                c.name,
                ", ".join(p.name + (" (text)" if p.text else "") for p in c.params),
                c.description,
            ]
            for c in sorted(team, key=lambda c: c.name.casefold())
        ]
        header = [_("name"), _("parameters"), _("description")]
        paragraph = _(
            "SPARQL queries under .understander/commands/ that understander offers as commands."
        )
        blocks.append(table_block(_("Commands of the team"), header, rows, paragraph))
    if sections.syntax:
        rows = [list(row) for row in syntax_rows(config)]
        header = [_("element"), _("rule")]
        blocks.append(table_block(_("Syntax"), header, rows, _(SYNTAX_PARAGRAPH)))
    return joined(blocks)


def _type_blocks(config: Config) -> list[list[str]]:
    """Document types, block types and the reserved block types that the project does not use."""
    rows = [
        [
            t.key,
            t.label,
            t.prefix or "",
            ", ".join(k for k in REQUIRED_METADATA if t.requires(k)),
            t.path or "",
            t.description or "",
        ]
        for t in by_key(config.document_types.values())
    ]
    header = [_("key"), _("label"), _("prefix"), _("required"), _("path"), _("description")]
    paragraph = _(
        "A document type groups documents of the same kind, such as logs, instructions or "
        "requirements. The same required metadata and rules apply to them. understander reads "
        "only the files in the folders under path and their subfolders. It recognizes the type by "
        "the folder or by type: in the front matter, which names the key of the type and takes "
        "precedence over the folder. If the type has a prefix, the id begins with this prefix and "
        "a hyphen, for an id with / the part after the last /."
    )
    shared = [
        printable(
            _(
                "The document types {types} share the folder {folder}. A document there names its "
                "type with type: in the front matter."
            ).format(types=all_of(keys), folder=folder_name(path))
        )
        for path, keys in config.shared_folders().items()
    ]
    block = table_block(_("Document types"), header, rows, paragraph)
    blocks = [[*block, *([""] if shared else []), *shared]]
    block_types = by_key(config.block_types.values())
    rows = [
        [p.key, p.abbreviation, p.label, yes(p.reserved), p.description or ""] for p in block_types
    ]
    header = [_("key"), _("abbreviation"), _("label"), _("reserved"), _("description")]
    if block_types:
        begins = _(
            "It begins with the abbreviation of the block type and a hyphen, such as "
            "`^{abbreviation}-1`."
        ).format(abbreviation=block_types[0].abbreviation)
    else:
        begins = _("It begins with the abbreviation of the block type and a hyphen.")
    reserved = _(
        "Rules and commands of the team can refer to a block type. For a reserved block type, "
        "understander sets the key and the meaning, the same in every project, so that agents "
        "and queries find it under the same key in every project. The column description then "
        "shows the meaning from understander. The project chooses the abbreviation and can "
        "change the label from understander; otherwise understander handles it like any other "
        "block type."
    )
    paragraph = f"{_(BLOCK_TYPE_EXPLANATION)} {begins} {reserved}"
    blocks.append(table_block(_("Block types"), header, rows, paragraph))
    unused = sorted(config.unused_block_types(), key=str.casefold)
    if unused:
        rows = [
            [key, _(RESERVED_BLOCK_TYPES[key].label), _(RESERVED_BLOCK_TYPES[key].meaning)]
            for key in unused
        ]
        block = table_block(
            _("Reserved block types that the project does not use"),
            [_("key"), _("label"), _("meaning")],
            rows,
            _(
                "To use one, add its key under block_types, with abbreviation. label changes the "
                "label from understander."
            ),
        )
        taken = [taken_sentence(key) for key in config.taken_block_types()]
        blocks.append([*block, *([""] if taken else []), *taken])
    return blocks


def taken_sentence(key: str) -> str:
    """The document type with the key of an unused reserved block type is renamed first."""
    message = _(
        "The document type '{key}' has the key of the reserved block type '{key}'. Rename the "
        "document type before you use the block type, such as to {key}-record."
    )
    return printable(message.format(key=key))


def _relation_blocks(config: Config) -> list[list[str]]:
    """Relations, their rules as a table and sentences for each relation and the reserved
    relations that the project does not use."""
    relations = by_key(config.relations.values())
    rows = [
        [r.key, r.field, yes(r.reserved), yes(r.why), yes(r.what_if), r.meaning] for r in relations
    ]
    # why and what-if are the names of the commands, the same in each language
    header = [_("key"), _("field"), _("reserved"), "why", "what-if", _("meaning")]
    example = rules.example_relation(config, relations)
    if example is None:
        states = _(
            "A relation is a kind of relationship. A document states it with the field name: in "
            "the front matter for the whole document, or as an inline field in a block with an ID."
        )
    else:
        states = _(
            "A relation is a kind of relationship. A document states it with the field name: in "
            "the front matter for the whole document, such as {front}, or as an inline field in a "
            "block with an ID, such as {inline}."
        ).format(front=front_example(example.field), inline=inline_example(example.field))
    ends = _(
        "The source of the relationship is the document or the smallest block with an ID in which "
        "the field stands. The target is what the link points to: a document, a section or a "
        "block. For a reserved relation, understander sets the key and the meaning, the same in "
        "every project, and for some also a rule. The project chooses the field name, the colour "
        "in `visualize` and all other rules."
    )
    followed = _(
        "`why` shows what a document, section or block goes back to. For this it follows each "
        "relation of the project with yes in the column why, from the source to the target. "
        "`what-if` shows what is affected when a document, section or block changes. For this it "
        "follows each relation of the project with yes in the column what-if, from the target to "
        "the source. When `why` or `what-if` follows a relation that applies in both directions, "
        "the command follows it in both directions. Only reserved relations have yes, because "
        "understander evaluates the meaning of these alone. The meaning of a relation that is not "
        "reserved is a text for the reader. `status` evaluates {contradicts}, {solves} and "
        "{replaces} for conflicts and replaced documents, and {derives} for cycles. `about` shows "
        "the relationships of every relation."
    ).format(**{r: status.role_key(r) for r in ("contradicts", "solves", "replaces", "derives")})
    # The second paragraph also stands without relations, because the table of the unused
    # reserved relations has the same columns
    blocks = [table_block(_("Relations"), header, rows, [f"{states} {ends}", followed])]
    if relations:
        blocks.append(_rules_block(config))
    unused = sorted(config.unused_relations(), key=str.casefold)
    if unused:
        rows = [
            [
                key,
                _(RESERVED[key].meaning),
                yes(RESERVED[key].why),
                yes(RESERVED[key].what_if),
                _(LEVELS[level(key)]),
            ]
            for key in unused
        ]
        blocks.append(
            table_block(
                _("Reserved relations that the project does not use"),
                [_("key"), _("meaning"), "why", "what-if", _("level")],
                rows,
                _(
                    "To use one, add its key under relations, with field and the rules that the "
                    "project needs. The column level names what the relation may connect: "
                    "documents and parts, only parts, or only a document as target. Parts are the "
                    "sections and the blocks with an ID of a document."
                ),
            )
        )
    return blocks


def _rules_block(config: Config) -> list[str]:
    """Rules: the paragraph, then for each relation with rules its field name as heading, the
    sentence and table of allowed and its other rules as sentences, by field name."""
    names = rules.Names(config)
    terminal = stdout_is_terminal()
    lines: list[str] = []
    for r in sorted(config.relations.values(), key=lambda r: r.field.casefold()):
        if not rules.has_rules(names, r):
            continue
        lines += ["", printable(r.field) if terminal else "### " + printable(r.field)]
        if r.allowed:
            lines += ["", printable(rules.allowed_sentence(r)), "", *_pairs_table(names, r)]
        sentences = [printable(s) for s in rules.rule_sentences(names, r)]
        # In Markdown, a list keeps one rule per line
        lines += (
            ["", *(sentences if terminal else ["- " + s for s in sentences])] if sentences else []
        )
    return section(_("Rules"), lines[1:], rules.rules_paragraph())


def _pairs_table(
    names: rules.Names, relation: Relation, rows: list[tuple[rules.End, rules.End]] | None = None
) -> list[str]:
    """The table of the allowed references with the columns source and target."""
    pairs = rules.pairs(names, relation) if rows is None else rows
    cells = [[rules.cell(names, s), rules.cell(names, o)] for s, o in pairs]
    return output_table([_("source"), _("target")], [[printable(v) for v in row] for row in cells])


def _entry_pairs(
    names: rules.Names, relation: Relation, entry: Entry
) -> list[tuple[rules.End, rules.End]]:
    """The rows of a relation that explain KEY shows for a document type or block type: for a
    document type those with it or any document in source or target, for a block type those that
    name it in source or target."""
    if entry.kind == "document_type":
        return rules.type_pairs(names, relation, entry.key)
    return [(s, o) for s, o in rules.pairs(names, relation) if entry.key in (s.block, o.block)]


def _entry_relations(config: Config, entry: Entry, label: str) -> list[str]:
    """explain KEY for a document type or block type: under Relations the paragraph and each
    relation with a row for the entry or without a table, by field name."""
    names = rules.Names(config)
    shown = []
    for r in sorted(config.relations.values(), key=lambda r: r.field.casefold()):
        pairs = _entry_pairs(names, r, entry)
        if r.allowed and not pairs:
            continue
        sentences = [printable(s) for s in rules.rule_sentences(names, r)]
        table = _entry_table(_pairs_table(names, r, pairs)) if pairs else []
        field = printable(r.field)
        shown += ["", field if stdout_is_terminal() else "### " + field, *table]
        shown += _entry_sentences(sentences) if sentences or table else [_("No rules.")]
    paragraph = [
        rules.rows_paragraph(),
        _(
            "Listed here are the relations whose table has a row for {label}, and the relations "
            "without a table."
        ).format(label=label),
    ]
    if entry.kind == "block_type":
        keys = ", ".join(sorted(config.document_types, key=str.casefold))
        paragraph.append(
            _(
                "For a block of this type, the rows of the document type that it stands in also "
                "apply. `explain` shows them with the key of the document type: {keys}."
            ).format(keys=keys)
            if keys
            else _(
                "For a block of this type, the rows of the document type that it stands in also "
                "apply. `explain` shows them with the key of the document type."
            )
        )
    # Without a row and with a table at each relation, none follows, as in an empty section of the
    # overview. For a block type, none would read as no relationship at all, while the rows of its
    # document type apply.
    none = (
        _("No table has a row of its own for {label}.").format(label=label)
        if entry.kind == "block_type"
        else _("none")
    )
    return [
        *_entry_heading(_("Relations")),
        printable(" ".join(paragraph)),
        *(shown or ["", printable(none)]),
    ]


def entry_lines(config: Config, entry: Entry) -> list[str]:
    """explain KEY: the first line names key, label and kind, each further line one detail, then
    the relations of a document type or block type or the rules of a relation."""
    key = entry.key
    tail: list[str] = []
    usage: list[str] = []
    meaning = _("Meaning from understander")
    if entry.kind == "document_type":
        t = config.document_types[key]
        head = _("{key}: {label}, {kind}").format(key=key, label=t.label, kind=_("document type"))
        needed = ", ".join(f"'{field}'" for field in rules.required_fields(config, key))
        details = [
            (_("Description"), t.description),
            (_("Path"), t.path),
            # A whole line, the sentence after the colon belongs to it
            (None, _shared_line(config, key)),
            (_("Prefix"), t.prefix),
            (_("Required"), ", ".join(k for k in REQUIRED_METADATA if t.requires(k))),
            (_("Required relations"), needed),
        ]
        tail = _entry_relations(config, entry, t.label)
    elif entry.kind == "block_type" and entry.in_use:
        p = config.block_types[key]
        kind = _("reserved block type") if p.reserved else _("block type")
        head = _("{key}: {label}, {kind}").format(key=key, label=p.label, kind=kind)
        example = _("{abbreviation}, such as `^{abbreviation}-1`").format(
            abbreviation=p.abbreviation
        )
        details = [
            (meaning if p.reserved else _("Description"), p.description),
            (_("Abbreviation"), example),
        ]
        # The wording of a reserved block type stands before its relations
        tail = [
            *(_wording_lines(config, key) if p.reserved else []),
            *_entry_relations(config, entry, p.label),
        ]
    elif entry.kind == "block_type":
        reserved_block = RESERVED_BLOCK_TYPES[key]
        head = _("{key}: {label}, reserved block type, not listed in the project").format(
            key=key, label=_(reserved_block.label)
        )
        # The wording stands before the entry for block_types
        details, tail = [(meaning, _(reserved_block.meaning))], _wording_lines(config, key)
        usage = _entry_usage(
            _("To use it, add under block_types:"), f"{key}: {{ abbreviation: … }}"
        )
        if key in config.document_types:
            usage.append(taken_sentence(key))
    elif entry.in_use:
        r = config.relations[key]
        kind = _("reserved relation") if r.reserved else _("relation")
        head = _("{key}: {label}, {kind}").format(key=key, label=r.field, kind=kind)
        details = [
            (meaning if r.reserved else _("Meaning"), r.meaning),
            ("why", yes(r.why)),
            ("what-if", yes(r.what_if)),
        ]
        tail = _relation_rules(config, r)
        front, inline = _("In the front matter"), _("As an inline field")
        block = rules.to_block(r)
        # A relation between parts stands only as an inline field, with a block as target
        usage = [
            *(
                [f"{front}: {front_example(r.field, block=block)}"]
                if rules.from_front_matter(r)
                else []
            ),
            f"{inline}: {inline_example(r.field, part=block)}",
        ]
    else:
        reserved = RESERVED[key]
        head = _("{key}: reserved relation, not listed in the project").format(key=key)
        details = [
            (meaning, _(reserved.meaning)),
            ("why", yes(reserved.why)),
            ("what-if", yes(reserved.what_if)),
            (_("Level"), _(LEVELS[level(key)])),
        ]
        usage = _entry_usage(_("To use it, add under relations:"), f"{key}: {{ field: … }}")
    head, rows = (
        printable(head),
        [printable(v if n is None else f"{n}: {v}") for n, v in details if v],
    )
    usage = [printable(line) for line in usage]
    if stdout_is_terminal():
        out = [head, *rows, *tail, *usage]
    else:
        # In Markdown, the details and the examples of a relation are list items, so that they do
        # not run together into one paragraph
        listed = entry.kind == "relation" and entry.in_use
        examples = ["- " + line for line in usage] if listed else usage
        out = ["# " + head, "", *("- " + row for row in rows), "", *tail, "", *examples]
    # The empty line after a table or list and the one before the next relation are one line,
    # and the output ends without an empty line
    kept = [line for i, line in enumerate(out) if line or (i and out[i - 1])]
    while kept and not kept[-1]:
        kept.pop()
    return kept


def _shared_line(config: Config, key: str) -> str | None:
    """explain KEY of a document type whose folder other types share: the line after the path
    with these types and the sentence about type."""
    others = next(
        ([k for k in keys if k != key] for keys in config.shared_folders().values() if key in keys),
        [],
    )
    if not others:
        return None
    return _(
        "Folder shared with: {others}. A document there names its type with type: in the front "
        "matter."
    ).format(others=all_of(others))


def _wording_lines(config: Config, key: str) -> list[str]:
    """explain KEY of a reserved block type: the block Wording and block type with the rule, the
    words and the notes for all reserved block types, then the texts of this one. In a
    terminal the headings end with a colon and the items stand without list marks, the empty lines
    are the same as in a file or pipe."""
    terminal = stdout_is_terminal()
    wording = RESERVED_WORDING[key]

    def heading(title: str, level: int) -> list[str]:
        return ["", title + ":" if terminal else "#" * level + " " + title, ""]

    def items(values: Iterable[str]) -> list[str]:
        return [*(value if terminal else "- " + value for value in values), ""]

    def labels(keys: tuple[str, ...]) -> str:
        # The label from the project. A block type that the project does not list has the label
        # from understander
        return ", ".join(
            config.block_types[k].label
            if k in config.block_types
            else _(RESERVED_BLOCK_TYPES[k].label)
            for k in keys
        )

    lines = [
        *heading(_("Wording and block type"), 2),
        _(WORDING_RULE.rule),
        "",
        _(WORDING_RULE.words),
        "",
        *items(_(note) for note in WORDING_RULE.notes),
    ]
    for title, text in (
        (_("Fits"), _(wording.fits)),
        (_("Contradicts"), _(wording.contradicts)),
        (_("Wording"), _(wording.text)),
    ):
        lines += [f"{title}: {text}", ""]
    if wording.neighbors:
        neighbours = [(labels(n.block_types), _(n.text)) for n in wording.neighbors]
        lines += heading(_("Neighbours"), 3)
        lines += items(f"{names}: {text}" for names, text in neighbours)
    lines += heading(_("Examples"), 3)
    lines += items(_(example) for example in wording.examples)
    return [printable(line) for line in lines]


def _entry_usage(sentence: str, line: str) -> list[str]:
    """How to use a reserved entry that the project does not list: in a terminal the sentence and
    the indented line of YAML, in a file or pipe the line as a code block of YAML with an empty
    line before and after it, so that Markdown does not join it with the sentences around it."""
    if stdout_is_terminal():
        return [sentence, "  " + line]
    return [sentence, "", "```yaml", line, "```", ""]


def _entry_heading(title: str) -> list[str]:
    """Relations or Rules in explain KEY: a line with a colon in a terminal, a heading of the
    second level in a file or pipe, as in the overview."""
    return [title + ":"] if stdout_is_terminal() else ["## " + title, ""]


def _entry_table(table: list[str]) -> list[str]:
    """A table of explain KEY: in a file or pipe a Markdown table with an empty line before and
    after it, so that the line after it is no row of the table."""
    return table if stdout_is_terminal() else ["", *table, ""]


def _entry_sentences(sentences: list[str]) -> list[str]:
    """The sentences of a relation in explain KEY: one per line in a terminal, list items in a
    file or pipe, as under Rules in the overview. An empty line follows the list, because
    Markdown counts a line right after a list item to that item."""
    if stdout_is_terminal() or not sentences:
        return sentences
    return [*("- " + s for s in sentences), ""]


def _relation_rules(config: Config, relation: Relation) -> list[str]:
    """explain KEY for a relation: under Rules the paragraph without its last sentence, the table
    of allowed and the sentences, as in the overview."""
    names = rules.Names(config)
    sentences = [printable(s) for s in rules.rule_sentences(names, relation)]
    if not relation.allowed and not sentences:
        return [*_entry_heading(_("Rules")), _("No rules.")]
    # In Markdown, an empty line keeps the paragraph and the sentence apart
    gap = [] if stdout_is_terminal() else [""]
    table = (
        [
            *gap,
            printable(rules.allowed_sentence(relation)),
            *_entry_table(_pairs_table(names, relation)),
        ]
        if relation.allowed
        else []
    )
    return [
        *_entry_heading(_("Rules")),
        printable(rules.rows_paragraph()),
        *table,
        *gap,
        *_entry_sentences(sentences),
    ]


def registry_block(
    title: str, values: dict[str, Value] | None, *, owner: bool, paragraph: str | None = None
) -> list[str]:
    """Owners, namespaces or tags, or the line that understander does not check the values."""
    if not values:
        lines = [_("Not set, so understander does not check these values.")]
        return section(title, lines, paragraph)
    rows = [
        [v.key, v.label or "", v.description or "", *([v.owner or ""] if owner else [])]
        for v in by_key(values.values())
    ]
    header = [_("key"), _("label"), _("description"), *([_("owner")] if owner else [])]
    return table_block(title, header, rows, paragraph)
