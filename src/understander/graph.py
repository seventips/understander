"""Resolve links, build the triples and query the graph."""

from __future__ import annotations

import difflib
import io
import itertools
import re
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypeVar
from urllib.parse import unquote

import pyoxigraph as ox

from understander.config import RDF_TYPE, RDFS, XSD, Config, U, integer, u
from understander.extract import (
    Document,
    FileState,
    Finding,
    Heading,
    Line,
    Marker,
    extract,
    heading_key,
    iri_escape,
)
from understander.i18n import _, all_of, ngettext

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from understander.config import Relation
    from understander.extract import Link

MENTIONS = U + "mentions"
# The findings after which a file stays out of the graph, so a link to it finds no document
UNREAD_CODES = frozenset(
    {
        "E-TYPE-AMBIGUOUS",
        "E-TYPE-UNKNOWN",
        "E-FRONT-MATTER",
        "E-ENCODING",
        "E-FILE-SIZE",
        "E-ID-DUPLICATE",
    }
)
BLOCK = u("Block")
# The ID after the front matter, in lowercase and without ^
FRONT_MATTER_ID = u("frontMatterId")

# Edge of the graph and the places in the documents where it is written: file, line and the
# ID after the front matter that the link names as written, otherwise ""
Edge = tuple[str, str, str]
Location = tuple[str, int, str]
# A link with a field name without a target: source, relation, file and line
Unresolved = tuple[str, str, str, int]


@dataclass
class Counts:
    documents: int
    sections: int
    blocks: int
    relationships: int
    mentions: int
    triples: int


@dataclass
class ReadResult:
    store: ox.Store
    findings: list[Finding]
    edges: dict[Edge, list[Location]]
    counts: Counts
    # For the index: each Markdown file and the lines of each document
    files: list[FileState] = field(default_factory=list)
    lines: dict[str, list[Line]] = field(default_factory=dict)
    # For check: each link with a field name that has no target
    unresolved: list[Unresolved] = field(default_factory=list)


def build(project: Path, config: Config) -> ReadResult:
    """Read the documents of a project and build the graph."""
    extraction = extract(project, config)
    quads = config.quads()
    for document in extraction.documents:
        quads += document_quads(document, config)
    findings = list(extraction.findings)
    unresolved: list[Unresolved] = []
    edges = resolve(extraction.documents, findings, unresolved)
    quads += [ox.Quad(ox.NamedNode(s), ox.NamedNode(p), ox.NamedNode(o)) for s, p, o in edges]
    store = ox.Store()
    store.extend(quads)
    counts = Counts(
        documents=len(extraction.documents),
        sections=sum(len(d.sections) for d in extraction.documents),
        blocks=sum(len(d.blocks) for d in extraction.documents),
        relationships=sum(1 for _source, p, _target in edges if p != MENTIONS),
        mentions=sum(1 for _source, p, _target in edges if p == MENTIONS),
        triples=len(store),
    )
    findings.sort(key=Finding.sort_key)
    return ReadResult(
        store, findings, edges, counts, extraction.files, extraction.lines, unresolved
    )


def document_quads(document: Document, config: Config) -> list[ox.Quad]:
    out: list[ox.Quad] = []
    doc = ox.NamedNode(document.iri)

    def node(iri: str, kind: str, line: int) -> ox.NamedNode:
        subject = ox.NamedNode(iri)
        out.append(ox.Quad(subject, RDF_TYPE, u(kind)))
        out.append(ox.Quad(subject, u("document"), doc))
        if iri != document.iri:
            out.append(ox.Quad(subject, u("partOf"), doc))
        out.append(ox.Quad(subject, u("file"), ox.Literal(document.file)))
        out.append(ox.Quad(subject, u("line"), integer(line)))
        return subject

    node(document.iri, "Document", 1)
    out.append(ox.Quad(doc, RDF_TYPE, config.type_iri(document.type)))
    out.append(ox.Quad(doc, u("title"), ox.Literal(document.title)))
    out.extend(ox.Quad(doc, u("tag"), ox.Literal(tag)) for tag in document.tags)
    if document.owner is not None:
        out.append(ox.Quad(doc, u("owner"), ox.Literal(document.owner)))
    if document.front_matter_id is not None:
        out.append(ox.Quad(doc, FRONT_MATTER_ID, ox.Literal(document.front_matter_id)))
    for section in document.sections:
        subject = node(section.iri, "Section", section.line)
        out.append(ox.Quad(subject, u("heading"), ox.Literal(section.heading)))
    for block in document.blocks:
        subject = node(block.iri, "Block", block.line)
        out.append(ox.Quad(subject, u("text"), ox.Literal(block.text)))
        if block.section:
            out.append(ox.Quad(subject, u("inSection"), ox.NamedNode(block.section)))
        if block.block_type:
            out.append(ox.Quad(subject, RDF_TYPE, config.type_iri(block.block_type.key)))
    return out


Item = TypeVar("Item")
# The items under the path of their file and under each ending of the path
PathIndex = tuple[dict[str, list[Item]], dict[str, list[Item]]]


def path_index(files: list[tuple[str, Item]]) -> PathIndex[Item]:
    """Each item under the path of its file and under each ending after a slash, such as b/c
    and c for a/b/c, in lowercase without .md, as a link finds a file.

    Paths that differ only in case share a key, so a link to them is ambiguous.
    """
    by_path: dict[str, list[Item]] = defaultdict(list)
    for path, item in files:
        by_path[path.lower().removesuffix(".md")].append(item)
    # In the order of by_path
    by_ending: dict[str, list[Item]] = defaultdict(list)
    for key, items in by_path.items():
        parts = key.split("/")
        for start in range(1, len(parts)):
            by_ending["/".join(parts[start:])].extend(items)
    return by_path, by_ending


def path_hits(index: PathIndex[Item], path: str) -> list[Item]:
    """The items whose path is the path of a link, otherwise those whose path ends with it."""
    by_path, by_ending = index
    key = path.lower().removesuffix(".md")
    return by_path.get(key) or by_ending.get(key, [])


def resolve(
    documents: list[Document],
    findings: list[Finding],
    unresolved: list[Unresolved] | None = None,
) -> dict[Edge, list[Location]]:
    """Resolve the links of all documents like Obsidian: exact path, otherwise a unique ending.

    Returns the edges with their locations, adds E-LINK-TARGET to the findings and each link
    with a field name without a target to unresolved.
    """
    index = path_index([(d.file, d) for d in documents])
    by_file = {d.file: d for d in documents}
    iris = {d.iri for d in documents}
    # The files that a finding keeps out of the graph, each with the code of its first finding
    unread: dict[str, str] = {}
    for finding in findings:
        if finding.code in UNREAD_CODES and finding.file not in by_file:
            unread.setdefault(finding.file, finding.code)
    unread_index = path_index([(file, (file, code)) for file, code in unread.items()])
    edges: dict[Edge, list[Location]] = defaultdict(list)
    for document in documents:
        for marker in document.markers:
            target, reason = _target(marker, index, by_file)
            if target is None:
                # A mention without a target, such as an embedded image, is not in the graph
                if marker.relation is not None:
                    if not reason:
                        reason = _unread(unread_index, marker.link.path) or _no_file(
                            index, marker.link.path
                        )
                    if unresolved is not None:
                        unresolved.append(
                            (marker.source, marker.relation.iri, marker.file, marker.line)
                        )
                    findings.append(
                        Finding(
                            "E-LINK-TARGET",
                            marker.file,
                            marker.line,
                            _("Link target [[{link}]]: {reason}").format(
                                link=marker.link.raw, reason=reason
                            ),
                        )
                    )
                continue
            # A link with #^ that finds a document names the ID after its front matter
            anchor = marker.link.anchor
            pointed = anchor[1:] if target in iris and anchor and anchor.startswith("^") else ""
            if marker.relation is not None:
                from_document = marker.source == document.iri
                levels = _level(
                    marker.relation,
                    marker.link,
                    from_document=from_document,
                    targets_part=target not in iris,
                )
                findings.extend(
                    Finding(
                        "E-RELATION-LEVEL", marker.file, marker.line, with_note(message, pointed)
                    )
                    for message in levels
                )
            predicate = marker.relation.iri if marker.relation else MENTIONS
            edges[(marker.source, predicate, target)].append((marker.file, marker.line, pointed))
    return dict(edges)


def with_note(message: str, pointed: str) -> str:
    """The message, after a link to the ID after the front matter with the sentence on this ID."""
    if not pointed:
        return message
    note = _(
        "The link points to ^{block_id}, which stands right after the front matter and names the "
        "whole document. An ID stands after its block, at the end of its last line or in its own "
        "line with a blank line after it."
    ).format(block_id=pointed)
    return f"{message} {note}"


def _level(
    relation: Relation, target: Link, *, from_document: bool, targets_part: bool
) -> list[str]:
    """A message for each level of the relationship that its reserved relation does not allow.

    The level stands in the link and in the place of the relationship: a target with
    a fragment is a part, except the ID after the front matter, a relationship in the
    front matter starts at the whole document.
    """
    field, link = relation.field, target.raw
    messages = []
    if relation.document_target and targets_part:
        messages.append(
            _(
                "'{field}' points to the part [[{link}]]. The target of '{field}' is a whole "
                "document, linked without #."
            ).format(field=field, link=link)
        )
    if relation.parts and from_document:
        messages.append(
            _(
                "'{field}' stands in the front matter and so starts at the whole document. "
                "'{field}' connects parts: write it as an inline field in a block with a block ID."
            ).format(field=field)
        )
    if relation.parts and not targets_part:
        messages.append(
            _(
                "'{field}' points to the whole document [[{link}]]. The target of '{field}' is a "
                "part, linked with #^ and a block ID or with # and a heading."
            ).format(field=field, link=link)
        )
    return messages


def _target(  # noqa: PLR0911
    marker: Marker, index: PathIndex[Document], by_file: dict[str, Document]
) -> tuple[str | None, str]:
    link = marker.link
    if not link.path:
        document = by_file[marker.file]
    else:
        hits = path_hits(index, link.path)
        if not hits:
            # Worded only for a link with a field name, see _no_file
            return None, ""
        if len(hits) > 1:
            return None, _("ambiguous: {files}.").format(files=", ".join(d.file for d in hits))
        document = hits[0]
    if link.anchor is None:
        return document.iri, ""
    if link.anchor.startswith("^"):
        block_id = link.anchor[1:].lower()
        if block_id in document.block_ids:
            return f"{document.iri}#{block_id}", ""
        # The ID after the front matter names the document
        if block_id == document.front_matter_id:
            return document.iri, ""
        return None, _("block ^{block_id} is missing in {file}.").format(
            block_id=block_id, file=document.file
        )
    keys = [heading_key(part) for part in link.anchor.split("#") if part]
    heading = _heading(document.headings, keys)
    if heading is None:
        return None, _("heading is missing in {file}.").format(file=document.file)
    if heading.section is None:
        return None, _("heading in line {line} of {file} forms no section.").format(
            line=heading.line, file=document.file
        )
    return heading.section, ""


def _unread(index: PathIndex[tuple[str, str]], path: str) -> str:
    """The reason for a link to files that a finding keeps out of the graph, each file with the
    code of its finding by path, empty without such a file. Similar names would point elsewhere."""
    hits = sorted(path_hits(index, path))
    if not hits:
        return ""
    files = all_of(
        [
            _("the file {file} because of the finding {code}").format(file=file, code=code)
            for file, code in hits
        ]
    )
    return _("understander does not read {files}.").format(files=files)


def _no_file(index: PathIndex[Document], path: str) -> str:
    """The reason for a link without a file, with up to three similar names."""
    names = similar_names(index, path)
    if not names:
        return _("no file found.")
    similar = ngettext("Similar name: {names}", "Similar names: {names}", len(names))
    return _("no file found.") + " " + similar.format(names=", ".join(names))


def similar_names(index: PathIndex[Document], path: str) -> list[str]:
    """Up to three names of read files without .md that are like the last part of the path of
    a link, regardless of case, as difflib.get_close_matches finds them with its defaults
    A name of several files stands as the shortest ending of the path of
    each file that a link finds."""
    by_path, _endings = index
    named: dict[str, list[Document]] = defaultdict(list)
    for documents in by_path.values():
        for document in documents:
            named[_name(document.file).lower()].append(document)
    wanted = _name(path).lower()
    names = []
    for name in difflib.get_close_matches(wanted, list(named)):
        documents = sorted(named[name], key=lambda d: d.file)
        if len(documents) == 1:
            names.append(_name(documents[0].file))
        else:
            names.extend(_link_ending(index, document) for document in documents)
    return names[:3]


def _name(path: str) -> str:
    """The last part of a path without .md."""
    return path.removesuffix(".md").rsplit("/", 1)[-1]


def _link_ending(index: PathIndex[Document], document: Document) -> str:
    """The shortest ending of the path without .md that a link finds only this document with,
    otherwise the whole path."""
    path = document.file.removesuffix(".md")
    parts = path.split("/")
    for start in range(len(parts) - 1, 0, -1):
        ending = "/".join(parts[start:])
        if path_hits(index, ending) == [document]:
            return ending
    return path


def _heading(headings: list[Heading], keys: list[str]) -> Heading | None:
    """The heading that #chapter#subchapter names, as in Obsidian.

    The first key names the first heading with that comparison form, each further key the next
    heading after the one found with that comparison form and a deeper level.
    """
    found = None
    wanted = iter(keys)
    key = next(wanted, None)
    for heading in headings:
        if key is None:
            break
        if heading.key == key and (found is None or heading.level > found.level):
            found, key = heading, next(wanted, None)
    return found if key is None else None


def prefixes(config: Config) -> dict[str, str]:
    return {"u": U, "o": config.vocabulary, "rdfs": RDFS, "xsd": XSD}


def dump(store: ox.Store, config: Config) -> bytes:
    """The graph as Turtle with the prefixes u:, o:, rdfs: and xsd:."""
    output = io.BytesIO()
    store.dump(
        output,
        format=ox.RdfFormat.TURTLE,
        from_graph=ox.DefaultGraph(),
        prefixes=prefixes(config),
    )
    return output.getvalue()


def load(data: bytes) -> ox.Store:
    """Store from the Turtle of graph.ttl. Raises SyntaxError if it cannot be parsed."""
    store = ox.Store()
    store.load(input=data, format=ox.RdfFormat.TURTLE)
    return store


def short(term: ox.NamedNode | ox.Literal | ox.BlankNode | ox.Triple | None, config: Config) -> str:
    """Short form of a term.

    An IRI under iri.base is shown without the base and without encoding. A triple
    term is <<( subject predicate object )>>, each part in its short form, a literal between
    quotation marks.
    """
    if term is None:
        return ""
    if isinstance(term, ox.Triple):
        parts = (_in_triple(t, config) for t in (term.subject, term.predicate, term.object))
        return "<<( {} {} {} )>>".format(*parts)
    value = term.value
    if isinstance(term, ox.NamedNode):
        if value.startswith(config.vocabulary):
            return "o:" + value[len(config.vocabulary) :]
        if value.startswith(U):
            return "u:" + value[len(U) :]
        if value.startswith(config.base):
            return unquote(value[len(config.base) :])
    return value


def _in_triple(term: ox.NamedNode | ox.Literal | ox.BlankNode | ox.Triple, config: Config) -> str:
    """A part of a triple term. A literal stands between double quotation marks, with a backslash
    before each " and \\ in it, so that the three parts stay apart when a literal contains
    spaces."""
    if isinstance(term, ox.Literal):
        value = term.value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{value}"'
    return short(term, config)


class UnknownNodeError(Exception):
    """No document and no part has the ID, and no file has the path."""

    def __init__(self, value: str, titled: list[str] | None = None) -> None:
        super().__init__(value)
        # The shortest path of each document whose title is the value, regardless of case
        self.titled = titled or []


class UnknownPartError(Exception):
    """The document has no section and no block with the ID after #."""

    def __init__(self, document: str, fragment: str, iri: str = "") -> None:
        super().__init__(f"{document}#{fragment}")
        self.document = document
        self.fragment = fragment
        # The IRI of the document
        self.iri = iri


class UnknownBlockError(Exception):
    """The document has no block with the ID after #^."""

    def __init__(self, document: str, block: str, iri: str = "") -> None:
        super().__init__(f"{document}#^{block}")
        self.document = document
        self.block = block
        # The IRI of the document
        self.iri = iri


class AmbiguousPathError(Exception):
    """The path as in a link names more than one document."""

    def __init__(self, paths: list[str]) -> None:
        super().__init__(", ".join(paths))
        # The shortest path of each document that names only it
        self.paths = paths


class AmbiguousNodeError(Exception):
    """More than one node has the short form, once with and once without encoding."""

    def __init__(self, nodes: list[str]) -> None:
        super().__init__(", ".join(nodes))
        # The short forms with encoding, which tell the nodes apart
        self.nodes = nodes


def find(store: ox.Store, config: Config, value: str) -> str:
    """IRI of the document or part with the ID, with or without encoding, otherwise
    of the document that the path of its file names as in a link, and of its section or block
    with the ID after #. After #^ only a block, as in a link.

    Raises UnknownNodeError, UnknownPartError, UnknownBlockError, AmbiguousNodeError or
    AmbiguousPathError.
    """
    hits = _with_id(store, config, value)
    if len(hits) > 1:
        raise AmbiguousNodeError([iri[len(config.base) :] for iri in hits])
    if hits:
        return hits[0]
    # The ID of a block holds no #, so the last #^ starts it, also after a document with # in its
    # short form
    path, caret, block = value.rpartition("#^")
    if caret:
        return _block(store, config, _document(store, config, path, value), block)
    path, hash_sign, fragment = value.partition("#")
    document = _document(store, config, path, value)
    if not hash_sign:
        return document
    parts = _with_id(store, config, f"{short(ox.NamedNode(document), config)}#{fragment}")
    if len(parts) > 1:
        raise AmbiguousNodeError([iri[len(config.base) :] for iri in parts])
    if parts:
        return parts[0]
    if _front_matter_id(store, document, fragment):
        return document
    raise UnknownPartError(short(ox.NamedNode(document), config), fragment, document)


def _document(store: ox.Store, config: Config, path: str, value: str) -> str:
    """IRI of the document with the short form path, otherwise whose file the path names as in a
    link. Raises AmbiguousPathError, or UnknownNodeError with the documents titled value."""
    files = _files(store)
    index = path_index([(file, iri) for iri, file in files.items()])
    documents = [iri for iri in _with_id(store, config, path) if iri in files]
    documents = documents or path_hits(index, path)
    if len(documents) > 1:
        raise AmbiguousPathError(
            sorted(_shortest(store, config, index, files[iri], iri) for iri in documents)
        )
    if not documents:
        titled = [
            _shortest(store, config, index, files[iri], iri) for iri in _titled(store, files, value)
        ]
        raise UnknownNodeError(value, sorted(titled))
    return documents[0]


def _block(store: ox.Store, config: Config, document: str, block: str) -> str:
    """IRI of the block of the document with the ID; a section with this ID does not count, as
    in a link. Without such a block, the ID after the front matter names the
    document, as in a link. Raises UnknownBlockError or AmbiguousNodeError."""
    name = short(ox.NamedNode(document), config)
    blocks = [
        iri
        for iri in _with_id(store, config, f"{name}#{block}")
        if ox.Quad(ox.NamedNode(iri), RDF_TYPE, BLOCK) in store
    ]
    if len(blocks) > 1:
        raise AmbiguousNodeError([iri[len(config.base) :] for iri in blocks])
    if blocks:
        return blocks[0]
    if _front_matter_id(store, document, block):
        return document
    raise UnknownBlockError(name, block, document)


def _front_matter_id(store: ox.Store, document: str, value: str) -> bool:
    """Whether value is the ID after the front matter of the document, in any case."""
    quad = ox.Quad(ox.NamedNode(document), FRONT_MATTER_ID, ox.Literal(value.lower()))
    return quad in store


def _with_id(store: ox.Store, config: Config, value: str) -> list[str]:
    """The IRIs of the documents and parts with the ID, with or without encoding, sorted."""
    hits = set()
    for quad in store.quads_for_pattern(None, ox.NamedNode(U + "document"), None):
        if not isinstance(quad.subject, ox.NamedNode):
            continue  # pragma: no mutate - read writes u:document only for IRIs
        iri = quad.subject.value
        if iri.startswith(config.base):
            rest = iri[len(config.base) :]
            if value in (rest, unquote(rest)):
                hits.add(iri)
    return sorted(hits)


def _files(store: ox.Store) -> dict[str, str]:
    """The path of the file of each document, relative to the project folder. Its sections and
    blocks carry the same path."""
    documents = {
        q.subject.value
        for q in store.quads_for_pattern(None, u("document"), None)
        if isinstance(q.subject, ox.NamedNode) and q.subject == q.object
    }
    return {
        q.subject.value: q.object.value
        for q in store.quads_for_pattern(None, u("file"), None)
        if isinstance(q.subject, ox.NamedNode)
        and q.subject.value in documents
        and isinstance(q.object, ox.Literal)
    }


def _titled(store: ox.Store, files: dict[str, str], value: str) -> list[str]:
    """The documents whose title is the value, regardless of case."""
    wanted = value.casefold()
    return [
        q.subject.value
        for q in store.quads_for_pattern(None, u("title"), None)
        if isinstance(q.subject, ox.NamedNode)
        and q.subject.value in files
        and isinstance(q.object, ox.Literal)
        and q.object.value.casefold() == wanted
    ]


def _shortest(
    store: ox.Store, config: Config, index: PathIndex[str], file: str, document: str
) -> str:
    """The shortest ending of the path of the file without .md that names only this document
    as an argument, otherwise the whole path."""
    path = file.removesuffix(".md")
    parts = path.split("/")
    for start in range(len(parts) - 1, 0, -1):
        ending = "/".join(parts[start:])
        if path_hits(index, ending) == [document] and not _with_id(store, config, ending):
            return ending
    return path


def names(store: ox.Store, config: Config) -> dict[str, str]:
    """The name of each document in text outputs.

    A document with id has its short form. A document without id has the shortest ending of the
    path of its file without .md that names only it as an argument, as in a link; if no ending
    does, its short form with doc/.
    """
    files = _files(store)
    index = path_index([(file, iri) for iri, file in files.items()])
    # The short forms of all documents and parts, with and without encoding, as _with_id
    # compares them
    taken = set()
    for quad in store.quads_for_pattern(None, u("document"), None):
        if isinstance(quad.subject, ox.NamedNode) and quad.subject.value.startswith(config.base):
            rest = quad.subject.value[len(config.base) :]
            taken |= {rest, unquote(rest)}
    result = {}
    for iri, file in files.items():
        name = short(ox.NamedNode(iri), config)
        path = file.removesuffix(".md")
        if iri == config.base + iri_escape("doc/" + path):
            parts = path.split("/")
            endings = ("/".join(parts[start:]) for start in range(len(parts) - 1, -1, -1))
            unique = (e for e in endings if path_hits(index, e) == [iri] and e not in taken)
            name = next(unique, name)
        result[iri] = name
    return result


class ServiceError(Exception):
    """The query contains the keyword SERVICE."""


# One token of a SPARQL query at a position. Where a pattern takes more characters than the
# parser of pyoxigraph, for example a backslash in an IRI, the parser rejects the query, so no
# keyword hides inside a skipped token.
SPARQL_TOKEN_RE = re.compile(
    r"(?P<space>\s+)"
    r"|(?P<comment>#[^\n\r]*)"
    r"|(?P<string>'''(?:'{0,2}(?:[^'\\]|\\.))*'''"
    r'|"""(?:"{0,2}(?:[^"\\]|\\.))*"""'
    r"|'(?:[^'\\\n\r]|\\.)*'"
    r'|"(?:[^"\\\n\r]|\\.)*")'
    r"|(?P<iri><[^<>\x00-\x20]*>)"
    r"|(?P<variable>[?$]\w+)"
    r"|(?P<name>(?:[^\W\d][\w.-]*)?:(?:[\w.:%-]|\\.)*)"
    r"|(?P<word>\w+)"
    r"|(?P<other>.)",
    re.DOTALL,
)
# Tokens after which a < can be the comparison "less than" instead of the start of an IRI
VALUE_TOKENS = frozenset({"string", "iri", "variable", "name", "word"})
# Escape of a codepoint, replaced in the whole query before parsing (SPARQL 1.1 section 19.2)
CODEPOINT_ESCAPE_RE = re.compile(r"\\u([0-9A-Fa-f]{4})|\\U([0-9A-Fa-f]{8})")


def _codepoint(escape: re.Match[str]) -> str:
    code = int(escape.group(1) or escape.group(2), 16)
    return chr(code) if code <= sys.maxunicode else escape.group()


def uses_service(text: str) -> bool:
    """True if the query contains the keyword SERVICE, in any case.

    Comments, strings, IRIs, variables and the local part of a prefixed name such as o:service
    do not count. The parser of pyoxigraph reads a keyword without a word boundary after it, so
    1SERVICE, trueSERVICE, SERVICE:ep and SERVICEo:ep contain the keyword. A word counts if it
    contains SERVICE, a prefixed name if the part before the colon does.

    After a value, a < can start an IRI or be a comparison. In FILTER(?a<?b)SERVICE#> the parser
    reads a comparison, the keyword and a comment, so the check follows both readings. In the
    reading as comparison, a word between < and > counts only after a ) or a {: a comparison
    stands in parentheses, and SERVICE needs a group, after the ) or inside EXISTS { }.

    pyoxigraph replaces each \\uXXXX and \\UXXXXXXXX only in IRIs and strings. There an
    escaped quote is content, while replacing it in the whole text ends the string earlier. The
    check therefore reads the text as it is and with each escape replaced by its character, and
    finds SERVICE if one of the two contains it.
    """
    replaced = CODEPOINT_ESCAPE_RE.sub(_codepoint, text)
    return _has_keyword(text) or (replaced != text and _has_keyword(replaced))


def _has_keyword(text: str) -> bool:
    """True if one reading of < in the text contains the keyword SERVICE, see uses_service."""
    # State: position, whether a value ends before it, and for the reading of <...> as a
    # comparison the position of the > and whether a ) or { came after the <
    seen: set[tuple[int, bool, int, bool]] = set()
    todo = [(0, False, -1, False)]
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        position, after_value, end, left = state
        token = SPARQL_TOKEN_RE.match(text, position)
        if token is None:
            continue
        kind, word = token.lastgroup, token.group()
        if kind == "iri" and after_value:
            todo.append((position + 1, False, token.end() - 1, False))
        inside = token.end() <= end
        if not inside:
            end, left = -1, False
        if _names_service(kind, word) and (not inside or left):
            return True
        if kind in {"space", "comment"}:
            todo.append((token.end(), after_value, end, left))
        else:
            value = kind in VALUE_TOKENS or word in {")", "]", "}"}
            todo.append((token.end(), value, end, left or word in {")", "{"}))
    return False


def _names_service(kind: str | None, token: str) -> bool:
    """True for a word with SERVICE in it and a prefixed name with SERVICE before the colon."""
    if kind == "word":
        return "service" in token.casefold()
    if kind == "name":
        return "service" in token.partition(":")[0].casefold()
    return False


# The characters that SPARQL counts as blank space
SPARQL_SPACE = " \t\r\n"

# Values for variables of a query, as Store.query takes them
Substitutions = dict[ox.Variable, ox.NamedNode | ox.BlankNode | ox.Literal | ox.Triple]


def query(
    store: ox.Store, config: Config, text: str, substitutions: Substitutions | None = None
) -> ox.QuerySolutions | ox.QueryBoolean | ox.QueryTriples:
    """Run a SPARQL query with the prefixes u:, o: and rdfs: and iri.base as BASE.

    substitutions sets variables of the SELECT line to values (SEP-0007), as for the parameters
    of a team command. Raises SyntaxError if the text is no valid query. An update such as INSERT
    is no query. Raises ServiceError before running a query with SERVICE, which would send a
    request to another SPARQL endpoint.

    The parser reads the text without the space, tabs and line breaks at its end, the blank space
    of SPARQL. For something missing at the end, the position in the SyntaxError is then the end
    of the last line with text.
    """
    text = text.rstrip(SPARQL_SPACE)
    if uses_service(text):
        raise ServiceError
    names = ("u", "o", "rdfs")
    query_prefixes = {name: iri for name, iri in prefixes(config).items() if name in names}
    return store.query(
        text, base_iri=config.base, prefixes=query_prefixes, substitutions=substitutions
    )


T = TypeVar("T")

# Limits of ask. 0 means no limit.
TIMEOUT = 60
MAX_ROWS = 10_000
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
# Interval in seconds in which the main thread checks the query, so that Ctrl+C ends the wait
WAIT_STEP = 0.1


class TimeLimitError(Exception):
    """The query did not finish within the time limit."""


class TooManyError(Exception):
    """The result has more rows or triples than the limit."""

    def __init__(self, *, triples: bool) -> None:
        super().__init__()
        self.triples = triples


class TooLargeError(Exception):
    """The output of the result has more bytes than the limit."""


@dataclass(frozen=True)
class Solutions:
    """Rows of a SELECT query with the names of its variables in order."""

    variables: list[str]
    rows: list[ox.QuerySolution]


# The limits and the substitutions are keyword arguments of the one query
def answer(  # noqa: PLR0913
    store: ox.Store,
    config: Config,
    text: str,
    *,
    timeout: int,
    max_rows: int,
    max_bytes: int = 0,
    substitutions: Substitutions | None = None,
) -> ox.QueryBoolean | Solutions | list[ox.Triple]:
    """Run a query with the limits of time, rows and bytes and read its result.

    A SELECT query gives Solutions, CONSTRUCT and DESCRIBE give a list of triples. At most
    max_rows + 1 rows or triples are read; with more than max_rows the call raises TooManyError.
    While reading, the call adds up the bytes of the literals in UTF-8, which every output format
    writes at least, and raises TooLargeError above max_bytes. The caller checks the formatted
    output against the same limit. Raises TimeLimitError after timeout seconds. Each limit is off
    with 0. The errors of query reach the caller as they are.
    """

    def evaluate() -> ox.QueryBoolean | Solutions | list[ox.Triple]:
        result = query(store, config, text, substitutions)
        if isinstance(result, ox.QueryBoolean):
            return result
        items: list = []
        size = 0
        for item in itertools.islice(result, max_rows + 1) if max_rows else result:
            items.append(item)
            if max_bytes:
                size += _literal_bytes(item)
                if size > max_bytes:
                    raise TooLargeError
        if max_rows and len(items) > max_rows:
            raise TooManyError(triples=isinstance(result, ox.QueryTriples))
        if isinstance(result, ox.QuerySolutions):
            return Solutions([v.value for v in result.variables], items)
        return items

    return within(timeout, evaluate)


def _literal_bytes(item: ox.QuerySolution | ox.Triple) -> int:
    """Bytes in UTF-8 of the literals in a row or triple."""
    terms = (item.subject, item.predicate, item.object) if isinstance(item, ox.Triple) else item
    return sum(len(t.value.encode("utf-8")) for t in terms if isinstance(t, ox.Literal))


def within(seconds: int, function: Callable[[], T]) -> T:
    """Run function in a thread and return its result. Raises TimeLimitError after seconds.

    pyoxigraph releases the GIL while it evaluates a query, so the main thread can stop waiting.
    The thread is a daemon: a query that still runs after the limit ends with the process.
    The main thread waits in short steps, so that Ctrl+C ends the wait also under
    Windows, where a long wait for a lock ignores it. With 0 seconds there is no limit.
    """
    results: list[T] = []
    errors: list[Exception] = []

    def run() -> None:
        try:
            results.append(function())
        except Exception as e:  # noqa: BLE001 — handed to the main thread and raised there
            # The traceback holds the frames of the thread with the result of pyoxigraph. That
            # result may only be released in the thread that created it.
            errors.append(e.with_traceback(None))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    deadline = time.monotonic() + seconds
    while thread.is_alive():
        left = deadline - time.monotonic()
        if seconds and left <= 0:
            raise TimeLimitError
        thread.join(min(WAIT_STEP, left) if seconds else WAIT_STEP)
    if errors:
        raise errors[0]
    return results[0]


def _tsv_term(term: ox.NamedNode | ox.Literal | ox.BlankNode | ox.Triple | None) -> str:
    """A term in SPARQL TSV. str() writes a triple term at the top without <<( and )>>."""
    if term is None:
        return ""
    return f"<<( {term} )>>" if isinstance(term, ox.Triple) else str(term)


def results_json(solutions: Solutions) -> bytes:
    """SPARQL Query Results JSON of the rows, written by pyoxigraph, a triple term as in SPARQL 1.2.

    pyoxigraph serializes only a whole QuerySolutions, which a list of rows is not. The rows are
    therefore written as SPARQL TSV, whose terms have the syntax that str() gives in pyoxigraph,
    and parsed back. An unbound variable is an empty field.
    """
    lines = ["\t".join(f"?{name}" for name in solutions.variables)]
    lines += [
        "\t".join(_tsv_term(row[name]) for name in solutions.variables) for row in solutions.rows
    ]
    parsed = ox.parse_query_results("\n".join(lines) + "\n", format=ox.QueryResultsFormat.TSV)
    return parsed.serialize(format=ox.QueryResultsFormat.JSON) or b""
