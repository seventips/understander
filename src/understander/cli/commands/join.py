"""understander join: set up the project with understander.yml as a scaffold."""

from __future__ import annotations

import textwrap
from importlib import resources
from typing import TYPE_CHECKING

from understander.cli.output import EXIT_OK, say
from understander.config import BLOCK_TYPE_EXPLANATION, RESERVED, RESERVED_BLOCK_TYPES, check_inside
from understander.core import level
from understander.i18n import _
from understander.project import CONFIG_FILE

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    join = subparsers.add_parser(
        "join",
        help=_("set up the project: understander.yml as a scaffold"),
        description=_(
            "Create understander.yml as a scaffold with comments and examples if it is missing."
        ),
    )
    join.add_argument(
        "--force",
        action="store_true",
        help=_("replace an existing understander.yml with the scaffold"),
    )
    join.set_defaults(handler=run_join)


def run_join(project: Path, args: argparse.Namespace) -> int:
    """Scaffold of understander.yml if it is missing or with --force."""
    path = project / CONFIG_FILE
    check_inside(project, path, CONFIG_FILE)
    exists = path.exists()
    if exists and not args.force:
        message = _(
            "{file} exists and stays unchanged. `understander join --force` replaces it with the "
            "scaffold."
        )
        say(message.format(file=CONFIG_FILE))
        return EXIT_OK
    scaffold = scaffold_text().encode("utf-8")
    if exists and path.read_bytes() == scaffold:
        return EXIT_OK
    path.write_bytes(scaffold)
    if exists:
        say(_("changed: {file}").format(file=CONFIG_FILE))
        return EXIT_OK
    say(_("created: {file}").format(file=CONFIG_FILE))
    # The next step after the scaffold
    message = _(
        "Next: adapt {file} to the documents, check it with `understander explain`, create the "
        "folders with `understander create-folders` and read the documents with "
        "`understander read`."
    )
    say(message.format(file=CONFIG_FILE))
    return EXIT_OK


# Hints above the reserved entries of the scaffold, English like the template
RESERVED_BLOCK_TYPES_HINT = (
    "Reserved block types with a fixed meaning. Before you add a block type of your own, check "
    "whether one of these fits. `understander explain KEY` explains one. To use one, remove the # "
    "and the space after it in front of its key and adjust the abbreviation. label changes the "
    "label from understander. A reserved block type has no description."
)
RESERVED_RELATIONS_HINT = (
    "Reserved relations with a fixed meaning. `understander why` and `understander what-if` "
    "follow only reserved relations, the comment of each says whether. Before you add a relation "
    "of your own, check whether one of these fits. `understander explain KEY` explains one. To use "
    "one, remove the # and the space after it in front of its key, adjust the field name and add "
    "the rules it needs. A reserved relation has no meaning and no both_directions."
)
# Each line of the scaffold stays below 100 characters
SCAFFOLD_WIDTH = 99
# The level of a reserved relation in its comment in the scaffold, by the values of level
SCAFFOLD_LEVELS = {
    "documents_and_parts": "",
    "parts": ", only between parts",
    "target_document": ", target only a whole document",
}


def scaffold_text() -> str:
    """The template with the reserved block types and relations directly under block_types and
    relations: a hint, then for each entry its meaning as a comment and the commented-out entry.
    They come from config.py, the one place that names the reserved keys."""
    template = resources.files("understander").joinpath("templates", CONFIG_FILE)
    text = template.read_text(encoding="utf-8")
    blocks = [
        (_first(reserved.meaning), f"{key}: {{ abbreviation: {key.replace('-', '')} }}")
        for key, reserved in RESERVED_BLOCK_TYPES.items()
    ]
    relations = [
        (
            f"why: {'yes' if r.why else 'no'}, what-if: {'yes' if r.what_if else 'no'}"
            + SCAFFOLD_LEVELS[level(key)]
            + ". "
            + _first(r.meaning),
            f"{key}: {{ field: {key.replace('-', ' ')} }}",
        )
        for key, r in RESERVED.items()
    ]
    for section_key, hint, entries in (
        ("block_types", RESERVED_BLOCK_TYPES_HINT, blocks),
        ("relations", RESERVED_RELATIONS_HINT, relations),
    ):
        lines = [*_comment(hint), "  #\n"]
        for comment, entry in entries:
            lines += [*_comment(comment), f"  # {entry}\n"]
        line = f"\n{section_key}:\n"
        text = text.replace(line, line + "".join(lines) + "\n", 1)
    return _explained(text)


# First words of the comment above block_types in the template
BLOCK_TYPES_COMMENT = "# Block types. "


def _explained(text: str) -> str:
    """The template with the first sentences of the paragraph about block types in the comment
    above block_types. They name reserved block types, so they come from config.py."""
    start = text.index("\n" + BLOCK_TYPES_COMMENT) + 1
    end = text.index("\nblock_types:\n", start)
    words = " ".join(line.removeprefix("# ") for line in text[start:end].splitlines())
    words = words.replace(
        BLOCK_TYPES_COMMENT[2:], BLOCK_TYPES_COMMENT[2:] + BLOCK_TYPE_EXPLANATION + " ", 1
    )
    lines = textwrap.wrap(
        words, SCAFFOLD_WIDTH, initial_indent="# ", subsequent_indent="# ", break_on_hyphens=False
    )
    return text[:start] + "\n".join(lines) + text[end:]


def _comment(text: str) -> list[str]:
    """A comment of the scaffold under a section, wrapped below 100 characters."""
    lines = textwrap.wrap(
        text,
        SCAFFOLD_WIDTH,
        initial_indent="  # ",
        subsequent_indent="  # ",
        break_on_hyphens=False,
    )
    return [line + "\n" for line in lines]


def _first(meaning: str) -> str:
    """The first sentence of the meaning of a reserved entry."""
    return meaning.split(". ", 1)[0].rstrip(".") + "."
