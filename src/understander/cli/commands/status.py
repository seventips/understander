"""understander status: conflicts, replaced documents and cycles."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import reports, status, views
from understander.cli.output import EXIT_OK, joined, output_table, print_json, say, section
from understander.cli.parser import CommandParser, LinesFormatter
from understander.cli.state import current_graph
from understander.core import load_config, printable, status_view
from understander.i18n import N_, _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.config import Config

# The meaning of each topic of status --show
TOPIC_HELPS = {
    "conflicts": N_("conflicts with their state"),
    "replaced": N_("replaced documents with their successors"),
    "cycles": N_("cycles of the relation {key}"),
}


def topics_help() -> str:
    """The help of status --show: one line for each topic with its meaning."""
    width = max(map(len, status.TOPICS))
    lines = [_("show these topics after the summary; separated by spaces or commas or repeated:")]
    for topic in status.TOPICS:
        meaning = _(TOPIC_HELPS[topic]).format(key=status.role_key("derives"))
        lines.append(f"  {topic.ljust(width)}  {meaning}")
    return "\n".join(lines)


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    """status with --show, --tag and --json."""
    state = subparsers.add_parser(
        "status",
        help=_("show conflicts, replaced documents and cycles"),
        description=_(
            "Show the conflicts, replaced documents and cycles that follow from the reserved "
            "relations. Without --show a summary with numbers, with --show the documents of each "
            "topic. `check` shows the errors in the documents."
        ),
        formatter_class=LinesFormatter,
    )
    state.add_argument(
        "--show",
        nargs="+",
        action="extend",
        default=[],
        metavar=_("TOPIC"),
        help=topics_help(),
    )
    state.add_argument(
        "--tag",
        action="append",
        default=[],
        metavar="TAG",
        help=_(
            "only what concerns a document with this tag; repeat it or separate values with commas"
        ),
    )
    state.add_argument("--json", action="store_true", help=_("print the result as JSON"))
    state.set_defaults(handler=run_status)


def run_status(project: Path, args: argparse.Namespace) -> int:
    config = load_config(project)
    store, _index = current_graph(project, config)
    model, report, topics = status_view(store, config, args.show, args.tag)
    if args.json:
        print_json(status.status_json(model, report, topics))
    else:
        say("\n".join(status_lines(model, report, topics)))
    return EXIT_OK


def status_lines(model: views.Model, report: status.Status, topics: list[str]) -> list[str]:
    """The summary of status and a section for each topic."""
    notes = _StatusNotes(model.config, report)
    blocks = [notes.summary_block(report)]
    sections = {
        "conflicts": notes.conflicts_block,
        "replaced": notes.replaced_block,
        "cycles": notes.cycles_block,
    }
    blocks.extend(sections[topic](model, report) for topic in topics)
    return joined(blocks)


class _StatusNotes:
    """Lines of the text output of status, with the notes for missing relations."""

    def __init__(self, config: Config, report: status.Status) -> None:
        self.config = config
        self.report = report

    def missing(self, role: str) -> str:
        message = _("{file} has no relation {key}.")
        return message.format(file=self.config.ontology_source, key=status.role_key(role))

    def field(self, role: str) -> str:
        """The field name of the relation of the role, without the relation its key."""
        key = status.role_key(role)
        relation = self.config.relations.get(key)
        return relation.field if relation else key

    def summary_block(self, report: status.Status) -> list[str]:
        """The counts under the heading Summary. The note for a missing relation stands once, in
        the first line that depends on it."""
        named: set[str] = set()
        lines = self.conflicts_line(report, named)

        def line(text: str, values: list | None, role: str) -> None:
            if values is not None:
                lines.append(text.format(value=len(values)))
            elif role not in named:
                named.add(role)
                lines.append(text.format(value=self.missing(role)))

        line(_("replaced documents: {value}"), report.replaced, "replaces")
        line(_("cycles: {value}"), report.cycles, "derives")
        return section(_("Summary"), lines)

    def conflicts_line(self, report: status.Status, named: set[str]) -> list[str]:
        if report.conflicts is None:
            # The line depends on the relation of contradicts as a whole and is the first one
            named.add("contradicts")
            return [_("conflicts: {value}").format(value=self.missing("contradicts"))]
        states = [c.state for c in report.conflicts]
        parts = [_("conflicts: {value}").format(value=len(states))]
        if report.by_solution:
            parts.append(_("resolved by a solution {n}").format(n=states.count(status.BY_SOLUTION)))
        if report.by_replacement:
            parts.append(
                _("resolved by replacement {n}").format(n=states.count(status.BY_REPLACEMENT))
            )
        parts.append(_("open {n}").format(n=states.count(status.OPEN)))
        line = ", ".join(parts)
        note = self.resolved_note(report)
        if note is None:
            return [line]
        # The line names the missing relations, so a later line that depends on one as a whole
        # is left out
        if not report.by_solution:
            named.add("solves")
        if not report.by_replacement:
            named.add("replaces")
        return [f"{line}. {note}"]

    def resolved_note(self, report: status.Status) -> str | None:
        """How a conflict counts as resolved in the project if the reserved relation of solves
        or of replaces is missing, so that the counts of the line make sense without it."""
        file = self.config.ontology_source
        if not report.by_solution and not report.by_replacement:
            message = _(
                "No conflict counts as resolved here, because {file} has neither the relation "
                "{solves} nor {replaces}."
            )
            return message.format(
                file=file,
                solves=status.role_key("solves"),
                replaces=status.role_key("replaces"),
            )
        if not report.by_solution:
            message = _(
                "A conflict counts as resolved here only by replacement, because {file} has no "
                "relation {key}."
            )
            return message.format(file=file, key=status.role_key("solves"))
        if not report.by_replacement:
            message = _(
                "A conflict counts as resolved here only by a solution, because {file} has no "
                "relation {key}."
            )
            return message.format(file=file, key=status.role_key("replaces"))
        return None

    @staticmethod
    def table(title: str, header: list[str], rows: list[list[str]], paragraph: str) -> list[str]:
        """A section with a table, or No results. without rows."""
        if not rows:
            return section(title, [_("No results.")], paragraph)
        cells = [[printable(v) for v in r] for r in rows]
        return section(title, output_table(header, cells), paragraph)

    @staticmethod
    def document_cells(model: views.Model, e: reports.Entry) -> list[str]:
        label = model.config.label(e.info.type) if e.info.type else ""
        return [model.name(e.node), label, e.info.title]

    def conflicts_block(self, model: views.Model, report: status.Status) -> list[str]:
        title = _("Conflicts")
        paragraph = _("Pairs of documents that '{field}' connects, with their state.").format(
            field=self.field("contradicts")
        )
        if report.conflicts is None:
            return section(title, [self.missing("contradicts")], paragraph)
        states = {
            status.OPEN: _("open"),
            status.BY_SOLUTION: _("resolved by a solution"),
            status.BY_REPLACEMENT: _("resolved by replacement"),
        }

        def names(nodes: list[str] | tuple[str, ...]) -> str:
            return ", ".join(sorted(model.name(n) for n in nodes))

        rows = []
        for c in sorted(report.conflicts, key=lambda c: sorted(map(model.name, c.documents))):
            details = [
                _("{document} replaced by {documents}").format(
                    document=model.name(side), documents=names(model.replaced_by(side))
                )
                for side in sorted(c.replaced, key=model.name)
            ]
            if c.continued_in:
                details.append(
                    _("the conflict continues in {documents}").format(
                        documents=names(c.continued_in)
                    )
                )
            rows.append(
                [
                    names(c.documents),
                    states[c.state],
                    names(c.resolved_by) or "; ".join(details),
                ]
            )
        return self.table(title, [_("documents"), _("state"), _("details")], rows, paragraph)

    def replaced_block(self, model: views.Model, report: status.Status) -> list[str]:
        title = _("Replaced documents")
        paragraph = _(
            "Documents that another document refers to with '{field}', with these successors."
        ).format(field=self.field("replaces"))
        if report.replaced is None:
            return section(title, [self.missing("replaces")], paragraph)
        rows = [
            [*self.document_cells(model, e), ", ".join(sorted(model.name(n) for n in by))]
            for e, by in sorted(report.replaced, key=lambda r: model.name(r[0].node))
        ]
        header = [_("id"), _("type"), _("title"), _("replaced by")]
        return self.table(title, header, rows, paragraph)

    def cycles_block(self, model: views.Model, report: status.Status) -> list[str]:
        title = _("Cycles")
        paragraph = _("Chains of '{field}' that lead back to where they start.").format(
            field=self.field("derives")
        )
        if report.cycles is None:
            return section(title, [self.missing("derives")], paragraph)
        lines = sorted(views.path_text(model, c, model.name) for c in report.cycles)
        return section(title, lines or [_("No results.")], paragraph)
