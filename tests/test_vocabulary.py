"""No vocabulary of the demo project in src, except the keys of the
reserved relations and block types and the labels of the reserved block types in the one place
that names them."""

import io
import re
import tokenize

import yaml

from tests.conftest import DOCUMENTATION, REPO
from understander.config import RESERVED, RESERVED_BLOCK_TYPES

SRC = REPO / "src" / "understander"
# The only file that names the reserved relations and block types
RESERVED_PLACE = "config.py"
RESERVED_KEYS = set(RESERVED) | set(RESERVED_BLOCK_TYPES)
# The labels of the reserved block types belong to the core like the keys
RESERVED_LABELS = {reserved.label for reserved in RESERVED_BLOCK_TYPES.values()}
TEXT_TOKENS = {tokenize.STRING, tokenize.COMMENT} | {
    getattr(tokenize, name)
    for name in ("FSTRING_MIDDLE", "TSTRING_MIDDLE")
    if hasattr(tokenize, name)
}
# Terms of the demo project that are also terms of Markdown, with the reason
ALLOWED = {"quote": "Markdown element for quotations, a kind of block in extract.py"}


def vocabulary() -> set[str]:
    """Keys, prefixes, abbreviations, field names and labels of the demo project."""
    data = yaml.safe_load((DOCUMENTATION / "understander.yml").read_text(encoding="utf-8"))
    terms = set()
    for table in ("document_types", "block_types", "relations"):
        for key, entry in (data.get(table) or {}).items():
            terms.add(key)
            terms.update(
                entry[name]
                for name in ("prefix", "abbreviation", "field", "label")
                if isinstance(entry.get(name), str)
            )
    for section in ("owners", "namespaces", "tags"):
        for key, entry in (data.get(section) or {}).items():
            terms.add(key)
            if isinstance((entry or {}).get("label"), str):
                terms.add(entry["label"])
    return terms


def matches(source: str, terms: set[str]) -> list[str]:
    """Terms in strings, comments and docstrings of a Python source, with their line."""
    found = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in TEXT_TOKENS:
            continue
        found += [
            f"{token.start[0]}: '{term}'"
            for term in sorted(terms - ALLOWED.keys())
            if re.search(rf"(?<![\w-]){re.escape(term)}(?!\w)", token.string)
        ]
    return found


def test_vocabulary_of_demo_project_has_all_kinds_of_terms():
    terms = vocabulary()
    assert {"derives-from", "acceptance-criterion", "ADR", "ac", "exists because of"} <= terms
    assert {"business", "Accessibility", "A11Y", "release-1"} <= terms
    assert "Functional requirement" in terms


def test_allowed_terms_are_in_vocabulary():
    assert set(ALLOWED) <= vocabulary()


def test_source_files_contain_no_vocabulary_of_demo_project():
    terms = vocabulary()
    found = {
        str(path.relative_to(SRC)): hits
        for path in sorted(SRC.rglob("*.py"))
        if (hits := matches(path.read_text(encoding="utf-8"), terms - _reserved(path)))
    }
    assert found == {}


def _reserved(path):
    """The keys of the reserved relations and block types and the labels of the reserved block
    types, which may stand only in their one place."""
    in_place = path.relative_to(SRC).as_posix() == RESERVED_PLACE
    return RESERVED_KEYS | RESERVED_LABELS if in_place else set()


def test_reserved_relations_stand_in_their_place_only():
    keys = set(RESERVED)
    assert keys <= vocabulary()
    hits = matches((SRC / RESERVED_PLACE).read_text(encoding="utf-8"), keys)
    assert {hit.split("'")[1] for hit in hits} == keys


def test_reserved_block_types_of_demo_project_stand_in_their_place_only():
    keys = set(RESERVED_BLOCK_TYPES) & vocabulary() - ALLOWED.keys()
    assert {"decision", "question", "rationale"} <= keys
    hits = matches((SRC / RESERVED_PLACE).read_text(encoding="utf-8"), keys)
    assert {hit.split("'")[1] for hit in hits} == keys


def test_labels_of_reserved_block_types_of_demo_project_stand_in_their_place_only():
    labels = RESERVED_LABELS & vocabulary()
    assert "Definition" in labels
    hits = matches((SRC / RESERVED_PLACE).read_text(encoding="utf-8"), labels)
    assert {hit.split("'")[1] for hit in hits} == labels


def test_templates_contain_no_vocabulary_of_demo_project():
    terms = vocabulary() - ALLOWED.keys()
    found = {
        path.relative_to(SRC).as_posix(): [
            term
            for term in sorted(terms)
            if re.search(rf"(?<![\w-]){re.escape(term)}(?!\w)", path.read_text(encoding="utf-8"))
        ]
        for path in sorted(SRC.rglob("*.yml"))
    }
    assert found == {"templates/understander.yml": []}


def test_matches_with_vocabulary_in_text_reports_line_and_term():
    source = (
        'MESSAGE = "such as derives-from"\n'
        "# block ^ac-1\n"
        'name = f"{x} exists because of"\n'
        "decision = 1\n"
        '"""A document with the prefix ADR and quote markers."""\n'
    )
    terms = {"derives-from", "ac", "exists because of", "decision", "ADR", "quote"}
    assert matches(source, terms) == [
        "1: 'derives-from'",
        "2: 'ac'",
        "3: 'exists because of'",
        "5: 'ADR'",
    ]
