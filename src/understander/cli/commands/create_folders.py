"""understander create-folders: create the folder of each document type."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander.cli.output import EXIT_OK, print_json, say
from understander.config import Config, check_inside
from understander.core import CommandError, load_config
from understander.i18n import _

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from understander.cli.parser import CommandParser


def add_parsers(subparsers: argparse._SubParsersAction[CommandParser]) -> None:
    create = subparsers.add_parser(
        "create-folders",
        help=_("create the folder of each document type that is missing"),
        description=_(
            "Create the folder from path of each document type in understander.yml that is "
            "missing, and name each folder created."
        ),
    )
    create.add_argument(
        "--json",
        action="store_true",
        help=_("print the folders created as JSON"),
    )
    create.set_defaults(handler=run_create_folders)


def create_folders(project: Path, config: Config) -> list[str]:
    """Create the missing folder of each document type, the folders created sorted.

    Each path is checked before the first folder is created, so a failing call creates none. A
    folder that exists when it is created, such as notes after Notes on a file system that ignores
    case, is not named.
    """
    missing = []
    for path in config.read_paths():
        folder = project / path
        check_inside(project, folder, path)
        if folder.is_dir():
            continue
        # A file in place of the folder or of a folder above it
        blocked = next((p for p in (folder, *folder.parents) if p.exists()), None)
        if blocked is not None and not blocked.is_dir():
            name = blocked.relative_to(project).as_posix()
            raise CommandError(_("{path} exists and is not a folder.").format(path=name))
        missing.append(path)
    created = []
    for path in missing:
        try:
            (project / path).mkdir(parents=True)
        except FileExistsError:
            continue
        created.append(path)
    return created


def run_create_folders(project: Path, args: argparse.Namespace) -> int:
    created = create_folders(project, load_config(project))
    if args.json:
        print_json(created)
    else:
        for path in created:
            say(_("created: {file}").format(file=path))
    return EXIT_OK
