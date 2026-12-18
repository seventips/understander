"""Read and validate understander.yml and translate it into triples."""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pyoxigraph as ox
import yaml

from understander import i18n
from understander.i18n import N_, _, ngettext
from understander.project import CONFIG_FILE, inside_project, normalize_path

U = "https://example.org/understander#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
XSD = "http://www.w3.org/2001/XMLSchema#"
RDF_TYPE = ox.NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
RDFS_LABEL = ox.NamedNode(RDFS + "label")

# Front matter keys that hold metadata and cannot be the field name of a relation
METADATA_KEYS = frozenset({"id", "type", "title", "owner", "tags", "aliases", "cssclasses"})

# Keys that understander knows; any other key ends loading
TOP_KEYS = frozenset(
    {
        "iri",
        "language",
        "max_file_size_mib",
        "import",
        "paths",
        "document_types",
        "block_types",
        "relations",
        "owners",
        "namespaces",
        "tags",
        "warnings",
    }
)
# Warnings that a project can switch on for check
WARNINGS = ("description",)
# Sections with the allowed values of owner, the namespace of an id and the tags
VALUE_SECTIONS = ("owners", "namespaces", "tags")
VALUE_KEYS = frozenset({"label", "description"})
NAMESPACE_KEYS = frozenset({"label", "description", "owner"})
IMPORT_KEYS = frozenset({"ontology", "commands"})
# The ontology stands in understander.yml or in the file under import.ontology
ONTOLOGY_FILE_KEYS = frozenset({"iri", "document_types", "block_types", "relations"})
# Largest file in MiB that read reads, 0 for no limit
DEFAULT_MAX_FILE_SIZE_MIB = 1
IRI_KEYS = frozenset({"base", "vocabulary"})
DOCUMENT_TYPE_KEYS = frozenset(
    {"label", "path", "description", "prefix", "color", "id_required", "required_metadata"}
)
# Metadata that a document type can require in the front matter
REQUIRED_METADATA = ("id", "title", "owner", "tags")
BLOCK_TYPE_KEYS = frozenset({"abbreviation", "label", "description"})

KEY_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")

ABBREVIATION_RE = re.compile(r"[a-z]+")
DIGITS = "0123456789"
RELATION_KEYS = frozenset(
    {
        "field",
        "meaning",
        "color",
        "both_directions",
        "write_once",
        "acyclic",
        "max_incoming",
        "max_outgoing",
        "allowed",
        "required",
        "incompatible",
        "same_type",
    }
)
ALLOWED_KEYS = frozenset(
    {"from", "to", "from_block", "to_block", "max_outgoing", "max_incoming", "required"}
)


@dataclass(frozen=True)
class Reserved:
    """Meaning and behaviour of a reserved relation, the same in every project."""

    meaning: str
    why: bool
    what_if: bool
    both_directions: bool = False
    # The target is replaced, its successor is the source
    replaces: bool = False
    # Roles in status: the source derives from the target; the source
    # solves the target; the two documents contradict
    derives: bool = False
    solves: bool = False
    contradicts: bool = False
    # Levels that check allows: the target is a whole document; source and target are
    # parts. Any other relationship of a reserved relation may connect documents and parts.
    document_target: bool = False
    parts: bool = False


# The reserved relations and block types of the core. Their keys stand only here in src/.
# Read-only, so that no code changes the meaning of the core at
# run time.
RESERVED = MappingProxyType(
    {
        "derives-from": Reserved(
            N_("The source exists because the target exists."),
            why=True,
            what_if=True,
            derives=True,
        ),
        "resolves": Reserved(
            N_(
                "The source describes the solution to a problem or the answer to a question "
                "stated in the target."
            ),
            why=True,
            what_if=True,
            solves=True,
        ),
        "constrained-by": Reserved(
            N_("The target sets binding limits that the source must keep to."),
            why=False,
            what_if=True,
        ),
        "informed-by": Reserved(
            N_("The source received hints or context from the target without depending on it."),
            why=False,
            what_if=True,
        ),
        "conflicts-with": Reserved(
            N_(
                "The source and the target contradict each other, and the contradiction is not "
                "resolved. The relationship applies in both directions."
            ),
            why=False,
            what_if=True,
            both_directions=True,
            contradicts=True,
        ),
        "supersedes": Reserved(
            N_("The source takes the place of the target. The target is replaced from then on."),
            why=False,
            what_if=False,
            replaces=True,
            document_target=True,
        ),
        "quotes": Reserved(
            N_("The source reproduces a passage from the target word for word."),
            why=True,
            what_if=True,
        ),
        "supports": Reserved(
            N_("The source is an argument for the statement in the target."),
            why=False,
            what_if=True,
            parts=True,
        ),
        "opposes": Reserved(
            N_(
                "The source is an argument against the statement in the target. Both can hold at "
                "the same time."
            ),
            why=False,
            what_if=True,
            parts=True,
        ),
    }
)


def reserved_keys(*, to_source: bool) -> list[str]:
    """The keys of the reserved relations that what-if follows with to_source, otherwise why, in
    the order of the table."""
    return [k for k, r in RESERVED.items() if (r.what_if if to_source else r.why)]


@dataclass(frozen=True)
class ReservedBlockType:
    """A reserved block type: the label that understander gives it in the language of the project
    unless the project sets label, and its meaning."""

    label: str
    meaning: str


# Label and meaning of each reserved block type. The labels belong to the core like the keys, so
# they stand here as well.
RESERVED_BLOCK_TYPES = MappingProxyType(
    {
        "decision": ReservedBlockType(N_("Decision"), N_("A decision that has been made.")),
        "rationale": ReservedBlockType(
            N_("Rationale"),
            N_(
                "A reason for or against a statement. This includes the reason for a decision, a "
                "proposal or a claim, a purpose and an objection."
            ),
        ),
        "proposal": ReservedBlockType(
            N_("Proposal"),
            N_("A decision that someone recommends and that has not been made yet."),
        ),
        "claim": ReservedBlockType(N_("Claim"), N_("A statement that needs evidence.")),
        "assumption": ReservedBlockType(
            N_("Assumption"), N_("A statement that is taken as valid without evidence.")
        ),
        # Translators: label of the reserved block type for a passage taken from a source
        "quote": ReservedBlockType(N_("Quote"), N_("A passage taken word for word from a source.")),
        "definition": ReservedBlockType(
            N_("Definition"), N_("Sets what a term means in the project.")
        ),
        "question": ReservedBlockType(
            N_("Question"), N_("A question that the text asks, open or answered.")
        ),
        "out-of-scope": ReservedBlockType(
            N_("Out of scope"),
            N_(
                "A matter that explicitly does not belong to a named subject. The subject can be "
                "a document, a process, a project or a service."
            ),
        ),
        "statement": ReservedBlockType(
            N_("Statement"), N_("A statement that another text can rely on.")
        ),
    }
)


@dataclass(frozen=True)
class Neighbor:
    """A block type next to a reserved block type, with what tells the two apart."""

    block_types: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class Wording:
    """The wording that fits a reserved block type and the wording that contradicts it, a
    description, the neighbours and examples. understander does not check wording."""

    fits: str
    contradicts: str
    text: str
    neighbors: tuple[Neighbor, ...]
    examples: tuple[str, ...]


@dataclass(frozen=True)
class WordingRule:
    """The rule for all reserved block types, the words and the notes."""

    rule: str
    words: str
    notes: tuple[str, ...]


# The texts for explain KEY and explain --json. They name reserved block types and
# relations, so they stand here.
WORDING_RULE = WordingRule(
    rule=N_(
        "The block type of a block does not contradict its wording. Each reserved block type fits "
        "certain forms of wording and contradicts others. A block type that the wording "
        "contradicts does not fit, even if the content would allow another reading. A question is "
        "no claim, and a claim does not stand as a question. If several block types fit a "
        "sentence, the writer chooses."
    ),
    words=N_(
        'A word under "fits" or "contradicts" shows the block type only if it expresses what '
        "the block itself is. The same words can also describe the content of the sentence."
    ),
    notes=(
        N_(
            '"must" and "may" show a decision when the text itself sets something. If the '
            "sentence renders what a law, a standard, a contract or another source allows or "
            'requires, it fits a claim. "In built-up areas, vehicles may drive at most 50 km/h." '
            "renders the road traffic regulations in a driving school script."
        ),
        N_(
            '"recommended" or "assumption" can be the subject of the sentence. "The data '
            "sheet gives 5 °C only as the lower limit and not as the recommended working "
            'temperature." is a claim about the data sheet. In "The acknowledgement of receipt '
            'from the bank is no acceptance of the loan application." the word "acceptance" '
            "names a step and no status."
        ),
        N_(
            "Quotation marks make a block a quote only if it contains nothing but wording from "
            "elsewhere. A short partial quote in a sentence in one's own words contradicts no "
            "block type. \"The basic rule is subject to the proviso 'unless information to the "
            "contrary is available'.\" is a claim."
        ),
    ),
)

RESERVED_WORDING = MappingProxyType(
    {
        "decision": Wording(
            fits=N_(
                "statement with which the text itself sets what applies or is done, such as with "
                '"must", "may only", "applies", "amounts to", "we use"; "is to be …"; '
                '"is postponed"'
            ),
            contradicts=N_(
                'question; "recommends", "proposes", "should"; "assumption"; "it is '
                'open", "remains open", "not yet decided"; block that consists only of '
                "wording from elsewhere"
            ),
            text=N_(
                "A statement with which the text itself sets what applies, what is done or what "
                "something is to be like. Who decided and when may stand in the block. A "
                'postponement is a decision too: "The decision on the conservatory is postponed '
                'until spring." So is a task, that is the decision that something is done: "The '
                'construction drawing is to be updated by Friday." A team that tracks tasks on '
                "their own sets up a block type of its own for them."
            ),
            neighbors=(
                Neighbor(
                    ("claim",),
                    N_("The same statement can express a decision or a fact. The writer chooses."),
                ),
                Neighbor(
                    ("proposal",),
                    N_(
                        '"recommends", "proposes" and "should" show that nothing has been '
                        "set yet. Such a sentence is no decision."
                    ),
                ),
                Neighbor(
                    ("definition", "out-of-scope"),
                    N_(
                        "They set something too. The writer chooses the block type that matches "
                        'the purpose of the sentence most closely. "We do not build a basement." '
                        'sets the construction. "The basement is not the subject of this offer." '
                        "delimits the document."
                    ),
                ),
            ),
            examples=(
                N_('"The party takes place on 12 June in the community hall."'),
                N_('"The outer wall is rendered with lime plaster."'),
                N_('"The stairwell is cleaned every Saturday."'),
            ),
        ),
        "rationale": Wording(
            fits=N_(
                'sentence that gives a reason for or against a statement, such as "Reason for X: '
                '…", "Purpose of X: …", "Objection to X: …", "because", "so that", "in '
                'order to"'
            ),
            contradicts=N_("question"),
            text=N_(
                'The block names what it refers to and the reason. Forms: "Reason for X: …", '
                '"Purpose of X: …", "Objection to X: …". A clause with "because", "so '
                'that" or "in order to" in another sentence is a rationale too. It gets a block '
                "type of its own only when the sentence is split."
            ),
            neighbors=(
                Neighbor(
                    ("claim",),
                    N_(
                        'A rationale can claim a fact. "Reason for the community hall: It is the '
                        'only room in the village with space for 120 guests." The writer chooses '
                        "`rationale` or `claim`."
                    ),
                ),
            ),
            examples=(
                N_(
                    '"Reason for the lime plaster: It absorbs moisture from the room air and '
                    'releases it again."'
                ),
                N_('"Purpose of the canopy: Visitors stand in the dry at the front door."'),
                N_(
                    "\"Objection to the structural engineer's proposal: A glued laminated timber "
                    'beam needs more depth than a steel beam for a span of 9 metres."'
                ),
            ),
        ),
        "proposal": Wording(
            fits=N_('"recommends", "proposes", "should", with the person or body that proposes'),
            contradicts=N_("statement that presents something as set; question"),
            text=N_(
                '"recommends", "proposes", "should". Who proposes stands in the sentence. '
                '"Could" describes a possibility and is no proposal on its own.'
            ),
            neighbors=(
                Neighbor(
                    ("decision",),
                    N_(
                        "A proposal becomes a decision only through a resolution. The resolution "
                        "is a statement of its own."
                    ),
                ),
            ),
            examples=(
                N_(
                    '"The family doctor recommends measuring blood pressure morning and evening '
                    'for two weeks."'
                ),
                N_(
                    '"The structural engineer proposes making the beam from glued laminated '
                    'timber."'
                ),
                N_(
                    'The sentence "The family doctor recommends the measurement because the '
                    'readings in the practice vary." holds a proposal and a rationale.'
                ),
            ),
        ),
        "claim": Wording(
            fits=N_(
                "statement about how something is, was or behaves; rendering of what a law, a "
                "standard or another source allows or requires"
            ),
            contradicts=N_(
                'question; "assumption"; "recommends", "proposes"; "it is open", "remains '
                'open", "not yet decided"; block that consists only of wording from elsewhere'
            ),
            text=N_(
                "A statement about how something is, was or behaves. The subject can be anything: "
                "a material, a historical event, the behaviour of people, a technical system. If "
                'the sentence names a source, such as "according to the expert report", the '
                "naming stays in the block. In the graph it is no evidence yet. A claim without "
                "evidence stays a claim. If a sentence renders what a law, a standard, a contract "
                "or another source allows or requires, it is a claim about this source, also with "
                '"may" or "must". An observation is a claim with evidence of its own.'
            ),
            neighbors=(
                Neighbor(
                    ("assumption",),
                    N_(
                        'If the sentence is marked as an assumption, it is no claim. "Probably" '
                        "expresses uncertainty and fits both block types. The writer chooses."
                    ),
                ),
                Neighbor(
                    ("decision",),
                    N_("The same statement can express a decision or a fact. The writer chooses."),
                ),
                Neighbor(
                    ("quote",),
                    N_(
                        "A claim stands in one's own words, a quote word for word. A short partial "
                        "quote in quotation marks stays part of the claim."
                    ),
                ),
            ),
            examples=(
                N_(
                    '"Structural steel of grade S235 has a minimum yield strength of 235 newtons '
                    'per square millimetre."'
                ),
                N_('"The bridge was opened in 1932."'),
                N_('"Most visitors come at the weekend."'),
                N_('"The server answers after 80 milliseconds on average."'),
                N_(
                    '"Under the road traffic regulations, vehicles may drive at most 50 km/h in '
                    'built-up areas."'
                ),
                N_('"On 3 May, there was water in the drum after the wash cycle."'),
            ),
        ),
        "assumption": Wording(
            fits=N_(
                '"Assumption: …", "we assume", "we proceed on the basis that", "for '
                'planning, the assumption is"'
            ),
            contradicts=N_("question; text that names evidence for the statement"),
            text=N_(
                "The text marks the statement as a basis that is to apply without evidence, such "
                'as with "Assumption: …", "We assume that …" or "For planning, we proceed on '
                'the basis of …". Without such a marking, the sentence fits a claim. If an '
                "unproven claim is to count as an assumption, the writer changes the text. The "
                "block type alone does not change the status."
            ),
            neighbors=(
                Neighbor(
                    ("claim",),
                    N_(
                        '"Probably 120 guests will come." is an uncertain estimate. "For '
                        'planning, we assume 120 guests." sets a basis.'
                    ),
                ),
            ),
            examples=(
                N_('"We assume that the water pipes in the old building are made of copper."'),
                N_('"Assumption: At most 120 guests come to the party."'),
            ),
        ),
        "quote": Wording(
            fits=N_(
                "wording from elsewhere in quotation marks or as a block quote, only this wording "
                "in the block"
            ),
            contradicts=N_("one's own words; introduction or comment in the same block"),
            text=N_(
                "The block contains only the wording taken over, in quotation marks or as a block "
                'quote. Omissions are marked with "[…]". An introduction such as "The study '
                "writes on page 25:\" or a comment is a statement of its own in one's own words "
                "and stands in a block of its own. A short partial quote in a sentence in one's "
                "own words does not make the block a quote. The block has the block type of its "
                "own statement."
            ),
            neighbors=(
                Neighbor(
                    ("decision", "definition"),
                    N_(
                        "If a block renders wording from elsewhere, it is a quote at this place, "
                        "even if the quoted text is a decision or a definition. The block type of "
                        "the original belongs to the place in the source."
                    ),
                ),
            ),
            examples=(
                N_(
                    'Minutes set: "The move takes place on 1 March." A moving plan renders this '
                    "sentence word for word as a block of its own and points with `quotes` to the "
                    "place in the minutes. In the minutes the sentence is a decision, in the "
                    "moving plan a quote."
                ),
            ),
        ),
        "definition": Wording(
            fits=N_(
                'sentence that says what a term denotes, such as "X counts as …", "X denotes '
                '…"; glossary entry of the form "**X** — …" or "X: …"'
            ),
            contradicts=N_('question; "X should be called"'),
            text=N_(
                "The term stands in the sentence, and the sentence says what it denotes, such as "
                'with "X counts as …", "X denotes …" or "By X we mean …". In a glossary the '
                'term often stands before the explanation, such as "**Old building** — '
                'residential building built before 1950." This is a definition too. Several '
                "sentences form one definition if only together they set the meaning. A definition "
                'can also describe how a process runs or how an object behaves. "**Dunning run** '
                "— The process with which open invoices are dunned. It starts 14 days after the "
                "due date and ends with the payment or with the handover to a debt collection "
                'agency." is one block.'
            ),
            neighbors=(
                Neighbor(
                    ("decision",),
                    N_(
                        "A definition sets something too. The writer chooses the block type that "
                        "matches the purpose of the sentence most closely."
                    ),
                ),
                Neighbor(
                    ("claim",),
                    N_(
                        '"An old building usually has thin outer walls." says something about '
                        "old buildings and fits a claim."
                    ),
                ),
            ),
            examples=(
                N_(
                    '"In this expert report, an old building is any residential building built '
                    'before 1950."'
                ),
            ),
        ),
        "question": Wording(
            fits=N_(
                'question; "it is open whether …"; "remains open"; "it has not yet been decided …"'
            ),
            contradicts=N_("statement that contains no question"),
            text=N_(
                "A sentence with a question mark or a sentence that says explicitly that something "
                'is open, such as "It is open whether …" or "It has not yet been decided …". A '
                "block contains one question, because each question is answered on its own. "
                'Whether a question is open or answered stands in the wording, such as "It is '
                'open …" or "Initial question, settled on 3 May: …". An answer does not change '
                "the block type. A postponed question stays open. The sentence that postpones it "
                "is a decision and stands in a block of its own."
            ),
            neighbors=(
                Neighbor(
                    ("claim",),
                    N_(
                        "A claim is not worded as a question and does not have the block type "
                        "`question`."
                    ),
                ),
                Neighbor(
                    ("proposal",),
                    N_(
                        '"Should the party take place in the garden?" is a question, "The host '
                        'proposes the garden." a proposal.'
                    ),
                ),
            ),
            examples=(
                N_('"Should the party take place in the garden if the weather allows?"'),
                N_('"It is open whether the ceiling on the ground floor carries the new bathtub."'),
                N_(
                    '"Initial question, settled on 3 May: Does the ceiling on the ground floor '
                    'carry the new bathtub?"'
                ),
            ),
        ),
        "out-of-scope": Wording(
            fits=N_(
                '"does not belong to", "is not part of", "is not the subject of", "does not '
                'cover", "is excluded"'
            ),
            contradicts=N_("question"),
            text=N_(
                '"does not belong to", "is not part of", "is not the subject of", "does not '
                'cover", "does not deal with", "is excluded". The block names the subject '
                "that it delimits against."
            ),
            neighbors=(
                Neighbor(
                    ("decision",),
                    N_(
                        '"We do not build a basement." sets the construction. "The basement is '
                        'not the subject of this offer." delimits the document.'
                    ),
                ),
            ),
            examples=(
                N_('"The electrical installation is not the subject of this offer."'),
                N_('"The disposal of the rubble is not part of the demolition."'),
            ),
        ),
        "statement": Wording(
            fits=N_("any statement"),
            contradicts=N_(
                'question; "recommends", "proposes"; "it is open", "remains open", "not '
                'yet decided"'
            ),
            text=N_(
                "The block type fits any statement. The writer chooses it when no other block type "
                "fits or when they decide on none of them. It does not apply to a question, a "
                "proposal or a sentence that lists something as open."
            ),
            neighbors=(),
            examples=(
                N_(
                    '"The aim of the conversion is a ground floor that can be reached without '
                    'steps." The writer can also give the same sentence the block type `decision` '
                    "if the aim has been resolved."
                ),
            ),
        ),
    }
)

# The first sentences of the paragraph about block types in explain, also in the scaffold of join.
# They name reserved block types, so they stand here.
BLOCK_TYPE_EXPLANATION = N_(
    "A block type states how the writer means a block. A block is, for example, a paragraph, a "
    'list item or a table. The sentence "The meeting takes place on Mondays." can be a decision '
    "that has been made, a proposal that has not been decided yet, or an assumption that is taken "
    "as valid without evidence. The wording does not show which of these is meant, so the writer "
    "puts a block ID at the end of the block, for a table on a line of its own after it."
)
# Keys that a project does not set at a reserved relation, because understander sets them
RESERVED_SET_KEYS = ("meaning", "both_directions")
DEFAULT_TYPE_COLOR = "#ffffff"
DEFAULT_RELATION_COLOR = "#555555"
# Colour in visualize: # and 3 or 6 hex digits, read alike by Mermaid and Graphviz
COLOR_RE = re.compile(r"#(?:[0-9A-Fa-f]{3}){1,2}")


def u(name: str) -> ox.NamedNode:
    """Class or property in the understander namespace."""
    return ox.NamedNode(U + name)


def integer(n: int) -> ox.Literal:
    return ox.Literal(str(n), datatype=ox.NamedNode(XSD + "integer"))


class OutsideError(Exception):
    """A file that understander reads lies outside the project folder."""


def check_inside(project: Path, path: Path, file: str) -> None:
    """Raise OutsideError if path lies outside the project folder. file names it in the message."""
    if not inside_project(project, path):
        message = _("{file} leads to {path}, outside the project folder.")
        raise OutsideError(message.format(file=file, path=os.path.realpath(path)))


class ConfigError(Exception):
    """The configuration is invalid. Each message names the relation, type or block type, file
    the file with the errors."""

    def __init__(self, messages: list[str], file: str = CONFIG_FILE) -> None:
        super().__init__("\n".join(messages))
        self.messages = messages
        self.file = file


def prefix_format(prefix: str) -> bool:
    """True for a prefix that starts with a letter and has only letters and digits, with a hyphen
    only between two of them. Letters count by Unicode. In lowercase, the prefix is the name of the
    type file in the skill, so it holds no / and no character that Windows rejects."""
    text = prefix.replace("-", "")
    return (
        prefix[:1].isalpha()
        and all(prefix.split("-"))
        and all(c.isalpha() or c in DIGITS for c in text)
    )


def folder_name(path: str | None) -> str:
    """A folder of document types in a message: its path, the project folder as .."""
    return path or "."


def norm(text: str) -> str:
    """Comparison form of field names, ignoring case and repeated whitespace."""
    return " ".join(text.split()).casefold()


@dataclass(frozen=True)
class DocumentType:
    key: str
    label: str
    # None: the type has no folder in the project, only in the import mode
    path: str | None
    description: str | None
    prefix: str | None
    color: str
    id_required: bool
    # Metadata that each document of the type has in its front matter
    required_metadata: tuple[str, ...] = ()

    def requires(self, key: str) -> bool:
        """Each document of the type has this metadata key; id also with id_required."""
        return key in self.required_metadata or (key == "id" and self.id_required)


@dataclass(frozen=True)
class BlockType:
    key: str
    abbreviation: str
    label: str
    # At a reserved block type the meaning from understander
    description: str | None
    reserved: bool = False


@dataclass(frozen=True)
class Allowed:
    """Allowed combination of source and target of a relation."""

    from_types: tuple[str, ...]
    to_types: tuple[str, ...]
    from_block: str | None
    to_block: str | None
    # Most relationships that fulfil this combination from one source or to one target
    max_outgoing: int | None = None
    max_incoming: int | None = None
    # Each document of the types under from needs a relationship that fulfils this combination
    required: bool = False


@dataclass(frozen=True)
class Value:
    """Allowed value under owners, namespaces or tags."""

    key: str
    label: str | None
    description: str | None
    # Only under namespaces: key under owners
    owner: str | None = None


@dataclass(frozen=True)
class Relation:
    key: str
    field: str
    iri: str
    meaning: str
    color: str
    # A reserved relation of the core; why, what_if and replaces follow from it
    reserved: bool
    both_directions: bool
    write_once: bool
    acyclic: bool
    max_incoming: int | None
    max_outgoing: int | None
    allowed: tuple[Allowed, ...]
    required: tuple[str, ...]
    incompatible: tuple[str, ...]
    # Source and target of each relationship have the same document type
    same_type: bool = False

    @property
    def why(self) -> bool:
        """why follows the relation."""
        return self.reserved and RESERVED[self.key].why

    @property
    def what_if(self) -> bool:
        """what-if follows the relation backwards."""
        return self.reserved and RESERVED[self.key].what_if

    @property
    def replaces(self) -> bool:
        """The target of a relationship is replaced."""
        return self.reserved and RESERVED[self.key].replaces

    @property
    def document_target(self) -> bool:
        """The target of each relationship is a whole document."""
        return self.reserved and RESERVED[self.key].document_target

    @property
    def parts(self) -> bool:
        """Source and target of each relationship are parts."""
        return self.reserved and RESERVED[self.key].parts


@dataclass
class Config:
    base: str
    vocabulary: str
    document_types: dict[str, DocumentType]
    block_types: dict[str, BlockType]
    relations: dict[str, Relation]
    language: str = i18n.DEFAULT_LANGUAGE
    max_file_size_mib: int = DEFAULT_MAX_FILE_SIZE_MIB
    # File under import.ontology relative to the project folder, None without import
    ontology_file: str | None = None
    # Allowed values; None if the section is not in understander.yml
    owners: dict[str, Value] | None = None
    namespaces: dict[str, Value] | None = None
    tags: dict[str, Value] | None = None
    # Warnings switched on under warnings, each once
    warnings: tuple[str, ...] = ()
    # Checksums of the exact source bytes used to build this configuration.
    source_hashes: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    _by_field: dict[str, Relation] = field(init=False, repr=False)
    _by_abbreviation: dict[str, BlockType] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._by_field = {norm(r.field): r for r in self.relations.values()}
        self._by_abbreviation = {p.abbreviation: p for p in self.block_types.values()}

    @property
    def ontology_source(self) -> str:
        """File with the types and relations, for messages: the imported file or
        understander.yml."""
        return self.ontology_file or CONFIG_FILE

    def type_iri(self, key: str) -> ox.NamedNode:
        return ox.NamedNode(self.vocabulary + key)

    def relation_by_field(self, name: str) -> Relation | None:
        """Relation for a field name in a document. The key only counts where it is the field."""
        return self._by_field.get(norm(name))

    def block_type_of(self, block_id: str) -> tuple[BlockType | None, str]:
        """Block type of a block from its ID. Returns the block type or a message."""
        abbreviation, hyphen, rest = block_id.lower().partition("-")
        known = ", ".join(sorted(self._by_abbreviation)) or _("none")
        if not hyphen or not rest:
            message = _(
                "The block ID ^{block_id} names no block type. It starts with the abbreviation "
                "of a block type and a hyphen. Declared are: {known}."
            )
            return None, message.format(block_id=block_id, known=known)
        part = self._by_abbreviation.get(abbreviation)
        if part is None:
            message = _(
                "The block ID ^{block_id} starts with '{abbreviation}'. This abbreviation is "
                "not declared in the configuration. Declared are: {known}."
            )
            return None, message.format(block_id=block_id, abbreviation=abbreviation, known=known)
        return part, ""

    def document_types_of(self, rel_path: str) -> list[str]:
        """Document types with the longest path that contains the file, by key. An empty path
        contains every file of the project. Several types share the folder, and the file names
        its type with type."""
        hits = [
            d
            for d in self.document_types.values()
            if d.path is not None and (not d.path or rel_path.startswith(d.path + "/"))
        ]
        longest = max((len(d.path or "") for d in hits), default=0)
        return sorted((d.key for d in hits if len(d.path or "") == longest), key=str.casefold)

    def shared_folders(self) -> dict[str, list[str]]:
        """Folders that several document types have as path, by path, each with the keys of its
        types."""
        folders: dict[str, list[str]] = {}
        for d in self.document_types.values():
            if d.path is not None:
                folders.setdefault(d.path, []).append(d.key)
        return {
            path: sorted(keys, key=str.casefold)
            for path, keys in sorted(folders.items())
            if len(keys) > 1
        }

    def read_paths(self) -> list[str]:
        """Paths of all document types that have one, sorted and without a trailing slash."""
        return sorted({t.path for t in self.document_types.values() if t.path is not None})

    def unused_block_types(self) -> list[str]:
        """Reserved block types that understander.yml does not list."""
        return [key for key in RESERVED_BLOCK_TYPES if key not in self.block_types]

    def taken_block_types(self) -> list[str]:
        """Unused reserved block types whose key a document type has: a key names either a
        document type or a block type, so the document type is renamed first."""
        return [key for key in self.unused_block_types() if key in self.document_types]

    def unused_relations(self) -> list[str]:
        """Reserved relations that understander.yml does not list."""
        return [key for key in RESERVED if key not in self.relations]

    def label(self, key: str) -> str:
        """Label of a type or block type, or the key if it is unknown."""
        for table in (self.document_types, self.block_types):
            if key in table:
                return table[key].label
        return key

    def quads(self) -> list[ox.Quad]:
        """Types, block types and relations as triples of the graph."""
        out: list[ox.Quad] = []
        tables: list[tuple[str, dict[str, Any]]] = [
            ("DocumentType", self.document_types),
            ("BlockType", self.block_types),
        ]
        for kind, table in tables:
            for key, entry in table.items():
                node = self.type_iri(key)
                out.append(ox.Quad(node, RDF_TYPE, u(kind)))
                out.append(ox.Quad(node, RDFS_LABEL, ox.Literal(entry.label)))
                if isinstance(entry, BlockType):
                    out.append(ox.Quad(node, u("abbreviation"), ox.Literal(entry.abbreviation)))
        for r in self.relations.values():
            node = ox.NamedNode(r.iri)
            out.append(ox.Quad(node, RDF_TYPE, u("Relation")))
            out.append(ox.Quad(node, RDFS_LABEL, ox.Literal(r.field)))
            out.append(ox.Quad(node, u("meaning"), ox.Literal(r.meaning)))
        return out


def load(project: Path) -> Config:
    """Read understander.yml from the project folder and validate it.

    Raises FileNotFoundError if the file is missing and ConfigError with all
    errors found if it is invalid. Raises OutsideError if it leads outside the project folder.
    """
    check_inside(project, project / CONFIG_FILE, CONFIG_FILE)
    raw = (project / CONFIG_FILE).read_bytes()
    config = parse(_yaml(raw, CONFIG_FILE), project)
    config.source_hashes[CONFIG_FILE] = hashlib.sha256(raw).hexdigest()
    return config


def _yaml(raw: bytes, file: str) -> object:
    """Content of a YAML file in NFC. Raises ConfigError for file if it cannot be read."""
    try:
        # Keys and values are compared in NFC
        text = unicodedata.normalize("NFC", raw.decode("utf-8-sig"))
    except UnicodeDecodeError as e:
        line = raw[: e.start].count(b"\n") + 1
        message = _(
            "{file} is not saved as UTF-8. The first invalid byte is in line {line}."
        ).format(file=file, line=line)
        raise ConfigError([message], file) from e
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError, OverflowError) as e:
        message = _("{file} is not valid YAML: {error}").format(file=file, error=e)
        raise ConfigError([message], file) from e
    except RecursionError:
        # PyYAML builds nested lists and mappings recursively
        message = _("{file} is nested too deeply.").format(file=file)
        raise ConfigError([message], file) from None
    messages = _keys_not_text(text)
    if messages:
        raise ConfigError(messages, file)
    return data


TEXT_TAG = "tag:yaml.org,2002:str"
MERGE_TAG = "tag:yaml.org,2002:merge"


def _keys_not_text(text: str) -> list[str]:
    """A message for each key that YAML reads as another type than text, such as .inf as a number.

    Every key of the configuration is a name. safe_load gives such a key as a number, date, truth
    value or None, and str() would give another text than the file, such as inf for .inf. The
    nodes of SafeLoader keep the key as it stands in the file and its line. Each node is visited
    once, also where aliases repeat it. safe_load has read the text before, so it is valid YAML.
    """
    loader = yaml.SafeLoader(text)
    try:
        root = loader.get_single_node()
    finally:
        loader.dispose()
    found: list[tuple[int, str]] = []
    seen: set[int] = set()
    nodes = [] if root is None else [root]
    while nodes:
        node = nodes.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            nodes.extend(node.value)
        elif isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                if key.tag not in {TEXT_TAG, MERGE_TAG}:
                    found.append((key.start_mark.line + 1, key.value))
                nodes.append(value)
    message = _("Line {line}: YAML does not read the key {key} as text. Put the key in quotes.")
    return [message.format(line=line, key=key) for line, key in sorted(found)]


def parse(data: object, project: Path | None = None) -> Config:
    """Validate the loaded configuration data and build a Config from it.

    project is the folder that import.ontology is relative to, by default the current folder.
    """
    return _Parser(project or Path()).parse(data)


class _Parser:
    """Collects all errors of a configuration instead of stopping at the first."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.source_hashes: dict[str, str] = {}
        self.errors: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    # Values

    def mapping(self, value: object, where: str) -> dict[str, Any]:
        """The mapping of value. Its keys are text, _yaml rejects a file with other keys."""
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.error(_("{where}: expected a mapping of keys to values.").format(where=where))
            return {}
        return value

    def text(self, entry: dict[str, Any], key: str, where: str, *, required: bool) -> str | None:
        value = entry.get(key)
        if value is None:
            if required:
                self.error(_("{where}: '{key}' is missing.").format(where=where, key=key))
            return None
        if not isinstance(value, str):
            message = _("{where}: '{key}' must be text, is {value!r}.")
            self.error(message.format(where=where, key=key, value=value))
            return None
        if required and not value.strip():
            self.error(_("{where}: '{key}' is empty.").format(where=where, key=key))
            return None
        return value

    def color(self, entry: dict[str, Any], where: str, default: str) -> str:
        value = self.text(entry, "color", where, required=False)
        if value is None:
            return default
        if not COLOR_RE.fullmatch(value):
            message = _(
                "{where}: 'color' must be # and 3 or 6 hex digits, such as #fff2cc, is {value!r}."
            )
            self.error(message.format(where=where, value=value))
            return default
        return value

    def flag(self, entry: dict[str, Any], key: str, where: str) -> bool:
        value = entry.get(key)
        if value is None:
            return False
        if not isinstance(value, bool):
            message = _("{where}: '{key}' must be true or false, is {value!r}.")
            self.error(message.format(where=where, key=key, value=value))
            return False
        return value

    def text_list(self, value: object, where: str) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            self.error(_("{where}: expected a list of text values.").format(where=where))
            return []
        return value

    def iri(self, entry: dict[str, Any], key: str) -> str:
        value = self.text(entry, key, "iri", required=True)
        if value is None:
            return ""
        try:
            ox.NamedNode(value)
        except ValueError as e:
            self.error(_("iri: '{key}' is not a valid IRI: {error}.").format(key=key, error=e))
            return ""
        return value

    def known_keys(self, entry: dict[str, Any], known: frozenset[str], where: str) -> None:
        unknown = sorted(set(entry) - known)
        if unknown:
            message = ngettext(
                "{where}: unknown key {keys}.", "{where}: unknown keys {keys}.", len(unknown)
            )
            self.error(message.format(where=where, keys=", ".join(unknown)))

    def key_format(self, key: str, where: str) -> None:
        if not KEY_RE.fullmatch(key):
            message = _("{where}: A key consists of lowercase letters, digits and hyphens.")
            self.error(message.format(where=where))

    # Sections

    def parse(self, data: object) -> Config:
        root = self.mapping(data, CONFIG_FILE)
        self.known_keys(root, TOP_KEYS, CONFIG_FILE)
        iri = self.mapping(root.get("iri"), "iri")
        self.known_keys(iri, IRI_KEYS, "iri")
        base = self.iri(iri, "base")
        if base and (not base.endswith("/") or "?" in base or "#" in base):
            # A query reads <ID> relative to BASE, and IDs are appended to base
            message = _("iri: 'base' must end with / and must not contain ? or #. It is '{value}'.")
            self.error(message.format(value=base))
        language = self.language(root)
        max_file_size_mib = self.max_file_size_mib(root)
        imports = self.mapping(root.get("import"), "import")
        self.known_keys(imports, IMPORT_KEYS, "import")
        self.import_path(imports, "commands")
        if imports.get("ontology") is None:
            if "paths" in root:
                self.error(_("paths requires import.ontology."))
            ontology_file = None
            vocabulary, document_types, block_types, relations = self.ontology(root, iri)
        else:
            present = ["iri.vocabulary"] if "vocabulary" in iri else []
            present += [k for k in ("document_types", "block_types", "relations") if k in root]
            for key in present:
                message = _("{key} cannot stand together with import.ontology.")
                self.error(message.format(key=key))
            ontology_file = self.import_path(imports, "ontology")
            folders = self.folders(root.get("paths"))
            if self.errors or ontology_file is None:
                raise ConfigError(self.errors)
            vocabulary, document_types, block_types, relations = self.imported(ontology_file)
            for key in folders.keys() - document_types.keys():
                message = _("paths: '{key}' is not a document type in {file}.")
                self.error(message.format(key=key, file=ontology_file))
            document_types = {k: replace(t, path=folders.get(k)) for k, t in document_types.items()}
        owners, namespaces, tags = (self.values(root, key) for key in VALUE_SECTIONS)
        for namespace in (namespaces or {}).values():
            if owners is not None and namespace.owner is not None and namespace.owner not in owners:
                message = _(
                    "namespaces: '{key}' names the owner '{owner}', which is not under owners."
                )
                self.error(message.format(key=namespace.key, owner=namespace.owner))
        warnings = self.warnings(root.get("warnings"))
        if self.errors:
            raise ConfigError(self.errors)
        return Config(
            base=base,
            vocabulary=vocabulary,
            document_types=document_types,
            block_types=block_types,
            relations=relations,
            language=language,
            max_file_size_mib=max_file_size_mib,
            ontology_file=ontology_file,
            source_hashes=self.source_hashes,
            owners=owners,
            namespaces=namespaces,
            tags=tags,
            warnings=warnings,
        )

    def warnings(self, value: object) -> tuple[str, ...]:
        """Values under warnings, each once, in the order of the list."""
        names = self.text_list(value, "warnings")
        for name in names:
            if name not in WARNINGS:
                message = _("warnings names '{name}'. Allowed are: {allowed}.")
                self.error(message.format(name=name, allowed=", ".join(WARNINGS)))
        return tuple(dict.fromkeys(n for n in names if n in WARNINGS))

    def values(self, root: dict[str, Any], section: str) -> dict[str, Value] | None:
        """Allowed values of a section. None if understander.yml does not contain the section or
        the section has no entries, then read checks no value. A key without entries
        is an allowed value, as draft: {}."""
        if section not in root:
            return None
        known = NAMESPACE_KEYS if section == "namespaces" else VALUE_KEYS
        out = {}
        for key, raw in self.mapping(root[section], section).items():
            where = f"{section}: '{key}'"
            entry = self.mapping(raw, where)
            self.known_keys(entry, known, where)
            out[key] = Value(
                key,
                self.text(entry, "label", where, required=False),
                self.text(entry, "description", where, required=False),
                self.text(entry, "owner", where, required=False)
                if section == "namespaces"
                else None,
            )
        return out or None

    def ontology(
        self, root: dict[str, Any], iri: dict[str, Any], file: str | None = None
    ) -> tuple[str, dict[str, DocumentType], dict[str, BlockType], dict[str, Relation]]:
        """Vocabulary, document types, block types and relations. file names the imported file,
        whose document types have no path."""
        vocabulary = self.iri(iri, "vocabulary")
        document_types = self.document_types(root.get("document_types"), file)
        block_types = self.block_types(root.get("block_types"))
        # Both stand in the graph as the vocabulary and the key, so a query or rule for the
        # document type would also find each block of the block type
        for key in sorted(document_types.keys() & block_types.keys()):
            message = _(
                "Document type '{key}': The block type '{key}' has the same key. Rename one of "
                "them, so that queries and rules can tell documents from blocks."
            )
            self.error(message.format(key=key))
        relations = self.relations(
            root.get("relations"), vocabulary, set(document_types), set(block_types)
        )
        return vocabulary, document_types, block_types, relations

    def import_path(self, imports: dict[str, Any], key: str) -> str | None:
        """Path under import, normalized like path, or None if it is not set."""
        value = self.text(imports, key, "import", required=False)
        if value is None:
            return None
        normalized = normalize_path(value)
        if normalized is None:
            message = _(
                "{where}: path '{path}' must be relative to the project folder and "
                "must not contain '..'."
            )
            self.error(message.format(where=f"import.{key}", path=value))
        return normalized

    def imported(
        self, file: str
    ) -> tuple[str, dict[str, DocumentType], dict[str, BlockType], dict[str, Relation]]:
        """The ontology from the file under import.ontology. Raises ConfigError for an error in
        the file, for a missing file and for a file outside the project folder."""
        where = "import.ontology"
        path = self.project / file
        if not inside_project(self.project, path):
            message = _("{where}: {file} leads to {path}, outside the project folder.")
            raise ConfigError([message.format(where=where, file=file, path=os.path.realpath(path))])
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            message = _("{where}: The file {file} does not exist.")
            raise ConfigError([message.format(where=where, file=file)]) from None
        except OSError as e:
            message = _("{where}: {file} cannot be read: {error}")
            raise ConfigError([message.format(where=where, file=file, error=e)]) from None
        self.source_hashes[file] = hashlib.sha256(raw).hexdigest()
        parser = _Parser(self.project)
        root = parser.mapping(_yaml(raw, file), file)
        parser.known_keys(root, ONTOLOGY_FILE_KEYS, file)
        iri = parser.mapping(root.get("iri"), "iri")
        parser.known_keys(iri, frozenset({"vocabulary"}), "iri")
        ontology = parser.ontology(root, iri, file)
        if parser.errors:
            raise ConfigError(parser.errors, file)
        return ontology

    def folders(self, value: object) -> dict[str, str]:
        """Folders of the document types under paths, normalized like path. Whether
        each key is a document type of the ontology shows after the import."""
        folders = {}
        for key, raw in self.mapping(value, "paths").items():
            path = self.text({key: raw}, key, "paths", required=True)
            if path is None:
                continue
            normalized = normalize_path(path)
            if normalized is None:
                message = _(
                    "{where}: path '{path}' must be relative to the project folder and "
                    "must not contain '..'."
                )
                self.error(message.format(where=f"paths.{key}", path=path))
                continue
            folders[key] = normalized
        return folders

    def language(self, root: dict[str, Any]) -> str:
        value = self.text(root, "language", CONFIG_FILE, required=False)
        if value is None:
            return i18n.DEFAULT_LANGUAGE
        supported = i18n.languages()
        if value not in supported:
            message = _(
                "language: {value!r} is not a supported language. Supported are: {languages}."
            )
            self.error(message.format(value=value, languages=", ".join(supported)))
            return i18n.DEFAULT_LANGUAGE
        return value

    def max_file_size_mib(self, root: dict[str, Any]) -> int:
        value = root.get("max_file_size_mib", DEFAULT_MAX_FILE_SIZE_MIB)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            message = _("max_file_size_mib must be an integer of 0 or more, is {value!r}.")
            self.error(message.format(value=value))
            return DEFAULT_MAX_FILE_SIZE_MIB
        return value

    def document_types(self, value: object, file: str | None = None) -> dict[str, DocumentType]:
        """Document types of understander.yml, or of the imported file, whose types have no
        path. Their folders come from paths in understander.yml."""
        out = {}
        for key, raw in self.mapping(value, "document_types").items():
            where = _("Document type '{key}'").format(key=key)
            self.key_format(key, where)
            entry = self.mapping(raw, where)
            self.known_keys(entry, DOCUMENT_TYPE_KEYS, where)
            label = self.text(entry, "label", where, required=True)
            if file is None:
                path = self.text(entry, "path", where, required=True)
            else:
                path = None
                if "path" in entry:
                    message = _("{where}: 'path' stands under paths in {file}.")
                    self.error(message.format(where=where, file=CONFIG_FILE))
            description = self.text(entry, "description", where, required=False)
            prefix = self.text(entry, "prefix", where, required=False)
            if prefix is not None and not prefix_format(prefix):
                message = _(
                    "{where}: prefix '{prefix}' must start with a letter and contain only letters "
                    "and digits, with a hyphen only between two of them."
                )
                self.error(message.format(where=where, prefix=prefix))
            color = self.color(entry, where, DEFAULT_TYPE_COLOR)
            id_required = self.flag(entry, "id_required", where)
            required_metadata = self.required_metadata(entry.get("required_metadata"), where)
            if not label or (file is None and not path):
                continue
            normalized = None if path is None else normalize_path(path)
            if path is not None and normalized is None:
                message = _(
                    "{where}: path '{path}' must be relative to the project folder and "
                    "must not contain '..'."
                )
                self.error(message.format(where=where, path=path))
            # The type stays known with the given path, so that relations naming it give
            # no further messages
            out[key] = DocumentType(
                key,
                label,
                path if normalized is None else normalized,
                description,
                prefix,
                color,
                id_required,
                required_metadata,
            )
        return out

    def required_metadata(self, value: object, where: str) -> tuple[str, ...]:
        """Keys under required_metadata, each once, in the order of the list."""
        names = self.text_list(value, f"{where}, required_metadata")
        for name in names:
            if name not in REQUIRED_METADATA:
                message = _("{where}: required_metadata names '{name}'. Allowed are: {allowed}.")
                allowed = ", ".join(REQUIRED_METADATA)
                self.error(message.format(where=where, name=name, allowed=allowed))
        return tuple(dict.fromkeys(n for n in names if n in REQUIRED_METADATA))

    def block_types(self, value: object) -> dict[str, BlockType]:
        out: dict[str, BlockType] = {}
        seen: dict[str, str] = {}
        for key, raw in self.mapping(value, "block_types").items():
            where = _("Block type '{key}'").format(key=key)
            self.key_format(key, where)
            entry = self.mapping(raw, where)
            self.known_keys(entry, BLOCK_TYPE_KEYS, where)
            reserved = RESERVED_BLOCK_TYPES.get(key)
            # A reserved block type has a label from understander, which label changes. An empty
            # value such as label: counts as a missing one.
            given = entry.get("label") is not None
            label = self.text(entry, "label", where, required=reserved is None or given)
            if label is None and reserved is not None and not given:
                label = _(reserved.label)
            description = self.text(entry, "description", where, required=False)
            if reserved is not None:
                if "description" in entry:
                    message = _(
                        "{where}: description is not allowed at a reserved block type, because "
                        "understander sets its meaning. Remove description."
                    )
                    self.error(message.format(where=where))
                description = _(reserved.meaning)
            abbreviation = self.text(entry, "abbreviation", where, required=True)
            if abbreviation is None:
                continue
            if not ABBREVIATION_RE.fullmatch(abbreviation):
                message = _(
                    "{where}: The abbreviation '{abbreviation}' must consist of lowercase "
                    "letters only."
                )
                self.error(message.format(where=where, abbreviation=abbreviation))
                continue
            if abbreviation in seen:
                message = _(
                    "{where}: The abbreviation '{abbreviation}' is already used by '{other}'."
                )
                self.error(
                    message.format(where=where, abbreviation=abbreviation, other=seen[abbreviation])
                )
                continue
            seen[abbreviation] = key
            if label:
                out[key] = BlockType(key, abbreviation, label, description, reserved is not None)
        return out

    def relations(
        self,
        value: object,
        vocabulary: str,
        types: set[str],
        block_types: set[str],
    ) -> dict[str, Relation]:
        raw_relations = self.mapping(value, "relations")
        fields: dict[str, str] = {}
        out = {}
        for key, raw in raw_relations.items():
            where = _("Relation '{key}'").format(key=key)
            self.key_format(key, where)
            entry = self.mapping(raw, where)
            self.known_keys(entry, RELATION_KEYS, where)
            field_name = self.text(entry, "field", where, required=False) or key
            normalized = norm(field_name)
            if normalized in fields:
                message = _("{where}: The field name '{field}' is already used by '{other}'.")
                self.error(message.format(where=where, field=field_name, other=fields[normalized]))
            elif normalized in METADATA_KEYS:
                message = _(
                    "{where}: The field name '{field}' is a metadata key of the front matter."
                )
                self.error(message.format(where=where, field=field_name))
            fields.setdefault(normalized, key)
            meaning, both_directions = self.meaning_and_directions(key, entry, where)
            write_once = self.flag(entry, "write_once", where)
            acyclic = self.flag(entry, "acyclic", where)
            if both_directions and acyclic:
                message = _(
                    "{where}: acyclic does not apply to a relation that applies in both "
                    "directions. Such a relation always forms a cycle."
                )
                self.error(message.format(where=where))
            if write_once and not both_directions:
                message = _(
                    "{where}: write_once requires a relation that applies in both directions."
                )
                self.error(message.format(where=where))
            out[key] = Relation(
                key=key,
                field=field_name,
                iri=vocabulary + key,
                meaning=meaning,
                color=self.color(entry, where, DEFAULT_RELATION_COLOR),
                reserved=key in RESERVED,
                both_directions=both_directions,
                write_once=write_once,
                acyclic=acyclic,
                max_incoming=self.limit(entry, "max_incoming", where),
                max_outgoing=self.limit(entry, "max_outgoing", where),
                allowed=self.allowed(entry.get("allowed"), where, types, block_types),
                required=tuple(self.required(entry.get("required"), where, types)),
                incompatible=tuple(
                    self.text_list(entry.get("incompatible"), f"{where}, incompatible")
                ),
                same_type=self.flag(entry, "same_type", where),
            )
        for relation in out.values():
            for other in relation.incompatible:
                if other not in raw_relations:
                    message = _(
                        "Relation '{key}': incompatible names the unknown relation '{other}'."
                    )
                    self.error(message.format(key=relation.key, other=other))
        return out

    def meaning_and_directions(
        self, key: str, entry: dict[str, Any], where: str
    ) -> tuple[str, bool]:
        """meaning and both_directions of a relation, from understander if it is reserved."""
        reserved = RESERVED.get(key)
        if reserved is None:
            meaning = self.text(entry, "meaning", where, required=True) or ""
            return meaning, self.flag(entry, "both_directions", where)
        for name in RESERVED_SET_KEYS:
            if name in entry:
                message = _(
                    "{where}: {name} is not allowed at a reserved relation, because understander "
                    "sets it. Remove {name}."
                )
                self.error(message.format(where=where, name=name))
        return _(reserved.meaning), reserved.both_directions

    def limit(self, entry: dict[str, Any], key: str, where: str) -> int | None:
        """max_incoming or max_outgoing, an integer of 0 or more, or None if it is not set."""
        value = entry.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            message = _("{where}: {key} must be an integer of 0 or more, is {value!r}.")
            self.error(message.format(where=where, key=key, value=value))
            return None
        return value

    def allowed(
        self, value: object, where: str, types: set[str], block_types: set[str]
    ) -> tuple[Allowed, ...]:
        if value is None:
            return ()
        if not isinstance(value, list):
            self.error(_("{where}: allowed must be a list of combinations.").format(where=where))
            return ()
        out = []
        for raw in value:
            entry = self.mapping(raw, f"{where}, allowed")
            unknown = sorted(set(entry) - ALLOWED_KEYS)
            if unknown:
                message = ngettext(
                    "{where}: unknown key in allowed: {keys}.",
                    "{where}: unknown keys in allowed: {keys}.",
                    len(unknown),
                )
                self.error(message.format(where=where, keys=", ".join(unknown)))
            from_types = self.text_list(entry.get("from"), f"{where}, allowed, from")
            to_types = self.text_list(entry.get("to"), f"{where}, allowed, to")
            for name in [*from_types, *to_types]:
                if name not in types:
                    message = _("{where}: allowed names the unknown type '{name}'.")
                    self.error(message.format(where=where, name=name))
            parts = []
            for side in ("from_block", "to_block"):
                part = self.text(entry, side, f"{where}, allowed", required=False)
                if part is not None and part not in block_types:
                    message = _("{where}: allowed names the unknown block type '{name}'.")
                    self.error(message.format(where=where, name=part))
                parts.append(part)
            limits = [
                self.limit(entry, k, f"{where}, allowed") for k in ("max_outgoing", "max_incoming")
            ]
            required = self.flag(entry, "required", f"{where}, allowed")
            if required and not from_types:
                message = _(
                    "{where}: a combination with required: true needs from. It names the types "
                    "whose documents need the relationship."
                )
                self.error(message.format(where=where))
            out.append(
                Allowed(
                    tuple(from_types),
                    tuple(to_types),
                    parts[0],
                    parts[1],
                    *limits,
                    required=required,
                )
            )
        return tuple(out)

    def required(self, value: object, where: str, types: set[str]) -> list[str]:
        names = self.text_list(value, f"{where}, required")
        for name in names:
            if name not in types:
                message = _("{where}: required names the unknown type '{name}'.")
                self.error(message.format(where=where, name=name))
        return names
