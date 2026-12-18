"""Read Markdown documents: front matter, headings, blocks with IDs, inline fields and links.

The result contains no triples; graph.py builds them.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import string
import unicodedata
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import yaml

from understander.config import (
    METADATA_KEYS,
    REQUIRED_METADATA,
    BlockType,
    Config,
    Relation,
    folder_name,
)
from understander.i18n import _, one_of
from understander.project import entry_is_link, inside_project, is_link

if TYPE_CHECKING:
    from collections.abc import Iterator

MIB = 1024 * 1024
# Bytes per read for the checksum of the part of a file beyond the limit
CHUNK = MIB
FRONT_MATTER_RE = re.compile(r"\A---\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
# A fence line: three or more backticks or tildes, then the info string
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
# Group 2 keeps trailing whitespace; heading_text strips it without backtracking in the regex
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
# Block ID at the end of a line, after a space or as the whole line
BLOCK_ID_RE = re.compile(r"(?:^|\s)\^([A-Za-z0-9-]+)\s*$")
# A block ID in a table row, at the end of the row or of a cell before the next |
TABLE_ID_RE = re.compile(r"(?:^|\s)\^([A-Za-z0-9-]+)\s*(?=\||$)")
STANDALONE_ID_RE = re.compile(r"^\^([A-Za-z0-9-]+)\s*$")
CHECKBOX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[.\]\s+)?")
CODE_SPAN_RE = re.compile(r"`[^`]*`")
LINK_RE = re.compile(r"\[\[([^\[\]]*?)\]\]")
# Characters that Obsidian replaces by a space when it compares the target of a link with a
# heading, and whitespace as \s in JavaScript, which it collapses to one space
HEADING_PUNCTUATION_RE = re.compile(r'[!"#$%&()*+,.:;<=>?@^`{|}~/\[\]\\\n\r]')
JS_WHITESPACE_RE = re.compile(
    r"[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+"
)
# Possessive quantifiers (*+) do not give characters back, so no two quantifiers compete for the
# same whitespace. Field names and values keep surrounding whitespace; the code strips it.
FIELD = r"[^\W\d_][\w -]*+"
# Inline field in brackets: (field:: [[target]]) or [field:: [[target]], [[target]]]
WRAPPED_RE = re.compile(r"[\[(]\s*(" + FIELD + r")\s*::((?:\[\[[^\[\]]*\]\]|[^\[\]()])*+)[\])]")
# Inline field as a line of its own, also as a list item: field:: [[target]]
LINE_FIELD_RE = re.compile(
    r"^\s*(?:(?:[-*+]|\d+[.)])\s+(?:\[.\]\s+)?)?(" + FIELD + r")\s*::(?!:)\s*(.*)$"
)

# Characters RFC 3987 allows in the path and fragment of an IRI: iunreserved, sub-delims, ":@/?"
IRI_SAFE = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~!$&'()*+,;=:@/?"
)
# ucschar from RFC 3987: non-ASCII characters an IRI may contain without encoding
UCSCHAR = (
    (0xA0, 0xD7FF),
    (0xF900, 0xFDCF),
    (0xFDF0, 0xFFEF),
    *((plane << 16, (plane << 16) + 0xFFFD) for plane in range(1, 14)),
    (0xE1000, 0xEFFFD),
)


def iri_escape(text: str) -> str:
    """Percent-encode the characters an IRI cannot contain, such as space, backtick or #."""

    def keep(c: str) -> bool:
        return c in IRI_SAFE or any(a <= ord(c) <= b for a, b in UCSCHAR)

    return "".join(c if keep(c) else "".join(f"%{b:02X}" for b in c.encode("utf-8")) for c in text)


def heading_fragment(heading: str) -> str:
    """Fragment of a heading: lowercase, whitespace replaced by hyphens, encoded."""
    return iri_escape("-".join(heading.lower().split()))


def heading_key(text: str) -> str:
    """Comparison form of a heading and of the target of a link to it, as in Obsidian."""
    spaced = JS_WHITESPACE_RE.sub(" ", HEADING_PUNCTUATION_RE.sub(" ", text))
    return spaced.strip(" ").lower()


@dataclass(frozen=True)
class Finding:
    code: str
    file: str
    line: int
    message: str

    def sort_key(self) -> tuple[str, int, str]:
        return (self.file, self.line, self.code)


@dataclass(frozen=True)
class Link:
    raw: str
    path: str
    anchor: str | None


@dataclass(frozen=True)
class Marker:
    """A link in a document: a relationship if it has a relation, otherwise a mention."""

    file: str
    line: int
    source: str
    relation: Relation | None
    link: Link


@dataclass(frozen=True)
class Section:
    iri: str
    heading: str
    line: int


@dataclass(frozen=True)
class Block:
    iri: str
    line: int
    text: str
    block_type: BlockType | None
    section: str | None


@dataclass(frozen=True)
class Heading:
    """A heading as a target of links: level, comparison form, line and its section, None if the
    heading forms no section."""

    level: int
    key: str
    line: int
    section: str | None


@dataclass
class Document:
    file: str
    iri: str
    type: str
    title: str
    tags: list[str] = field(default_factory=list)
    owner: str | None = None
    sections: list[Section] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    # Lookup for links: the headings in their order, lowercase block IDs
    headings: list[Heading] = field(default_factory=list)
    block_ids: set[str] = field(default_factory=set)
    # The lowercase ID after the front matter, a link to it finds the document
    front_matter_id: str | None = None


@dataclass(frozen=True)
class FileState:
    """A Markdown file as read uses it for the index.

    Size and modification time come from the opened file before its content is read. If the
    file changes while it is read, it then has a later modification time.
    """

    path: str
    size: int
    mtime_ns: int
    sha256: str


# Number and text of a line after the front matter
Line = tuple[int, str]


@dataclass
class Extraction:
    documents: list[Document]
    findings: list[Finding]
    # Each Markdown file under the read paths, also one that gives no document
    files: list[FileState] = field(default_factory=list)
    # The lines after the front matter of each document, by its file
    lines: dict[str, list[Line]] = field(default_factory=dict)


def markdown_files(project: Path, config: Config) -> list[tuple[str, Path]]:
    """Markdown files under the read paths with their path relative to the project.

    A file or folder below a read path whose name starts with a dot is skipped, such as .trash/
    of Obsidian or .git/. The read path itself may start with a dot.

    A read path that is a symbolic link or a junction is read if its target lies in the project
    folder. Below a read path, a folder that is a link or a junction is not entered. A file is
    read only if its resolved path lies in the project folder, so a link to a file in the project
    is read and a link to a file outside is not.

    Only the lowercase extension .md counts, so that macOS and Windows read the same files.
    The relative path is in NFC, the file is read with the name from the file system.
    Two names that differ only in the form of a character give the same path, so
    the list keeps both. It is sorted as text, which gives the same order on every system.
    """
    found: dict[Path, str] = {}
    for folder in config.read_paths():
        start = project / folder
        # The walk below enters no folder that is a link. So the resolved path of a file that is
        # no link lies in the project if the resolved read path does, and only a file that is a
        # link needs a check of its own.
        start_inside = inside_project(project, start)
        if is_link(start) and not start_inside:
            continue
        for path, link in _markdown_entries(start):
            if inside_project(project, path) if link else start_inside:
                rel = path.relative_to(project).as_posix()
                found[path] = unicodedata.normalize("NFC", rel)
    return sorted((rel, path) for path, rel in found.items())


def _markdown_entries(start: Path) -> Iterator[tuple[Path, bool]]:
    """Files with the extension .md below start, each with whether it is a link.

    os.scandir gives the kind of each entry from the listing of the folder, so a file or folder that
    is no link needs no system call of its own. A name with a dot at the start is not read, with
    everything in it, which also keeps .git/ from being searched. A folder that is a link
    or a junction is not entered. A folder that cannot be listed is skipped.
    """
    folders = [start]
    while folders:
        try:
            with os.scandir(folders.pop()) as listing:
                entries = list(listing)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            link = entry_is_link(entry)
            if not link and entry.is_dir(follow_symlinks=False):
                folders.append(Path(entry.path))
            elif entry.name.endswith(".md") and (
                # A link is followed. Path.is_file is False for a loop of links or a missing
                # target, where DirEntry.is_file raises.
                Path(entry.path).is_file() if link else entry.is_file(follow_symlinks=False)
            ):
                yield Path(entry.path), link


class FileTooLargeError(Exception):
    def __init__(self, size: int) -> None:
        super().__init__(size)
        self.size = size


def read_file(rel: str, path: Path, limit: int) -> tuple[bytes, FileState]:
    """The bytes of a Markdown file up to one byte over limit, and its state for the index.

    limit is the most bytes, 0 for no limit. One byte over the limit shows that the
    file is too large. The checksum covers the whole file; the bytes beyond the limit are read
    in parts and not kept, so a file of some GB does not end up in memory.
    """
    digest = hashlib.sha256()
    with path.open("rb") as file:
        status = os.fstat(file.fileno())
        raw = file.read(limit + 1 if limit else -1)
        digest.update(raw)
        for chunk in iter(partial(file.read, CHUNK), b""):
            digest.update(chunk)
    return raw, FileState(rel, status.st_size, status.st_mtime_ns, digest.hexdigest())


def file_text(raw: bytes, size: int, limit: int) -> str:
    """Content of a Markdown file in NFC with \\n as line break, from the bytes of read_file.

    size is the size of the file. Raises FileTooLargeError and UnicodeDecodeError for a file
    that is not saved as UTF-8.
    """
    if limit and len(raw) > limit:
        raise FileTooLargeError(max(size, len(raw)))
    # utf-8-sig removes a byte order mark at the start. Text is processed in NFC.
    return unicodedata.normalize("NFC", raw.decode("utf-8-sig").replace("\r\n", "\n"))


def body_start(match: re.Match[str] | None) -> int:
    """Index of the first line after the front matter that FRONT_MATTER_RE found."""
    if match is None:
        return 0
    block = match.group(0)
    return block.count("\n") + (0 if block.endswith("\n") else 1)


def extract(project: Path, config: Config) -> Extraction:
    """Read all Markdown files under the read paths of the configuration."""
    reader = _Reader(config)
    documents = []
    for rel, path in markdown_files(project, config):
        document = reader.read(rel, path)
        if document is not None:
            documents.append(document)
    return Extraction(documents, reader.findings, reader.files, reader.lines)


def parse_link(raw: str) -> Link:
    target = raw.split("|", 1)[0].strip()
    path, _hash, anchor = target.partition("#")
    return Link(raw=raw, path=path.strip(), anchor=anchor.strip() or None)


def key_line(lines: list[str], key: str) -> int:
    """Line of a key in the lines of the front matter, 1 if no line starts with it."""
    key_re = re.compile(re.escape(key) + r"\s*:")
    return next((i + 1 for i, line in enumerate(lines) if key_re.match(line)), 1)


def unquoted_link(value: object) -> str | None:
    """The target of a wikilink without quotation marks: YAML reads [[target]] as a list that
    holds exactly one list with exactly one value, a text, a date or a number."""
    if not (isinstance(value, list) and len(value) == 1):
        return None
    inner = value[0]
    if not (isinstance(inner, list) and len(inner) == 1):
        return None
    target = inner[0]
    if isinstance(target, bool) or not isinstance(target, (str, int, float, dt.date)):
        return None
    return str(target)


def metadata(front_matter: dict[str, Any], key: str) -> object:
    """Value of a metadata key. An empty value counts as a missing key."""
    value = front_matter.get(key)
    if isinstance(value, str) and not value.strip():
        return None
    return value


# Metadata that understander reads as text
TEXT_METADATA = ("id", "type", "title", "owner")


def form(value: object) -> str | None:
    """Form of a value from YAML that holds other values: mapping or list. None for a single value.

    Such a value is never turned into text: str() writes out each alias in it again, so a few
    hundred bytes of YAML can give gigabytes of text. !!pairs and !!omap give a list of tuples,
    !!set gives a set.
    """
    if isinstance(value, dict):
        return "mapping"
    if isinstance(value, list | tuple | set | frozenset):
        return "list"
    return None


def tag_entries(front_matter: dict[str, Any]) -> list[object]:
    """Entries under tags: the list, or the single value. An empty value is no entry."""
    value = metadata(front_matter, "tags")
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


# Of the ASCII characters, a tag contains only letters, digits, _, - and /
TAG_ASCII = frozenset(string.ascii_letters + string.digits + "_-/")
DIGITS_RE = re.compile(r"[0-9]+")


def tag_problem(entry: object) -> str | None:
    """Why an entry under tags is no tag by the rules of Obsidian, None for a valid tag.

    Rules: https://obsidian.md/help/tags. A leading # is no part of the tag.
    """
    if entry is None:
        return _("An entry under tags has no value.")
    # The message names only the form of a list or mapping, its text can be very long
    if form(entry) == "list":
        return _("An entry under tags is a list.")
    if form(entry) == "mapping":
        return _("An entry under tags is a mapping of keys to values.")
    if not isinstance(entry, str):
        return _("The entry {value} under tags is not a text.").format(value=entry)
    tag = entry.removeprefix("#")
    other = next((c for c in tag if c.isascii() and c not in TAG_ASCII and not c.isspace()), None)
    # The first rule that the tag breaks gives the message
    problems = (
        (not tag, _("An entry under tags is empty.")),
        (any(c.isspace() for c in tag), _("The tag '{tag}' contains whitespace.")),
        (
            DIGITS_RE.fullmatch(tag) is not None,
            _("The tag '{tag}' consists only of digits. A tag needs at least one other character."),
        ),
        (
            other is not None,
            _(
                "The tag '{tag}' contains '{character}'. Of the ASCII characters, a tag contains "
                "only letters, digits, _, - and /."
            ),
        ),
    )
    message = next((m for broken, m in problems if broken), None)
    return None if message is None else message.format(tag=tag, character=other)


def fence(line: str, open_fence: str | None) -> str | None:
    """The code fence that is open after the line, None outside a fence.

    A fence opens with a line of ``` or ~~~. After backticks the rest of the line contains no
    backtick, so ```make``` starts a paragraph with a code span. A fence closes with a line of
    the same character, at least as long and without info string. A line of the other character
    inside the fence is content. The rules follow CommonMark 0.31.2, section 4.5.
    """
    match = FENCE_RE.match(line)
    if match is None:
        return open_fence
    marker, info = match.groups()
    if open_fence is None:
        return None if marker[0] == "`" and "`" in info else marker
    closes = marker[0] == open_fence[0] and len(marker) >= len(open_fence) and not info.strip()
    return None if closes else open_fence


def first_h1(body: list[str]) -> str | None:
    """Text of the first level 1 heading outside code fences, without a block ID at its end."""
    open_fence = None
    for line in body:
        before, open_fence = open_fence, fence(line, open_fence)
        heading = None if before or open_fence else HEADING_RE.match(line)
        if heading and len(heading.group(1)) == 1:
            return BLOCK_ID_RE.sub("", heading_text(heading)).rstrip()
    return None


def heading_text(match: re.Match[str]) -> str:
    """Text of a heading matched by HEADING_RE, without trailing whitespace."""
    return match.group(2).rstrip()


@dataclass
class _Heading:
    line: int
    text: str
    level: int
    id: str | None = None
    id_line: int = 0
    # Each ID that names the heading with its line, in order; it carries the last
    ids: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class _RawBlock:
    """A paragraph, list item, table, quote or code fence, or a list of list items.

    The kind is para, item, table, quote, code or list.
    """

    kind: str
    lines: list[tuple[int, str]]
    id: str | None = None
    id_line: int = 0
    # The list items of a list
    items: list[_RawBlock] = field(default_factory=list)
    # Each ID that names the block with its line, in order; it carries the last
    ids: list[tuple[int, str]] = field(default_factory=list)
    # A table: whether its header starts with |
    leading: bool = False


# Result of adding a block whose ID an earlier part of the document already has
IGNORED = ""

# Kinds of lines that start a new block right after a paragraph, list item or quote. A heading
# and a code fence always start a new block, a table continues only with table rows.
STARTS_NEW = {"para": {"item", "quote"}, "item": {"item"}, "quote": {"item"}}

# The characters of the delimiter row of a table
DELIMITER = frozenset("|-: ")


def line_kind(line: str) -> str:
    """Kind of the block a line starts outside a code fence: item, quote or para. A table starts
    with a header and a delimiter row, see table_start."""
    if LIST_ITEM_RE.match(line):
        return "item"
    return "quote" if line.lstrip().startswith(">") else "para"


def table_row(line: str, *, leading: bool) -> bool:
    """The line is a row of a table whose header starts with | or not, as in Obsidian.

    With | at the start of the header, each row starts with | and contains another one. Without
    it, no row starts with |, and each contains one. Leading whitespace counts as a character
    before the |. Every | counts, also \\| and one in a code span.
    """
    if leading:
        return line.startswith("|") and "|" in line[1:]
    return not line.startswith("|") and "|" in line


def table_start(line: str, following: str) -> bool:
    """The line is the header of a table and the following line its delimiter row: only |, -, :
    and spaces, with at least one - or :. The number of cells may differ."""
    leading = line.startswith("|")
    return (
        table_row(line, leading=leading)
        and table_row(following, leading=leading)
        and set(following) <= DELIMITER
        and not set(following).isdisjoint("-:")
    )


def continues(kind: str, line: str) -> bool:
    """The line continues a paragraph, list item or quote of this kind: it is neither blank nor a
    heading or a code fence, and it starts no new block after this kind."""
    return bool(
        line.strip()
        and not HEADING_RE.match(line)
        and fence(line, None) is None
        and line_kind(line) not in STARTS_NEW[kind]
    )


class _Reader:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.findings: list[Finding] = []
        self.files_by_iri: dict[str, str] = {}
        self.files: list[FileState] = []
        self.lines: dict[str, list[Line]] = {}

    def finding(self, code: str, file: str, line: int, message: str) -> None:
        self.findings.append(Finding(code, file, line, message))

    def read(self, rel: str, path: Path) -> Document | None:
        # max_file_size_mib in understander.yml, 0 for no limit
        limit = self.config.max_file_size_mib * MIB
        raw, state = read_file(rel, path, limit)
        self.files.append(state)
        try:
            text = file_text(raw, state.size, limit)
        except FileTooLargeError as e:
            message = _(
                "The file has {size} bytes. understander reads files up to {limit} bytes. "
                "max_file_size_mib in understander.yml sets another limit."
            )
            self.finding("E-FILE-SIZE", rel, 1, message.format(size=e.size, limit=limit))
            return None
        except UnicodeDecodeError as e:
            # e.object holds the bytes that the codec decoded, after a byte order mark
            line = e.object[: e.start].count(b"\n") + 1
            self.finding(
                "E-ENCODING",
                rel,
                1,
                _(
                    "The file is not saved as UTF-8. The first invalid byte is in line {line}."
                ).format(line=line),
            )
            return None
        lines = text.split("\n")
        front_matter: dict[str, Any] = {}
        match = FRONT_MATTER_RE.match(text)
        if match:
            parsed = self.front_matter(rel, match.group(1))
            if parsed is None:
                return None
            front_matter = parsed
        start = body_start(match)

        document = self.document(rel, front_matter, lines[start:])
        if document is None:
            return None
        self.allowed_values(document, front_matter, lines[:start])
        self.metadata_rules(document, front_matter, lines[:start])
        document.markers += self.front_matter_markers(document, front_matter, lines[:start])
        self.body(document, lines, start)
        self.lines[rel] = [(i + 1, lines[i]) for i in range(start, len(lines))]
        return document

    def front_matter(self, rel: str, text: str) -> dict[str, Any] | None:
        try:
            data = yaml.safe_load(text)
        except (yaml.YAMLError, ValueError, OverflowError) as e:
            mark = getattr(e, "problem_mark", None)
            # The YAML text starts in line 2 of the file, after the opening ---
            problem = getattr(e, "problem", None) or str(e)
            if mark:
                message = _("The front matter is not valid YAML in line {line}: {problem}.")
                message = message.format(line=mark.line + 2, problem=problem)
                # Two wikilinks or text after one in a line are no valid YAML
                yaml_lines = text.splitlines()
                if mark.line < len(yaml_lines) and "[[" in yaml_lines[mark.line]:
                    message += " " + _(
                        "In the front matter a wikilink stands in quotation marks, such as "
                        '`"[[target]]"`, several as a list with one link per line.'
                    )
            else:
                message = _("The front matter is not valid YAML: {problem}.").format(
                    problem=problem
                )
            self.finding("E-FRONT-MATTER", rel, 1, message)
            return None
        except RecursionError:
            # PyYAML builds nested lists and mappings recursively
            self.finding("E-FRONT-MATTER", rel, 1, _("The front matter is nested too deeply."))
            return None
        if data is None:
            return {}
        if not isinstance(data, dict):
            self.finding(
                "E-FRONT-MATTER", rel, 1, _("The front matter is not a mapping of keys to values.")
            )
            return None
        # A key is a single value; safe_load rejects a list or mapping as key
        front_matter = {str(k): v for k, v in data.items()}
        # The file is not read, as for any E-FRONT-MATTER
        valid = True
        for key in TEXT_METADATA:
            value = front_matter.get(key)
            if form(value) == "list":
                message = _("The value of {key} is a list. understander reads {key} as text.")
            elif form(value) == "mapping":
                message = _(
                    "The value of {key} is a mapping of keys to values. understander reads {key} "
                    "as text."
                )
            else:
                continue
            self.finding("E-FRONT-MATTER", rel, 1, message.format(key=key))
            valid = False
        return front_matter if valid else None

    def document(self, rel: str, front_matter: dict[str, Any], body: list[str]) -> Document | None:
        """The document of a file: ID from id or the path, type from type or the folder."""
        config = self.config
        type_ = metadata(front_matter, "type")
        if type_ is None:
            # markdown_files returns only files under the path of a document type
            types = config.document_types_of(rel)
            if len(types) > 1:
                self.finding(
                    "E-TYPE-AMBIGUOUS",
                    rel,
                    1,
                    # understander cannot know which type is meant, so it names each
                    _(
                        "The file lies in the folder {folder} of several document types. type: in "
                        "the front matter names the type, {options}."
                    ).format(
                        folder=folder_name(config.document_types[types[0]].path),
                        options=one_of(
                            [
                                _("`type: {key}` for {label}").format(
                                    key=key, label=config.document_types[key].label
                                )
                                for key in types
                            ]
                        ),
                    ),
                )
                return None
            type_ = types[0] if types else None
        if not isinstance(type_, str) or type_ not in config.document_types:
            self.finding(
                "E-TYPE-UNKNOWN",
                rel,
                1,
                _("The type '{type}' is not a document type in {file}.").format(
                    type=type_, file=config.ontology_source
                ),
            )
            return None
        id_value = metadata(front_matter, "id")
        if id_value is not None:
            identifier = str(id_value)
            iri = config.base + iri_escape(identifier)
            default_title = identifier
        else:
            # Without id the path is the identifier, encoded like an id
            identifier = "doc/" + rel.removesuffix(".md")
            iri = config.base + iri_escape(identifier)
            default_title = first_h1(body) or PurePosixPath(rel).stem
        # An id can give the same identifier as the path of a file without id
        if iri in self.files_by_iri:
            self.finding(
                "E-ID-DUPLICATE",
                rel,
                1,
                _("The identifier {id} also belongs to {file}.").format(
                    id=identifier, file=self.files_by_iri[iri]
                ),
            )
            return None
        title = front_matter.get("title")
        document = Document(rel, iri, type_, default_title if title is None else str(title))
        self.files_by_iri[iri] = rel
        for tag in tag_entries(front_matter):
            # A list or mapping is no tag, E-TAG-FORMAT names its form
            if tag is not None and form(tag) is None:
                document.tags.append(str(tag).removeprefix("#"))
        owner = metadata(front_matter, "owner")
        document.owner = None if owner is None else str(owner)
        return document

    def allowed_values(
        self, document: Document, front_matter: dict[str, Any], lines: list[str]
    ) -> None:
        """A finding for each namespace, owner and tag outside its section in understander.yml,
        at the line of the key in the front matter."""
        config = self.config
        id_value = metadata(front_matter, "id")
        # The namespace is the part of the id before the last /
        namespace = "" if id_value is None else str(id_value).rpartition("/")[0]
        checks = [
            (
                "E-NAMESPACE-UNKNOWN",
                "id",
                config.namespaces,
                [namespace] if namespace else [],
                _(
                    "The namespace '{value}' of the id is not under namespaces in "
                    "understander.yml. Allowed are: {allowed}."
                ),
            ),
            (
                "E-OWNER-UNKNOWN",
                "owner",
                config.owners,
                [document.owner] if document.owner is not None else [],
                _(
                    "The owner '{value}' is not under owners in understander.yml. "
                    "Allowed are: {allowed}."
                ),
            ),
            (
                "E-TAG-UNKNOWN",
                "tags",
                config.tags,
                document.tags,
                _(
                    "The tag '{value}' is not under tags in understander.yml. "
                    "Allowed are: {allowed}."
                ),
            ),
        ]
        for code, key, section, values, message in checks:
            if section is None:
                continue
            allowed = ", ".join(sorted(section))
            for value in values:
                if value not in section:
                    text = message.format(value=value, allowed=allowed)
                    self.finding(code, document.file, key_line(lines, key), text)

    def metadata_rules(
        self, document: Document, front_matter: dict[str, Any], lines: list[str]
    ) -> None:
        """Findings for missing required metadata, an id without the prefix of its type and
        invalid or repeated tags."""
        document_type = self.config.document_types[document.type]
        label = self.config.label(document.type)
        for key in REQUIRED_METADATA:
            if not document_type.requires(key):
                continue
            missing = not document.tags if key == "tags" else metadata(front_matter, key) is None
            if missing:
                code = "E-ID-MISSING" if key == "id" else "E-METADATA-MISSING"
                message = _(
                    "The document has no {key} in the front matter. It is required for {type}."
                )
                self.finding(code, document.file, 1, message.format(key=key, type=label))
        id_value = metadata(front_matter, "id")
        prefix = document_type.prefix
        if id_value is not None and prefix:
            identifier = str(id_value)
            if not identifier.rpartition("/")[2].startswith(prefix + "-"):
                message = _(
                    "The id {id} does not start with '{prefix}-' after the last /. {prefix} is the "
                    "prefix of {type}."
                )
                text = message.format(id=identifier, prefix=prefix, type=label)
                self.finding("E-ID-PREFIX", document.file, key_line(lines, "id"), text)
        self.tag_rules(document, front_matter, lines)

    def tag_rules(self, document: Document, front_matter: dict[str, Any], lines: list[str]) -> None:
        """E-TAG-FORMAT and E-TAG-DUPLICATE at the line of tags."""
        line = key_line(lines, "tags")
        # First spelling of each tag, by its form without regard to case
        first: dict[str, str] = {}
        for entry in tag_entries(front_matter):
            problem = tag_problem(entry)
            if problem is not None:
                self.finding("E-TAG-FORMAT", document.file, line, problem)
            if not isinstance(entry, str):
                continue
            tag = entry.removeprefix("#")
            key = tag.casefold()
            if key not in first:
                first[key] = tag
                continue
            same = first[key]
            if same == tag:
                message = _("The tag '{tag}' stands twice in the document.")
            else:
                message = _(
                    "The tag '{tag}' is the same tag as '{first}'. Obsidian does not "
                    "distinguish upper and lower case in tags."
                )
            text = message.format(tag=tag, first=same)
            self.finding("E-TAG-DUPLICATE", document.file, line, text)

    def front_matter_markers(
        self, document: Document, front_matter: dict[str, Any], lines: list[str]
    ) -> list[Marker]:
        markers = []
        for key, value in front_matter.items():
            if key in METADATA_KEYS:
                continue
            values = value if isinstance(value, list) else [value]
            links = [link for v in values if isinstance(v, str) for link in LINK_RE.findall(v)]
            line_of_key = key_line(lines, key)
            unquoted = self.unquoted_links(value, lines, line_of_key)
            relation = self.config.relation_by_field(key)
            if relation is None:
                # A wikilink without quotation marks counts as a link, so a typo in the field
                # name stands out the same way
                if links or unquoted:
                    self.finding(
                        "E-FIELD-UNKNOWN",
                        document.file,
                        line_of_key,
                        _(
                            "The field '{field}' is not a relation in {file}. The link is ignored."
                        ).format(field=key, file=self.config.ontology_source),
                    )
                continue
            for line, target in unquoted:
                self.finding(
                    "E-FIELD-NO-LINK",
                    document.file,
                    line,
                    _(
                        "The field '{field}' contains [[{target}]] without quotation marks, and "
                        "YAML reads it as a list in a list. In the front matter a wikilink stands "
                        'in quotation marks, such as `"[[{target}]]"`.'
                    ).format(field=key, target=target),
                )
            if not links and not unquoted:
                self.finding(
                    "E-FIELD-NO-LINK",
                    document.file,
                    line_of_key,
                    _("The field '{field}' has no link.").format(field=key),
                )
            for link in links:
                line = next(
                    (
                        i + 1
                        for i, text in enumerate(lines)
                        if i + 1 >= line_of_key and f"[[{link}]]" in text
                    ),
                    line_of_key,
                )
                markers.append(
                    Marker(document.file, line, document.iri, relation, parse_link(link))
                )
        return markers

    @staticmethod
    def unquoted_links(value: object, lines: list[str], line_of_key: int) -> list[tuple[int, str]]:
        """The wikilinks without quotation marks in the value of a field, with their lines: the
        value itself on the line of the key, each entry of its list on the line of its list item."""
        target = unquoted_link(value)
        if target is not None:
            return [(line_of_key, target)]
        found = []
        after = line_of_key
        for entry in value if isinstance(value, list) else []:
            target = unquoted_link(entry)
            if target is None:
                continue
            # The first list item after the previous one that starts with [[ and names the target
            after = next(
                (
                    i + 1
                    for i, text in enumerate(lines)
                    if i + 1 > after
                    and text.lstrip().startswith("-")
                    and text.lstrip()[1:].lstrip().startswith(f"[[{target}]]")
                ),
                after,
            )
            found.append((after, target))
        return found

    def split(  # noqa: C901, PLR0912, PLR0915  # one pass over the lines
        self, file: str, lines: list[str], body_start: int
    ) -> tuple[list[_Heading | _RawBlock], list[tuple[int, str]]]:
        """Split the body into headings and blocks, as Obsidian does, and return them
        with the IDs that name the front matter.

        A block is a paragraph, a list item, a table, a quote or a code fence. List items that
        follow each other form a list. A block ID that names no block gives E-BLOCK-ID-POSITION.
        """
        items: list[_Heading | _RawBlock] = []
        # The IDs right after the front matter, with only blank lines before them
        front: list[tuple[int, str]] = []
        block: _RawBlock | None = None
        code: _RawBlock | None = None
        open_fence: str | None = None
        # The last item is a list that a following list item continues, also after blank lines
        list_open = False

        def append(item: _Heading | _RawBlock) -> None:
            nonlocal list_open
            items.append(item)
            list_open = False

        def name(item: _Heading | _RawBlock, no: int, block_id: str) -> None:
            # An item carries the last of its IDs, the earlier ones get their finding at the end
            item.ids.append((no, block_id))
            item.id, item.id_line = block_id, no

        def inner_ids(paragraph: _RawBlock) -> None:
            # An ID at the end of a line that more text of the same paragraph, list item or quote
            # follows names nothing. A line with only the ID has its finding from the loop.
            for no, text in paragraph.lines[:-1]:
                inner = BLOCK_ID_RE.search(text)
                if inner and not STANDALONE_ID_RE.match(text):
                    self.finding(
                        "E-BLOCK-ID-POSITION",
                        file,
                        no,
                        _(
                            "The block ID ^{block_id} is at the end of a line that is followed by "
                            "more text of the same block without a blank line, and names no "
                            "block. An ID stands after its block, at the end of its last line or "
                            "in its own line with a blank line after it."
                        ).format(block_id=inner.group(1)),
                    )

        def close() -> None:
            nonlocal block, list_open
            if block is None:
                return
            match = BLOCK_ID_RE.search(block.lines[-1][1])
            if block.kind == "table":
                # An ID at the end of a row or of a cell names the table. A code span is text.
                for no, text in block.lines:
                    for found in TABLE_ID_RE.finditer(CODE_SPAN_RE.sub("", text)):
                        name(block, no, found.group(1))
            elif match:
                name(block, block.lines[-1][0], match.group(1))
            if block.kind != "table":
                inner_ids(block)
            if block.kind != "item":
                append(block)
            else:
                last = items[-1] if items else None
                if not (list_open and isinstance(last, _RawBlock)):
                    last = _RawBlock("list", [])
                    items.append(last)
                last.items.append(block)
                last.lines += block.lines
                list_open = True
            block = None

        body = lines[body_start:]
        for index, line in enumerate(body):
            no = body_start + index + 1
            following = body[index + 1] if index + 1 < len(body) else ""
            if code is not None:
                code.lines.append((no, line))
                open_fence = fence(line, open_fence)
                if open_fence is None:
                    append(code)
                    code = None
                continue
            if block is not None and block.kind == "table":
                # A table row continues the table, even if it looks like a heading or list item
                if table_row(line, leading=block.leading):
                    block.lines.append((no, line))
                    continue
                table = block
                close()
                # A line with only an ID right after the table names it before a blank line or
                # the end. Before another line it is a paragraph like after a heading.
                standalone = STANDALONE_ID_RE.match(line)
                if standalone and not following.strip():
                    name(table, no, standalone.group(1))
                    continue
            open_fence = fence(line, None)
            if open_fence is not None:
                close()
                code = _RawBlock("code", [(no, line)])
                continue
            heading = HEADING_RE.match(line)
            if heading:
                close()
                text = heading_text(heading)
                match = BLOCK_ID_RE.search(text)
                item = _Heading(no, text, len(heading.group(1)))
                if match:
                    name(item, no, match.group(1))
                append(item)
                continue
            if not line.strip():
                close()
                continue
            standalone = STANDALONE_ID_RE.match(line)
            if standalone and block is None and not following.strip():
                # Followed by a blank line or the end, the ID names the item before it, and the
                # item carries the last such ID. Before the first item it names the front matter,
                # in a file without front matter nothing.
                last = items[-1] if items else None
                if last is not None:
                    name(last, no, standalone.group(1))
                elif body_start:
                    front.append((no, standalone.group(1)))
                else:
                    self.finding(
                        "E-BLOCK-ID-POSITION",
                        file,
                        no,
                        _(
                            "The block ID ^{block_id} is at the start of the text and names no "
                            "block. An ID stands after its block, at the end of its last line or "
                            "in its own line with a blank line after it."
                        ).format(block_id=standalone.group(1)),
                    )
                list_open = False
                continue
            # Otherwise a line with only an ID starts a paragraph or continues the block before
            # it. If the next line continues the same block, the ID names nothing. If it starts
            # a new block, the ID names the block that ends with it.
            kind = line_kind(line)
            current = block
            if current is None or kind in STARTS_NEW[current.kind]:
                close()
                # A list item or quote is never the header of a table
                if kind == "para" and table_start(line, following):
                    block = _RawBlock("table", [(no, line)], leading=line.startswith("|"))
                    continue
                current = block = _RawBlock(kind, [])
            current.lines.append((no, line))
            if standalone and continues(current.kind, following):
                self.finding(
                    "E-BLOCK-ID-POSITION",
                    file,
                    no,
                    _(
                        "The block ID ^{block_id} is directly before a line of text and names no "
                        "block. An ID stands after its block, at the end of its last line or in "
                        "its own line with a blank line after it."
                    ).format(block_id=standalone.group(1)),
                )
        # A code fence without closing line runs to the end and has no ID after it
        close()
        self.earlier_ids(file, items, front)
        return items, front

    def earlier_ids(
        self, file: str, items: list[_Heading | _RawBlock], front: list[tuple[int, str]]
    ) -> None:
        """E-BLOCK-ID-POSITION for each ID of a heading, block or the front matter before its
        last one."""
        for no, block_id in front[:-1]:
            self.finding(
                "E-BLOCK-ID-POSITION",
                file,
                no,
                _(
                    "The block ID ^{block_id} names no block because the front matter gets the ID "
                    "^{existing} further down. The front matter carries exactly one ID, the last "
                    "one."
                ).format(block_id=block_id, existing=front[-1][1]),
            )
        for item in items:
            table = isinstance(item, _RawBlock) and item.kind == "table"
            for no, block_id in item.ids[:-1]:
                if table:
                    message = _(
                        "The block ID ^{block_id} names no block because the table has the ID "
                        "^{existing} further down. A table carries exactly one ID, the last one in "
                        "it or after it."
                    )
                else:
                    message = _(
                        "The block ID ^{block_id} names no block because the block gets the ID "
                        "^{existing} further down. A block carries exactly one ID, the last one."
                    )
                self.finding(
                    "E-BLOCK-ID-POSITION",
                    file,
                    no,
                    message.format(block_id=block_id, existing=item.id),
                )

    def heading_fields(self, document: Document, heading: _Heading) -> None:
        """E-FIELD-IN-HEADING for each inline field in a heading that would give a relationship,
        E-FIELD-NO-LINK or E-FIELD-UNKNOWN in a block. understander reads no fields in headings."""
        line = CODE_SPAN_RE.sub("", heading.text).replace("\\|", "|")
        fields = [(m.group(1), m.group(2)) for m in WRAPPED_RE.finditer(line)]
        if not fields:
            match = LINE_FIELD_RE.match(line)
            fields = [(match.group(1), match.group(2))] if match else []
        for raw, value in fields:
            name = raw.rstrip()
            if self.config.relation_by_field(name) or LINK_RE.search(value):
                self.finding(
                    "E-FIELD-IN-HEADING",
                    document.file,
                    heading.line,
                    _(
                        "The inline field '{field}' is in a heading. understander reads no fields "
                        "in headings. A relationship of the whole document belongs in the front "
                        "matter, a relationship of a part in a block with a block ID below the "
                        "heading, such as a paragraph or a list item."
                    ).format(field=name),
                )

    def body(  # noqa: C901  # fragments of headings and blocks in one pass
        self, document: Document, lines: list[str], body_start: int
    ) -> None:
        # Headings and block IDs share the fragments of a document. On a collision the
        # first part forms the node.
        section: str | None = None
        fragments: dict[str, int] = {}

        def collides(fragment: str, line: int, consequence: str) -> bool:
            if fragment in fragments:
                self.finding(
                    "E-FRAGMENT-DUPLICATE",
                    document.file,
                    line,
                    _("The fragment #{fragment} already occurs in line {line}.").format(
                        fragment=fragment, line=fragments[fragment]
                    )
                    + " "
                    + consequence,
                )
                return True
            fragments[fragment] = line
            return False

        def add(item: _Heading | _RawBlock, line: int, text: str) -> str | None:
            """Add the block with the ID of the item and return its IRI.

            Returns None for an item without ID and IGNORED for an ID that an earlier part
            already has.
            """
            if item.id is None:
                return None
            if collides(item.id.lower(), item.id_line, _("This block is ignored.")):
                return IGNORED
            block_id = item.id.lower()
            source = f"{document.iri}#{block_id}"
            document.block_ids.add(block_id)
            block_type, error = self.config.block_type_of(item.id)
            if block_type is None:
                self.finding("E-BLOCK-TYPE", document.file, item.id_line, error)
            document.blocks.append(Block(source, line, text, block_type, section))
            return source

        items, front = self.split(document.file, lines, body_start)
        if front:
            document.front_matter_id = front[-1][1].lower()
        for item in items:
            if isinstance(item, _Heading):
                self.heading_fields(document, item)
                fragment = heading_fragment(item.text)
                if collides(fragment, item.line, _("This heading forms no section.")):
                    section = None
                else:
                    section = f"{document.iri}#{fragment}"
                    document.sections.append(Section(section, item.text, item.line))
                document.headings.append(
                    Heading(item.level, heading_key(item.text), item.line, section)
                )
                add(item, item.line, BLOCK_ID_RE.sub("", item.text).strip())
                continue
            first = item.lines[0][0]
            if item.kind == "code":
                add(item, first, self.block_text(item))
                continue
            # Inline fields and mentions belong to the smallest block with an ID around them
            parts = item.items if item.kind == "list" else [item]
            sources = [add(part, part.lines[0][0], self.block_text(part)) for part in parts]
            whole = add(item, first, self.block_text(item)) if item.kind == "list" else None
            for part, source in zip(parts, sources, strict=True):
                owner = source if part.id else whole
                if owner == IGNORED:
                    # The inline fields and links of an ignored block are not evaluated
                    continue
                for no, line in part.lines:
                    document.markers += self.line_markers(document, line, no, owner)

    def block_text(self, block: _RawBlock) -> str:
        """Text of a block without block ID, list markers, checkboxes, quote markers and the
        inline fields of relations. The text of a list joins its items, the text of a code fence
        is its content."""
        if block.kind == "list":
            text = " ".join(self.block_text(item) for item in block.items)
        elif block.kind == "code":
            # Only a closed code fence can have an ID after it
            text = " ".join(line for _no, line in block.lines[1:-1])
        else:
            lines = [line for _no, line in block.lines]
            if block.kind == "table":
                # An ID at the end of a row or of a cell is no part of the text
                lines = [TABLE_ID_RE.sub(" ", line) for line in lines]
            text = " ".join(
                self.without_fields(CHECKBOX_RE.sub("", line.lstrip("> "), count=1))
                for line in lines
                if not self.is_field_line(line)
            )
            text = BLOCK_ID_RE.sub("", text)
        return re.sub(r"\s+", " ", text).strip()

    def without_fields(self, line: str) -> str:
        """The line without the inline fields of relations in brackets.

        A field inside a code span is no field and stays. Code spans are blanked with spaces of
        the same length, so that the positions of the fields fit the line.
        """
        blanked = CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), line)
        for match in reversed(list(WRAPPED_RE.finditer(blanked))):
            if self.config.relation_by_field(match.group(1)):
                line = line[: match.start()] + line[match.end() :]
        return line

    def is_field_line(self, line: str) -> bool:
        """A line that is a field line of a relation, by the same rule as line_markers.

        A line with an inline field in brackets is no field line.
        """
        line = CODE_SPAN_RE.sub("", line)
        if WRAPPED_RE.search(line):
            return False
        match = LINE_FIELD_RE.match(line)
        return bool(match and self.config.relation_by_field(match.group(1)))

    def line_markers(
        self, document: Document, line: str, no: int, block: str | None
    ) -> list[Marker]:
        line = CODE_SPAN_RE.sub("", line).replace("\\|", "|")
        out: list[Marker] = []
        covered: list[tuple[int, int]] = []

        def field_markers(name: str, value: str) -> None:
            links = LINK_RE.findall(value)
            relation = self.config.relation_by_field(name)
            if relation is None:
                if links:
                    self.finding(
                        "E-FIELD-UNKNOWN",
                        document.file,
                        no,
                        _(
                            "The field '{field}' is not a relation in {file}. The link is ignored."
                        ).format(field=name, file=self.config.ontology_source),
                    )
                return
            if not links:
                self.finding(
                    "E-FIELD-NO-LINK",
                    document.file,
                    no,
                    _("The field '{field}' has no link.").format(field=name),
                )
                return
            if block is None:
                self.finding(
                    "E-FIELD-NO-BLOCK",
                    document.file,
                    no,
                    _(
                        "The inline field '{field}' is in a block without a block ID. A "
                        "relationship of the whole document belongs in the front matter, a "
                        "relationship of a part in a block with a block ID."
                    ).format(field=name),
                )
                return
            out.extend(Marker(document.file, no, block, relation, parse_link(x)) for x in links)

        for match in WRAPPED_RE.finditer(line):
            covered.append(match.span())
            field_markers(match.group(1).rstrip(), match.group(2))
        if not covered:
            match = LINE_FIELD_RE.match(line)
            if match:
                covered.append((match.start(1), len(line)))
                field_markers(match.group(1).rstrip(), match.group(2))
        out.extend(
            Marker(document.file, no, block or document.iri, None, parse_link(match[1]))
            for match in LINK_RE.finditer(line)
            if not any(a <= match.start() < b for a, b in covered)
        )
        return out
