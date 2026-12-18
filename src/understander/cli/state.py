"""The state of the last read, for the commands that answer from it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from understander import cache
from understander.cli.output import say
from understander.core import CommandError, changed_warning

if TYPE_CHECKING:
    from pathlib import Path

    import pyoxigraph as ox

    from understander.config import Config


def current_graph(project: Path, config: Config) -> tuple[ox.Store, cache.Index]:
    """Graph and index of the last read, with a warning if documents changed since then."""
    try:
        index = cache.load_index(project)
        changed = cache.changed_files(project, config, index)
        store = cache.load_graph(project, index)
    except cache.StaleError as e:
        raise CommandError(str(e)) from None
    if changed:
        say(changed_warning(changed), error=True)
    return store, index
