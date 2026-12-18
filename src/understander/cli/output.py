"""Output of the commands: text on stdout and stderr, JSON, tables and exit codes."""

from __future__ import annotations

import sys
import unicodedata

from understander.core import escaped, json_text, printable
from understander.i18n import _

EXIT_OK = 0
EXIT_FINDINGS = 1


def say(text: str, *, error: bool = False, end: str = "\n") -> None:
    """Print to stdout, or to stderr for an error or warning, as a text output."""
    print(printable(text), file=sys.stderr if error else sys.stdout, end=end)


def print_json(data: object) -> None:
    say(escaped(json_text(data)))


def table_block(
    title: str, header: list[str], rows: list[list[str]], paragraph: str | list[str] | None = None
) -> list[str]:
    """Heading, paragraph and table of a section, or the line none without rows."""
    if not rows:
        return section(title, [_("none")], paragraph)
    table = output_table(header, [[printable(v) for v in row] for row in rows])
    return section(title, table, paragraph)


def section(title: str, lines: list[str], paragraph: str | list[str] | None = None) -> list[str]:
    """Heading, paragraphs and lines: the title in a terminal, a heading of Markdown in a file or
    pipe. An empty line follows each paragraph that has lines after it, so that a table after it
    stays a table."""
    paragraphs = [paragraph] if isinstance(paragraph, str) else paragraph or []
    intro = [line for text in paragraphs for line in ("", printable(text))]
    intro += [""] if intro and lines else []
    if stdout_is_terminal():
        return [title, *intro, *lines]
    return ["## " + title, *(intro or [""]), *lines]


def output_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Aligned columns in a terminal, a Markdown table in a file or pipe."""
    return (text_table if stdout_is_terminal() else markdown_table)(header, rows)


def joined(blocks: list[list[str]]) -> list[str]:
    """Blocks of lines with an empty line between two blocks."""
    return [line for i, block in enumerate(blocks) for line in ([""] if i else []) + block]


def say_hint(hint: str | None) -> None:
    """A hint after the output, on stderr after an empty line."""
    # The output first, also when stdout is a pipe and buffers it
    sys.stdout.flush()
    if hint:
        say("\n" + hint, error=True)


def stdout_is_terminal() -> bool:
    """True for a terminal, False for a file or a pipe."""
    return sys.stdout.isatty()


def text_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Lines of a table with aligned columns for the terminal.

    Two spaces separate the columns. A line break in a value becomes a space.
    """
    lines = [[" ".join(value.splitlines()) for value in row] for row in [header, *rows]]
    widths = [max(display_width(line[i]) for line in lines) for i in range(len(header))]

    def line(values: list[str]) -> str:
        cells = (v + " " * (w - display_width(v)) for v, w in zip(values, widths, strict=True))
        return "  ".join(cells).rstrip()

    return [line(lines[0]), "  ".join("-" * w for w in widths), *(line(v) for v in lines[1:])]


def display_width(text: str) -> int:
    """Columns that text takes in a terminal.

    Combining marks and format characters take none, wide East Asian characters take two.
    """
    return sum(_char_width(char) for char in text)


def _char_width(char: str) -> int:
    if unicodedata.category(char) in {"Mn", "Me", "Cf"}:
        return 0
    return 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1


def markdown_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Lines of a Markdown table. | becomes \\|, a line break becomes <br>."""

    def line(cells: list[str]) -> str:
        return "| " + " | ".join(_cell(c) for c in cells) + " |"

    return [line(header), "|" + "---|" * len(header), *(line(row) for row in rows)]


def _cell(value: str) -> str:
    return "<br>".join(value.replace("|", "\\|").splitlines()) if value else ""
