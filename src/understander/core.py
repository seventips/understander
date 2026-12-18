"""The work of the commands that the CLI and understander-mcp share.

Reading and checking the project, explaining understander.yml, the views of about, why, what-if,
path, status and visualize, the filters of list and search, the JSON of the results, the messages
of both programs and their global options. understander.cli prints the results of the commands,
understander.tools returns them as tools of understander-mcp.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

import pyoxigraph as ox

from understander import (
    cache,
    commands,
    graph,
    reports,
    rules,
    status,
    views,
    visualize,
)
from understander.config import (
    DEFAULT_MAX_FILE_SIZE_MIB,
    RESERVED,
    RESERVED_BLOCK_TYPES,
    RESERVED_WORDING,
    WORDING_RULE,
    Config,
    ConfigError,
    Relation,
    U,
    Value,
    load,
    reserved_keys,
)
from understander.extract import Finding
from understander.i18n import N_, _, all_of, ngettext, one_of
from understander.project import CONFIG_FILE

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Iterable, Iterator

    from understander.config import Allowed, BlockType, DocumentType


EXIT_ERROR = 2


# Control characters of C0 except tab and line feed, DEL and those of C1
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


# An escape \uXXXX, another escape of a backslash and one character, or a control character
ESCAPE_RE = re.compile(r"\\u([0-9A-Fa-f]{4})|\\(.)|([\x00-\x08\x0b-\x1f\x7f-\x9f])", re.DOTALL)


# Short escapes of JSON and Turtle for control characters
SHORT_ESCAPES = {"b": 0x08, "f": 0x0C, "r": 0x0D}


class CommandError(Exception):
    """Ends a command with a message on stderr and exit code 2."""


# A word that bash, zsh, cmd.exe and PowerShell read as it stands. Each other word
# stands in quotation marks: # starts a comment in bash and is a pattern in zsh with
# extendedglob, = at the start names a program in zsh, @ at the start passes a variable in
# PowerShell and , at the start makes a list there.
PLAIN_WORD_RE = re.compile(r"[\w./:+-][\w./:@+,=-]*")


# Characters that bash, zsh or PowerShell read inside double quotation marks: a variable or a
# command with $ or `, an escape with \\ or `, history with !, and the double quotation marks that
# end the word, also the typographic ones that PowerShell accepts
DOUBLE_QUOTED_RE = re.compile('[$`\\\\!"\u201c\u201d\u201e]')
# Single quotation marks, also the typographic ones that PowerShell reads as such
SINGLE_QUOTE_RE = re.compile("['\u2018\u2019\u201a\u201b]")


def quoted(value: str) -> str:
    """The value as a word of a command line that bash, zsh and PowerShell read as it stands and
    that runs nothing when pasted. A plain word stands as it is. Any other word stands in double
    quotation marks, which cmd.exe reads too, unless a shell reads a character in them. Then it
    stands in single quotation marks, and each single quotation mark in it stands in double
    quotation marks between two parts in single quotation marks. bash and zsh join these parts to
    one word. PowerShell 5.1 passes them as separate words, so that the call ends there with an
    error about the arguments."""
    if PLAIN_WORD_RE.fullmatch(value):
        return value
    if not DOUBLE_QUOTED_RE.search(value):
        return f'"{value}"'
    return "'" + SINGLE_QUOTE_RE.sub(lambda m: f"'\"{m.group()}\"'", value) + "'"


@dataclass
class Suggestion:
    """A message whose lines each name a value in place of one argument.

    The CLI shows each value in the call of the user, the MCP server the value alone.
    """

    head: str
    # The value of the argument and the values in its place
    value: str
    values: list[str]
    tail: str = ""

    def text(self, call: Callable[[str], str] = quoted) -> str:
        lines = [self.head, *(f"  {call(value)}" for value in self.values)]
        return "\n".join([*lines, self.tail] if self.tail else lines)


class SuggestionError(CommandError):
    """A CommandError with a Suggestion as message."""

    def __init__(self, suggestion: Suggestion) -> None:
        super().__init__(suggestion.text())
        self.suggestion = suggestion


def printable(text: str) -> str:
    """Text for a text output, each control character as \\x and two hex digits."""
    return CONTROL_RE.sub(lambda m: f"\\x{ord(m.group()):02x}", text)


def escaped(text: str) -> str:
    """JSON or Turtle with each control character as \\u and four hex digits.

    json.dumps writes a control character of C0 as an escape and DEL and C1 as they are.
    pyoxigraph writes some as \\u001B and those of C1 as they are. Both write CR as \\r. In both
    formats a backslash starts an escape, so the text is read from escape to escape.
    """

    def replace(m: re.Match[str]) -> str:
        if m.group(1) is not None:
            code = int(m.group(1), 16)
            return f"\\u{code:04x}" if CONTROL_RE.fullmatch(chr(code)) else m.group()
        if m.group(2) is not None:
            short = SHORT_ESCAPES.get(m.group(2))
            return m.group() if short is None else f"\\u{short:04x}"
        return f"\\u{ord(m.group(3)):04x}"

    return ESCAPE_RE.sub(replace, text)


def config_name_message(value: str | None) -> str | None:
    """Message if --config names another file than understander.yml, otherwise None."""
    if value is None or Path(value).name == CONFIG_FILE:
        return None
    return _("--config names a file {file}, such as docs/{file}.").format(file=CONFIG_FILE)


def add_global_options(parser: argparse.ArgumentParser) -> None:
    """--version and --config of understander and understander-mcp."""
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"{parser.prog} {metadata.version('understander')}",
        help=_("print the version and exit"),
    )
    parser.add_argument(
        "--config",
        "-c",
        metavar=_("FILE"),
        help=_(
            "path to understander.yml, whose folder is the project folder (default: "
            "understander.yml in the current folder)"
        ),
    )


def split_values(values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """The values of a filter, each repetition split at its commas."""
    return tuple(v.strip() for value in values for v in value.split(",") if v.strip())


def filters_of(values: dict[str, Any]) -> reports.Filters:
    """Filters from the options of a command or the arguments of a tool."""
    return reports.Filters(
        types=split_values(values.get("type") or ()),
        namespaces=split_values(values.get("namespace") or ()),
        owners=split_values(values.get("owner") or ()),
        tags=split_values(values.get("tag") or ()),
    )


def load_config(project: Path) -> Config:
    try:
        return load(project)
    except FileNotFoundError:
        message = _(
            "{file} not found in {folder}. Run understander in the project folder. For a new "
            "project, start with `understander join`."
        ).format(file=CONFIG_FILE, folder=project)
        raise CommandError(message) from None
    except ConfigError as e:
        lines = [_("{file} is invalid:").format(file=e.file), *(f"  {m}" for m in e.messages)]
        raise CommandError("\n".join(lines)) from None


def changed_warning(changed: list[str]) -> str:
    """Warning that documents changed since the last read, with a line for each file."""
    lines = [
        _(
            "Warning: documents changed since the last `read`. This answer uses the last "
            "`read`. Run `understander read` to update it."
        ),
        *(f"  {line}" for line in changed),
    ]
    return "\n".join(lines)


@dataclass
class _Open:
    """An open list or object of json_text: its remaining entries, closing bracket and depth."""

    entries: Iterator[tuple[str | None, object]]
    closing: str
    depth: int
    first: bool = True


class TooLargeError(Exception):
    """The JSON of a result has more bytes in UTF-8 than the limit."""


def json_text(data: object, max_bytes: int | None = None) -> str:
    """JSON as json.dumps(data, ensure_ascii=False, indent=2) writes it.

    A stack takes the place of recursion, so that a deep tree of why or what-if has no limit.
    json.dumps ends with RecursionError after some hundred levels, under Python 3.11 at about 450.
    With max_bytes, TooLargeError ends the writing as soon as the text has more bytes in UTF-8.
    """
    parts: list[str] = []
    stack: list[_Open] = []
    size = 0

    def add(part: str) -> None:
        nonlocal size
        parts.append(part)
        if max_bytes is not None:
            size += len(part.encode("utf-8"))
            if size > max_bytes:
                raise TooLargeError

    def write(value: object, depth: int) -> None:
        if isinstance(value, dict) and value:
            add("{")
            stack.append(_Open(iter(value.items()), "}", depth))
        elif isinstance(value, list) and value:
            add("[")
            stack.append(_Open(((None, v) for v in value), "]", depth))
        else:
            add(json.dumps(value, ensure_ascii=False))

    write(data, 0)
    while stack:
        current = stack[-1]
        entry = next(current.entries, None)
        if entry is None:
            stack.pop()
            add("\n" + "  " * current.depth + current.closing)
            continue
        key, value = entry
        add(("" if current.first else ",") + "\n" + "  " * (current.depth + 1))
        current.first = False
        if key is not None:
            add(json.dumps(key, ensure_ascii=False) + ": ")
        write(value, current.depth + 1)
    return "".join(parts)


@dataclass(frozen=True)
class Sections:
    """Sections of explain: all without a filter, otherwise those of the filters."""

    types: bool = True
    relations: bool = True
    registry: bool = True
    syntax: bool = True
    rest: bool = True

    @classmethod
    def of(cls, *, types: bool, relations: bool, registry: bool, syntax: bool) -> Sections:
        if not (types or relations or registry or syntax):
            return cls()
        return cls(types, relations, registry, syntax, rest=False)


@dataclass(frozen=True)
class Entry:
    """An entry that explain KEY explains. kind is document_type, block_type or
    relation; in_use is False for a reserved key that understander.yml does not list."""

    kind: str
    key: str
    in_use: bool


def explained(config: Config, key: str, sections: Sections) -> list[Entry]:
    """The entries with this key: those of understander.yml, then the reserved ones it does not
    list."""
    if not sections.rest:
        raise CommandError(
            _("A key cannot be combined with --types, --relations, --registry or --syntax.")
        )
    tables: tuple[tuple[str, dict[str, Any]], ...] = (
        ("document_type", config.document_types),
        ("block_type", config.block_types),
        ("relation", config.relations),
    )
    entries = [Entry(kind, key, in_use=True) for kind, table in tables if key in table]
    if key in RESERVED_BLOCK_TYPES and key not in config.block_types:
        entries.append(Entry("block_type", key, in_use=False))
    if key in RESERVED and key not in config.relations:
        entries.append(Entry("relation", key, in_use=False))
    # The label of a document type or block type and the field name of a relation, after the
    # keys and without regard to case
    if not entries:
        entries = _by_label(config, key)
        relation = config.relation_by_field(key)
        if relation is not None:
            entries.append(Entry("relation", relation.key, in_use=True))
    if not entries:
        message = _(
            "'{key}' is no key of a document type, block type or relation in understander.yml, "
            "no label of a document type or block type, no field name of a relation and no "
            "reserved key. For a document, run `understander about ID`."
        )
        raise CommandError(message.format(key=key))
    return entries


def _by_label(config: Config, value: str) -> list[Entry]:
    """The document types and block types with this label, also the reserved block types that
    the project does not list, compared without regard to case and repeated spaces."""

    def same(label: str) -> bool:
        return " ".join(label.split()).casefold() == " ".join(value.split()).casefold()

    entries = [
        Entry("document_type", t.key, in_use=True)
        for t in config.document_types.values()
        if same(t.label)
    ]
    entries += [
        Entry("block_type", p.key, in_use=True)
        for p in config.block_types.values()
        if same(p.label)
    ]
    entries += [
        Entry("block_type", key, in_use=False)
        for key in config.unused_block_types()
        if same(_(RESERVED_BLOCK_TYPES[key].label))
    ]
    return entries


def level(key: str) -> str:
    """Level of a reserved relation: documents_and_parts, parts or target_document."""
    reserved = RESERVED[key]
    if reserved.parts:
        return "parts"
    if reserved.document_target:
        return "target_document"
    return "documents_and_parts"


# The section Syntax of explain, element and rule in the order from the file over the front matter
# to the text of a document. {mib} is the default of max_file_size_mib, {field} the
# field name of the example relation, {abbreviation} the abbreviation of the first block type,
# {target} the word for the target of a link and {key} the reserved relation that applies in both
# directions.
SYNTAX = (
    (
        N_("file"),
        N_(
            "understander reads each file with the extension `.md` in lower case in the folders of "
            "the document types and their subfolders. It skips files and folders whose name starts "
            "with `.`. A file that is not saved in UTF-8 gives `E-ENCODING`, a file over the limit "
            "from `max_file_size_mib`, by default {mib} MiB, gives `E-FILE-SIZE`. Such a file "
            "stays out of the graph."
        ),
    ),
    (
        N_("front matter"),
        N_(
            "YAML between two lines `---` at the start of the file. `id`, `type`, `title` and "
            "`owner` each have a single value. For them and for `tags`, a key without a value "
            "counts as a missing key, such as `id:` from a template. The column required of the "
            "document types names the keys that a document needs. If one is missing, this gives "
            "`E-METADATA-MISSING`, for `id` `E-ID-MISSING`. Invalid YAML gives `E-FRONT-MATTER`, "
            "such as a colon in a value without quotation marks as in `title: Password: show`, and "
            "so does a list or a mapping of keys and values as the value of `id`, `type`, `title` "
            "or `owner`. The file then stays out of the graph."
        ),
    ),
    (
        N_("`id`"),
        N_(
            "Identifier of the document. The part before the last `/` is the namespace. If the "
            "document type has a prefix, the `id` starts with the prefix and a hyphen, for an `id` "
            "with `/` the part after the last `/`, otherwise it gives `E-ID-PREFIX`. Without `id`, "
            "the identifier is the path of the file. Two files with the same identifier give "
            "`E-ID-DUPLICATE`. If the section Namespaces lists values, the namespace must be one "
            "of them, otherwise it gives `E-NAMESPACE-UNKNOWN`."
        ),
    ),
    (
        N_("`type`"),
        N_(
            "Key of a document type from the section Document types. Without `type`, the document "
            "type of the folder applies. If several document types share a folder, a document "
            "there needs `type`, otherwise it gives `E-TYPE-AMBIGUOUS`. An unknown type gives "
            "`E-TYPE-UNKNOWN`."
        ),
    ),
    (
        N_("`title`"),
        N_(
            "Title of the document. Without `title`, the `id` applies, without `id` the first "
            "heading of level 1 without a block ID, otherwise the file name without `.md`."
        ),
    ),
    (
        N_("`owner`"),
        N_(
            "Responsibility for the document. If the section Owners lists values, the value must "
            "be one of them, otherwise it gives `E-OWNER-UNKNOWN`."
        ),
    ),
    (
        N_("`tags`"),
        N_(
            "A list or a single text, a `#` at the start is dropped. A tag contains no white "
            "space, does not consist of digits only and contains, of the ASCII characters, only "
            "letters, digits, `_`, `-` and `/` for nested tags. Umlauts and other characters "
            "outside ASCII are allowed. Any other entry gives `E-TAG-FORMAT`, the same tag twice "
            "in a document gives `E-TAG-DUPLICATE`, also in other upper and lower case. If the "
            "section Tags lists values, each tag must be one of them, otherwise it gives "
            "`E-TAG-UNKNOWN`."
        ),
    ),
    (
        N_("relationship of the document"),
        N_(
            "A relationship of the whole document stands in the front matter: the field name of a "
            'relation with a link, such as `{field}: "[[{target}]]"`, or with a list in which '
            'each line reads `- "[[{target}]]"`. In the front matter a wikilink stands in '
            "quotation marks, without them it gives `E-FIELD-NO-LINK`, and so does the field name "
            "without a link. The document uses the field name from the table of relations, upper "
            "and lower case do not count. Any other key with a link gives `E-FIELD-UNKNOWN`."
        ),
    ),
    (
        N_("block"),
        N_(
            "A block is a paragraph, a list item, a table, a quote or a code fence. Each list item "
            "is a block of its own. A blank line ends a block. A list and a heading are blocks "
            "when a block ID names them. The source of a relationship is a document or a block "
            "with an ID, the target a document, a section or a block with an ID."
        ),
    ),
    (
        N_("blank lines"),
        N_(
            "A blank line stands between two blocks, and before and after a block ID on a line of "
            "its own. Then Obsidian, GitHub, VS Code and understander draw the same boundaries "
            "between blocks. A table directly below a paragraph belongs to the paragraph, and "
            "Obsidian does not show it as a table."
        ),
    ),
    (
        N_("block ID"),
        N_(
            "`^{abbreviation}-1` at the end of the last line of a paragraph, list item or quote, "
            "after a space. For a table it stands at the end of one of its rows or cells or on a "
            "line of its own directly after the table. A whole list and a code fence get their ID "
            "on a line of its own after the block, with a blank line before and after. At the end "
            "of a heading it makes the heading a block. An ID consists of the letters A to Z and a "
            "to z, digits and hyphens. An ID at the end of a line of a paragraph, list item or "
            "quote that another line of the same block follows without a blank line gives "
            "`E-BLOCK-ID-POSITION`."
        ),
    ),
    (
        N_("block type"),
        N_(
            "The block ID starts with the abbreviation of a block type from the table of block "
            "types and a hyphen, followed by at least one character. That is how understander "
            "knows the block type. Upper and lower case of the abbreviation do not count. Any "
            "other block ID gives `E-BLOCK-TYPE`, and the block has no block type. Two equal block "
            "IDs in a document give `E-FRAGMENT-DUPLICATE`, also in other upper and lower case."
        ),
    ),
    (
        N_("relationship of a block"),
        N_(
            "A relationship of a block stands as an inline field in a block with an ID: in the "
            "text in round brackets `({field}:: [[{target}]])`, with several targets in square "
            "brackets `[{field}:: [[{target} A]], [[{target} B]]]` or as a line of its own in the "
            "block `{field}:: [[{target}]]`. The source is the smallest block with an ID in which "
            "the field stands. A field name starts with a letter and contains letters, digits, "
            "spaces, hyphens and underscores. An inline field of a relation in no block with an ID "
            "gives `E-FIELD-NO-BLOCK`, an inline field of a relation without a link "
            "`E-FIELD-NO-LINK`, an unknown field name with a link `E-FIELD-UNKNOWN`."
        ),
    ),
    (
        N_("link"),
        N_(
            "understander reads wikilinks the way Obsidian does: `[[path]]` points to a document, "
            "`[[path#heading]]` to a section, `[[path#^{abbreviation}-1]]` to a block and "
            "`[[#^{abbreviation}-1]]` to a block in the same document. An alias follows after `|`, "
            "such as `[[path|text]]`, in a table cell `[[path\\|text]]`. The path is relative to "
            "the project folder, with or without `.md`, upper and lower case do not count, and a "
            "unique end of the path is enough. For a heading, punctuation such as `:` does not "
            "count either. Only a file that understander reads can be a target. A Markdown link "
            "such as `[text](path.md)` is text for understander. A link with a field name and no "
            "matching target gives `E-LINK-TARGET`."
        ),
    ),
    (
        N_("mention"),
        N_(
            "A link without a field name is a mention. Rules, `why`, `what-if` and `path` do not "
            "evaluate it, `about` lists it apart from the relationships. A mention without a "
            "matching target gives no finding."
        ),
    ),
    (
        N_("code and headings"),
        N_(
            "Between the fences of a code fence, understander reads no headings, block IDs, links "
            "and inline fields, in a code span in backticks no links and inline fields. An example "
            "in backticks thus gives no relationship. In a heading, understander reads no links "
            "and inline fields. An inline field there with the field name of a relation or with a "
            "link gives `E-FIELD-IN-HEADING`."
        ),
    ),
    (
        N_("both directions"),
        N_(
            "A relation that applies in both directions, that is `{key}` and each relation with "
            "`both_directions: true`, applies to both documents with a relationship in one of "
            "them. If it has `write_once: true`, the relationship stands in only one of the two "
            "documents, the same relationship in both gives `E-REL-TWICE`."
        ),
    ),
)


def syntax_rows(config: Config) -> list[tuple[str, str]]:
    """The rows of the section Syntax, with the field name and the abbreviation of the examples
    in explain."""
    example = rules.example_relation(config, by_key(config.relations.values()))
    block_types = by_key(config.block_types.values())
    values = {
        "field": example.field if example is not None else _("field name"),
        # Translators: abbreviation of a block type in an example of a block ID
        "abbreviation": block_types[0].abbreviation if block_types else _("abbr"),
        "target": _("target"),
        "key": next(key for key, reserved in RESERVED.items() if reserved.both_directions),
        "mib": DEFAULT_MAX_FILE_SIZE_MIB,
    }
    return [(_(element), _(rule).format(**values)) for element, rule in SYNTAX]


class _Keyed(Protocol):
    @property
    def key(self) -> str: ...


Keyed = TypeVar("Keyed", bound=_Keyed)


def by_key(entries: Iterable[Keyed]) -> list[Keyed]:
    """Entries of a table of explain by key, regardless of case."""
    return sorted(entries, key=lambda entry: entry.key.casefold())


def combinations(config: Config, entry: Entry) -> list[tuple[Relation, Allowed]]:
    """Combinations under allowed from which the rows of the table in explain KEY come: for a
    relation its own, for a document type those with it or any document under from or to, for a
    block type those that name it under from_block or to_block."""
    if entry.kind == "relation":
        relation = config.relations.get(entry.key)
        return [(relation, a) for a in relation.allowed] if relation else []
    out = []
    for r in config.relations.values():
        for a in r.allowed:
            if entry.kind == "document_type":
                named = any(not types or entry.key in types for types in (a.from_types, a.to_types))
            else:
                named = entry.key in (a.from_block, a.to_block)
            if named:
                out.append((r, a))
    return out


def without_allowed(config: Config) -> list[str]:
    """Keys of the relations without allowed, whose rows explain KEY cannot narrow."""
    return [r.key for r in config.relations.values() if not r.allowed]


def _values_json(values: dict[str, Value] | None, *, owner: bool = False) -> dict | None:
    """Section owners, namespaces or tags, None if understander.yml does not contain it."""
    if values is None:
        return None
    return {
        v.key: {"label": v.label, "description": v.description}
        | ({"owner": v.owner} if owner else {})
        for v in values.values()
    }


def explain_data(
    config: Config, team: list[commands.TeamCommand], key: str | None, sections: Sections
) -> object:
    """explain --json: the configuration, with a key a list of its entries."""
    if key is None:
        return explain_json(config, team, sections)
    return [entry_json(config, e) for e in explained(config, key, sections)]


def explain_json(
    config: Config, team: list[commands.TeamCommand], sections: Sections | None = None
) -> dict:
    """The current configuration, with the team commands.

    With filters, only the keys of the chosen sections.
    """
    data = _explain_data(config, team)
    chosen = sections or Sections()
    keys = [
        *(EXPLAIN_REST if chosen.rest else ()),
        *(
            ("document_types", "wording_rule", "block_types", "unused_reserved_block_types")
            if chosen.types
            else ()
        ),
        *(("relations", "unused_reserved_relations") if chosen.relations else ()),
        *(("owners", "namespaces", "tags") if chosen.registry else ()),
        *(("syntax",) if chosen.syntax else ()),
    ]
    return {key: value for key, value in data.items() if key in keys}


# Keys of explain --json that only the output without filters contains
EXPLAIN_REST = ("iri", "language", "max_file_size_mib", "warnings", "read_paths", "commands")


def entry_json(config: Config, entry: Entry) -> dict:
    """An entry of explain KEY --json: kind, key, in_use, the keys of the entry as in
    explain --json and the combinations that name it."""
    key = entry.key
    if entry.kind == "document_type":
        details = _document_type_json(config.document_types[key])
    elif entry.kind == "block_type":
        details = (
            _block_type_json(config.block_types[key])
            if entry.in_use
            else _unused_block_type_json(key)
        )
    else:
        details = (
            _relation_json(config.relations[key]) if entry.in_use else _unused_relation_json(key)
        )
    named = [{"relation": r.key, **_combination_json(a)} for r, a in combinations(config, entry)]
    # The text of explain KEY shows the rule for all reserved block types too
    if entry.kind == "block_type" and key in RESERVED_BLOCK_TYPES:
        details["wording_rule"] = _wording_rule_json()
    extra = {"required_by": rules.required_by(config, key)} if entry.kind == "document_type" else {}
    if entry.kind != "relation":
        extra["relations_without_allowed"] = without_allowed(config)
    return {
        "kind": entry.kind,
        "key": key,
        "in_use": entry.in_use,
        **details,
        "combinations": named,
        **extra,
    }


def _document_type_json(t: DocumentType) -> dict:
    return {
        "prefix": t.prefix,
        "label": t.label,
        "path": t.path,
        "description": t.description,
        "color": t.color,
        "id_required": t.id_required,
        "required_metadata": list(t.required_metadata),
    }


def _block_type_json(p: BlockType) -> dict:
    return {
        "abbreviation": p.abbreviation,
        "label": p.label,
        "description": p.description,
        "reserved": p.reserved,
        "wording": _wording_json(p.key) if p.reserved else None,
    }


def _unused_block_type_json(key: str) -> dict:
    reserved = RESERVED_BLOCK_TYPES[key]
    return {
        "label": _(reserved.label),
        "description": _(reserved.meaning),
        "wording": _wording_json(key),
    }


def _wording_json(key: str) -> dict:
    """The wording of a reserved block type in the language of the project."""
    wording = RESERVED_WORDING[key]
    return {
        "fits": _(wording.fits),
        "contradicts": _(wording.contradicts),
        "text": _(wording.text),
        "neighbors": [
            {"block_types": list(n.block_types), "text": _(n.text)} for n in wording.neighbors
        ],
        "examples": [_(example) for example in wording.examples],
    }


def _wording_rule_json() -> dict:
    """The rule for all reserved block types, the words and the notes."""
    return {
        "rule": _(WORDING_RULE.rule),
        "words": _(WORDING_RULE.words),
        "notes": [_(note) for note in WORDING_RULE.notes],
    }


def _combination_json(a: Allowed) -> dict:
    return {
        "from": list(a.from_types),
        "to": list(a.to_types),
        "from_block": a.from_block,
        "to_block": a.to_block,
        "max_outgoing": a.max_outgoing,
        "max_incoming": a.max_incoming,
        "required": a.required,
    }


def _relation_json(r: Relation) -> dict:
    return {
        "field": r.field,
        "meaning": r.meaning,
        "reserved": r.reserved,
        "why": r.why,
        "what_if": r.what_if,
        "level": level(r.key) if r.reserved else None,
        "color": r.color,
        "both_directions": r.both_directions,
        "write_once": r.write_once,
        "acyclic": r.acyclic,
        "max_incoming": r.max_incoming,
        "max_outgoing": r.max_outgoing,
        "allowed": [_combination_json(a) for a in r.allowed],
        "required": list(r.required),
        "incompatible": list(r.incompatible),
        "same_type": r.same_type,
    }


def _unused_relation_json(key: str) -> dict:
    reserved = RESERVED[key]
    return {
        "meaning": _(reserved.meaning),
        "why": reserved.why,
        "what_if": reserved.what_if,
        "level": level(key),
    }


def _explain_data(config: Config, team: list[commands.TeamCommand]) -> dict:
    return {
        "iri": {"base": config.base, "vocabulary": config.vocabulary},
        "language": config.language,
        "max_file_size_mib": config.max_file_size_mib,
        "warnings": list(config.warnings),
        "read_paths": config.read_paths(),
        "document_types": {t.key: _document_type_json(t) for t in config.document_types.values()},
        "wording_rule": _wording_rule_json(),
        "block_types": {p.key: _block_type_json(p) for p in config.block_types.values()},
        "unused_reserved_block_types": {
            key: _unused_block_type_json(key) for key in config.unused_block_types()
        },
        "relations": {r.key: _relation_json(r) for r in config.relations.values()},
        "unused_reserved_relations": {
            key: _unused_relation_json(key) for key in config.unused_relations()
        },
        "owners": _values_json(config.owners),
        "namespaces": _values_json(config.namespaces, owner=True),
        "tags": _values_json(config.tags),
        "commands": {
            c.name: {
                "description": c.description,
                "params": [
                    {
                        "name": p.name,
                        "kind": "text" if p.text else "document",
                        "description": p.description,
                    }
                    for p in c.params
                ],
            }
            for c in team
        },
        "syntax": [{"element": e, "rule": r} for e, r in syntax_rows(config)],
    }


def read_project(project: Path) -> graph.ReadResult:
    """Read all documents and write graph.ttl and the index."""
    config = load_config(project)
    link = cache.local_link(project)
    if link:
        message = _(
            "{folder} is a symbolic link or a junction. `understander read` writes only to "
            "folders in the project folder."
        )
        raise CommandError(message.format(folder=link))
    result = graph.build(project, config)
    try:
        cache.write(project, config, result)
    except cache.WriteError as e:
        raise CommandError(str(e)) from None
    return result


def read_json(result: graph.ReadResult) -> dict:
    """Output of read --json: the counts and the number of findings from reading."""
    return {**asdict(result.counts), "findings": len(result.findings)}


def check_findings(store: ox.Store, config: Config, index: cache.Index) -> list[Finding]:
    """Findings from reading and from the rules, sorted."""
    findings = [*index.findings, *rules.check(store, config, index.locations, index.unresolved)]
    findings.sort(key=Finding.sort_key)
    return findings


def check_json(findings: list[Finding], warnings: list[Finding]) -> list[dict]:
    """Findings and then warnings, each with its severity."""
    return [
        *(asdict(f) | {"severity": "error"} for f in findings),
        *(asdict(w) | {"severity": "warning"} for w in warnings),
    ]


def find_node(store: ox.Store, config: Config, value: str) -> str:
    """IRI of the document, section or block with the ID or the path as in a link, or
    CommandError."""
    try:
        return graph.find(store, config, value)
    except graph.UnknownNodeError as e:
        raise unknown_node_error(value, e.titled) from None
    except graph.UnknownPartError as e:
        message = _("{document} has no section and no block with the ID '{fragment}'.")
        document = graph.names(store, config).get(e.iri, e.document)
        raise CommandError(message.format(document=document, fragment=e.fragment)) from None
    except graph.UnknownBlockError as e:
        message = _("{document} has no block with the ID '{id}'.")
        document = graph.names(store, config).get(e.iri, e.document)
        raise CommandError(message.format(document=document, id=e.block)) from None
    except graph.AmbiguousNodeError as e:
        message = _("{id} matches more than one node: {nodes}.")
        raise CommandError(message.format(id=value, nodes=", ".join(e.nodes))) from None
    except graph.AmbiguousPathError as e:
        head = _("The name '{name}' matches {count} documents:")
        suggestion = Suggestion(head.format(name=value, count=len(e.paths)), value, e.paths)
        raise SuggestionError(suggestion) from None


def unknown_node_error(value: str, titled: list[str]) -> CommandError:
    """No document has the ID or the path; names a document with this title."""
    lines = [
        _("No document has the ID or the name '{name}'.").format(name=value),
        _("Name a document with its ID or with the name of its file without .md, as in a link."),
    ]
    tail = _("`understander list` shows the IDs of all documents.")
    if not titled:
        return CommandError("\n".join([*lines, tail]))
    lines.append(
        ngettext(
            "Name the document with this title like this:",
            "Name the documents with this title like this:",
            len(titled),
        )
    )
    return SuggestionError(Suggestion("\n".join(lines), value, titled, tail))


def about_view(
    store: ox.Store, config: Config, value: str, follow: views.Follow
) -> tuple[views.Model, list[views.About] | views.About]:
    """The view of about for a document or part, or with * at the end a list for each document
    whose short form starts with the text before it, sorted like the steps."""
    model = views.Model(store, config)
    if not value.endswith("*"):
        return model, views.about(model, find_node(store, config, value), follow)
    prefix = value[:-1]
    documents = [
        n for n in model.document if model.is_document(n) and model.short(n).startswith(prefix)
    ]
    documents.sort(key=model.name if follow.by_name else model.short)
    return model, [views.about(model, n, follow) for n in documents]


def about_follow(
    config: Config,
    depth: int | None,
    relations: list[str] | None,
    tags: list[str] | None,
    *,
    text: bool = False,
) -> views.Follow:
    """Options of about; ends for an unknown relation."""
    keys = relation_keys(config, relations)
    return views.Follow(
        views.ABOUT_DEPTH if depth is None else depth,
        frozenset(keys) or None,
        frozenset(split_values(tags or ())),
        by_name=text,
    )


def documents_view(
    store: ox.Store, config: Config, filters: reports.Filters, model: views.Model | None = None
) -> reports.Selection:
    """Model and the documents that the filters choose."""
    model = model or views.Model(store, config)
    try:
        return reports.Selection(model, reports.selected(model, filters))
    except reports.UnknownTypeError as e:
        raise CommandError(unknown_type_message(config, e.key)) from None


def unknown_type_message(config: Config, key: str) -> str:
    message = _("The type '{type}' is not a document type in {file}.")
    return message.format(type=key, file=config.ontology_source)


def check_term(term: str) -> None:
    """Raise CommandError if the word to find is empty, also without the * at its end."""
    if not term.strip().removesuffix("*").strip():
        raise CommandError(_("The word to find is empty."))


def search_hits(
    project: Path, index: cache.Index, model: views.Model, term: str, filters: reports.Filters
) -> list[reports.Hit]:
    """Documents with the term, with the lines that the index preselects."""
    try:
        lines = cache.search_lines(project, index, term)
        return reports.search(model, term, filters, lines)
    except cache.StaleError as e:
        raise CommandError(str(e)) from None
    except reports.UnknownTypeError as e:
        raise CommandError(unknown_type_message(model.config, e.key)) from None


def status_view(
    store: ox.Store,
    config: Config,
    show: list[str] | tuple[str, ...],
    tags: list[str] | tuple[str, ...],
) -> tuple[views.Model, status.Status, list[str]]:
    """The evaluation of status and the topics to show; ends for an unknown topic."""
    try:
        topics = status.topics_of(split_values(show))
    except status.UnknownTopicError as e:
        message = _("'{topic}' is no topic of `status`. The topics are: {topics}.")
        raise CommandError(message.format(topic=e.topic, topics=", ".join(status.TOPICS))) from e
    model = views.Model(store, config)
    return model, status.status(model, split_values(tags)), topics


def unknown_relation_message(config: Config, key: str) -> str:
    message = _(
        "'{value}' is neither the key nor the field name of a relation in {file}. The "
        "relations: `understander explain --relations`"
    )
    return message.format(value=key, file=config.ontology_source)


def relation_keys(config: Config, values: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """The key of each relation that a value of --relation names with its key or field name;
    the key first. Ends for a value that names no relation."""
    keys = []
    for value in split_values(values or ()):
        relation = config.relations.get(value) or config.relation_by_field(value)
        if relation is None:
            raise CommandError(unknown_relation_message(config, value))
        keys.append(relation.key)
    return tuple(keys)


def tree_view(
    store: ox.Store,
    config: Config,
    value: str,
    follow: views.Follow,
    *,
    to_source: bool,
) -> tuple[views.Model, views.Tree, str | None]:
    """The tree of why, or of what-if with to_source, for the ID or path of a document or part,
    with the trees of the parts of a document, and a note.

    If the document of the node has none of the tags of the options, the tree has no steps, and
    the note says so.
    """
    node = find_node(store, config, value)
    model = views.Model(store, config)
    if not model.has_tag(node, follow.tags):
        tree = views.Tree(node, [], to_source=to_source)
        return model, tree, untagged_note(model, node, follow)
    build = views.what_if if to_source else views.why
    return model, build(model, node, follow), None


# The sentence of what-if on the levels of its trees
AFFECTED_LEVELS = N_(
    "From the second level on, an entry is affected if the entry above it changes."
)


# The sentence of why and what-if without a step, by the kind of the argument
WHY_NOTHING = {
    "document": N_("The document refers to nothing with {fields}."),
    "section": N_("The section refers to nothing with {fields}."),
    "block": N_("The block refers to nothing with {fields}."),
}


WHAT_IF_NOTHING = {
    "document": N_("Nothing refers to the document with {fields}."),
    "section": N_("Nothing refers to the section with {fields}."),
    "block": N_("Nothing refers to the block with {fields}."),
}


def no_step_sentence(model: views.Model, tree: views.Tree) -> str:
    """The sentence of why and what-if without a step: the field names of the relations that the
    command follows in the project, or the keys if the project has none of them."""
    followed = model.followed(to_source=tree.to_source)
    if not followed:
        if tree.to_source:
            message = _(
                "understander.yml has none of the relations that `what-if` follows: {relations}."
            )
        else:
            message = _(
                "understander.yml has none of the relations that `why` follows: {relations}."
            )
        return message.format(relations=all_of(reserved_keys(to_source=tree.to_source)))
    node = tree.root
    kind = (
        "document" if model.is_document(node) else "section" if node in model.sections else "block"
    )
    sentences = WHAT_IF_NOTHING if tree.to_source else WHY_NOTHING
    return _(sentences[kind]).format(fields=one_of([f"'{r.field}'" for r in followed]))


def untagged_note(model: views.Model, node: str, follow: views.Follow) -> str:
    tags = sorted(follow.tags)
    message = ngettext(
        "{document} does not have the tag {tags}.",
        "{document} has none of the tags {tags}.",
        len(tags),
    )
    return message.format(document=model.name(model.document_of(node)), tags=", ".join(tags))


def follow_of(
    *, depth: int | None, tags: list[str] | tuple[str, ...], text: bool = False
) -> views.Follow:
    """Options of why and what-if.

    Without depth the tree shows TREE_DEPTH steps. The default is set here and not in
    argparse, so that visualize sees whether --depth was given.
    """
    steps = views.TREE_DEPTH if depth is None else depth
    return views.Follow(steps, None, frozenset(split_values(tags)), by_name=text)


def path_view(
    store: ox.Store,
    config: Config,
    ends: tuple[str, str],
    *,
    depth: int,
    tags: list[str] | tuple[str, ...],
) -> tuple[views.Model, list[views.Path], bool, PathHint | None]:
    """The paths between two nodes, whether there are more than views.MAX_PATHS, and without a
    path between two different nodes the hint on about."""
    first, last = (find_node(store, config, value) for value in ends)
    model = views.Model(store, config)
    wanted = frozenset(split_values(tags))
    found, more = views.paths(model, first, last, depth, wanted)
    hint = None if found or first == last else path_hint(model, (first, last), depth, wanted)
    return model, found, more, hint


@dataclass(frozen=True)
class PathHint:
    """The call of about that shows the other end: its argument start and depth, and the node
    reached that the first line to the other end leads to; None without such a line."""

    start: str
    reached: str | None = None
    depth: int = 1


def path_hint(
    model: views.Model, ends: tuple[str, str], depth: int, tags: frozenset[str]
) -> PathHint:
    """The smallest depth up to depth at which the trees of about of the first end have a line
    to the other end, at a document also to one of its parts; without one the same from the
    other end.

    The search ends early once no tree is cut off, because about then has the same output at
    each greater depth.
    """
    for start, end in (ends, ends[::-1]):
        targets = model.with_parts(end)
        for n in range(1, depth + 1):
            follow = views.Follow(n, None, tags, by_name=True)
            view = views.about(model, start, follow, cut_notes=True)
            reached, cut = views.first_reached(view, targets)
            if reached is not None:
                return PathHint(start, reached, n)
            if not cut:
                break
    return PathHint(ends[0])


def too_many_paths_message() -> str:
    message = _(
        "There are more than {n} paths, `path` shows the first {n}. --depth and --tag narrow "
        "the search."
    )
    return message.format(n=views.MAX_PATHS)


# Space and comment lines before the first word of a query. The match never fails, because the
# word may be empty, so the regular expression does not backtrack.
FIRST_WORD_RE = re.compile(r"(?:\s|#[^\n\r]*)*(\w*)")


# The words that an update in SPARQL starts with. ask ends for an update before the parser.
UPDATE_STARTS = frozenset(
    {"INSERT", "DELETE", "LOAD", "CLEAR", "CREATE", "DROP", "COPY", "MOVE", "ADD", "WITH"}
)


# The words that a query or an update in SPARQL starts with
SPARQL_STARTS = (
    frozenset({"SELECT", "ASK", "CONSTRUCT", "DESCRIBE", "PREFIX", "BASE"}) | UPDATE_STARTS
)


def check_sparql(text: str) -> None:
    """Ends before the parser for a text of only blank space and comments, for an update and for
    a text that starts with something other than a word of SPARQL, such as a sentence in words."""
    match = FIRST_WORD_RE.match(text)
    end, word = (match.end(), match.group(1).upper()) if match else (0, "")
    if not word and end == len(text):
        raise CommandError(_("The query is empty."))
    if word in UPDATE_STARTS:
        message = _(
            "`understander ask` runs SELECT, ASK, CONSTRUCT and DESCRIBE queries. "
            "Updates such as INSERT and DELETE are not allowed."
        )
        raise CommandError(message)
    if word not in SPARQL_STARTS:
        raise CommandError(not_sparql_message())


def not_sparql_message() -> str:
    """Message for ask with a text that is no query in SPARQL, with the commands that answer
    questions in words."""
    kind, word, node = _("TYPE"), _("WORD"), _("ID")
    rows = [
        (f"understander list --type {kind}", _("the documents of a document type")),
        (f"understander search {word}", _("the documents with a word")),
        (f"understander about {node}", _("a document and its relationships")),
        (f"understander why {node}", _("what a document goes back to")),
        (f"understander what-if {node}", _("what a change to a document affects")),
    ]
    width = max(len(call) for call, _text in rows) + 6
    lines = [
        _(
            "`understander ask` answers queries in SPARQL. They start with SELECT, ASK, "
            "CONSTRUCT, DESCRIBE or PREFIX."
        ),
        _("These commands answer questions in words:"),
        *(f"  {call.ljust(width)}{text}" for call, text in rows),
    ]
    return "\n".join(lines)


# The position at the start of a message of the SPARQL parser. pyoxigraph leaves lineno and
# offset of the SyntaxError empty.
ERROR_AT_RE = re.compile(r"error at (\d+):(\d+)")


def ask_syntax_message(error: SyntaxError | str, *, verbose: bool) -> str:
    """Message for a query of ask that is no valid query: the position of the error and, with
    verbose, the message of the parser in a line of its own."""
    position = ERROR_AT_RE.match(str(error))
    if position is None:
        first = _("The query contains an error.")
    else:
        message = _("The query contains an error at or before line {line}, column {column}.")
        first = message.format(line=position[1], column=position[2])
    if verbose:
        return first + "\n" + parser_message(error)
    return first + " " + _("With --verbose, `ask` shows the message of the SPARQL parser.")


def parser_message(error: SyntaxError | str) -> str:
    """Line with the message of the SPARQL parser, in English in both languages."""
    return _("Message of the SPARQL parser: {error}").format(error=error)


@dataclass(frozen=True)
class View:
    """The view of visualize: at most one of id, why and what_if, the filters without them, and
    the options of the trees."""

    id: str | None = None
    why: str | None = None
    what_if: str | None = None
    namespaces: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    with_bindings: bool = False
    depth: int | None = None
    relations: tuple[str, ...] = ()


def make_picture(
    store: ox.Store,
    config: Config,
    model: views.Model,
    details: visualize.Details,
    view: View,
) -> tuple[visualize.Picture, str | None]:
    """The picture of the view of visualize and the note on a node without the tags."""
    if view.with_bindings and view.what_if is None:
        raise CommandError(_("--with-bindings applies only to --what-if."))
    if view.depth is not None and view.id is None and view.why is None and view.what_if is None:
        raise CommandError(_("--depth applies only to the views with ID, --why and --what-if."))
    if view.relations and view.id is None:
        raise CommandError(_("--relation applies only to the view with ID."))
    value = next((v for v in (view.id, view.why, view.what_if) if v is not None), None)
    if value is None:
        for key in view.types:
            if key not in config.document_types:
                raise CommandError(unknown_type_message(config, key))
        picture = visualize.picture_all(
            model, details, namespaces=view.namespaces, types=view.types, tags=view.tags
        )
        return picture, None
    if view.namespaces or view.types:
        raise CommandError(_("--namespace and --type apply only to the view without ID."))
    if view.id is not None:
        follow = about_follow(config, view.depth, list(view.relations), list(view.tags))
        return _picture_about(store, config, model, view.id, follow), None
    follow = follow_of(depth=view.depth, tags=view.tags)
    to_source = view.why is None
    model, tree, note = tree_view(store, config, value, follow, to_source=to_source)
    if view.with_bindings:
        return visualize.picture_with_bindings(model, tree, follow), note
    return visualize.picture_tree(model, tree), note


def _picture_about(
    store: ox.Store, config: Config, model: views.Model, value: str, follow: views.Follow
) -> visualize.Picture:
    """The two trees of a document like about."""
    node = find_node(store, config, value)
    if not model.is_document(node):
        message = _(
            "{id} is a part of {document}. `understander visualize ID` shows a whole document, "
            "--why and --what-if also a part."
        )
        raise CommandError(message.format(id=value, document=model.name(model.document_of(node))))
    return visualize.picture_about(model, views.about(model, node, follow))


def team_syntax_message(command: commands.TeamCommand, error: SyntaxError | str) -> str:
    """Message for a team command whose query is no valid query: the file, the position of the
    error in the file and always the message of the parser."""
    position = ERROR_AT_RE.match(str(error))
    if position is None:
        first = _("The query in {file} contains an error.").format(file=command.file)
    else:
        message = _(
            "The query in {file} contains an error at or before line {line}, column {column}."
        )
        first = message.format(file=command.file, line=position[1], column=position[2])
    return first + "\n" + parser_message(error)


def substitution_message(command: commands.TeamCommand, error: RuntimeError | str) -> str:
    """Message for arguments that pyoxigraph cannot set in the query."""
    message = _(
        "understander cannot set the arguments in the query of {file}: {error}. In a SELECT "
        "query the variable of each parameter stands in the SELECT line, in ASK and "
        "CONSTRUCT the WHERE clause binds it, in DESCRIBE it follows DESCRIBE."
    )
    return message.format(file=command.file, error=error)


def team_argument(
    store: ox.Store, config: Config, param: commands.Param, value: str
) -> ox.NamedNode | ox.Literal:
    """Value of a parameter: a text as literal, otherwise the IRI of the document."""
    if param.text:
        return ox.Literal(value)
    node = ox.NamedNode(find_node(store, config, value))
    # find returns a subject of u:document, so the quad exists
    document = next(store.quads_for_pattern(node, ox.NamedNode(U + "document"), None)).object
    if isinstance(document, ox.NamedNode) and document != node:
        message = _("{id} is a part of {document}. `{name}` takes the ID of a document.")
        short = graph.short(document, config)
        raise CommandError(message.format(id=value, document=short, name=param.name))
    return node


def service_message(command: str) -> str:
    message = _(
        "`understander {command}` blocks SERVICE to keep queries local. If a prefix contains "
        "SERVICE, rename the prefix and its uses."
    )
    return message.format(command=command)


def timeout_message(seconds: int) -> str:
    message = ngettext(
        "The query did not finish within {n} second. Simplify it or set another limit "
        "with --timeout.",
        "The query did not finish within {n} seconds. Simplify it or set another limit "
        "with --timeout.",
        seconds,
    )
    return message.format(n=seconds)


def too_many_message(error: graph.TooManyError, limit: int, command: str) -> str:
    """Message for a result over the limit of --max-rows."""
    if error.triples:
        message = ngettext(
            "The result has more than {n} triple. `understander {command}` prints no result. Add "
            "LIMIT to the query or set another limit with --max-rows.",
            "The result has more than {n} triples. `understander {command}` prints no result. Add "
            "LIMIT to the query or set another limit with --max-rows.",
            limit,
        )
    else:
        message = ngettext(
            "The result has more than {n} row. `understander {command}` prints no result. Add "
            "LIMIT to the query or set another limit with --max-rows.",
            "The result has more than {n} rows. `understander {command}` prints no result. Add "
            "LIMIT to the query or set another limit with --max-rows.",
            limit,
        )
    return message.format(n=limit, command=command)


def result_as_json(
    config: Config, result: ox.QueryBoolean | graph.Solutions | list[ox.Triple]
) -> str:
    """Text of a query result as ask --json prints it, Turtle for triples."""
    if isinstance(result, list):
        turtle = ox.serialize(result, format=ox.RdfFormat.TURTLE, prefixes=graph.prefixes(config))
        return escaped((turtle or b"").decode("utf-8"))
    data = (
        graph.results_json(result)
        if isinstance(result, graph.Solutions)
        else result.serialize(format=ox.QueryResultsFormat.JSON)
    )
    return escaped(json_text(json.loads(data or b"{}"))) + "\n"
