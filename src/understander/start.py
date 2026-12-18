"""Entry points of understander and understander-mcp: check that pyoxigraph loads, then start.

Under Windows, pyoxigraph needs the Microsoft Visual C++ Redistributable. Without it, the import
of pyoxigraph fails before cli can report anything, so this module reports it, as TensorFlow
does in tensorflow/python/platform/self_check.py. understander-mcp also needs the optional
package mcp. The module and the modules it imports for the messages need neither
pyoxigraph nor mcp.
"""

from __future__ import annotations

import io
import sys
from importlib.util import find_spec

from understander import i18n
from understander.i18n import _
from understander.project import language, project_folder

EXIT_ERROR = 2
VC_REDIST_URL = "https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist"


def main() -> int:
    """Run understander, or end with exit code 2 if pyoxigraph cannot be loaded under Windows."""
    if not _pyoxigraph_loads():
        return EXIT_ERROR
    from understander import cli  # noqa: PLC0415 - imports pyoxigraph

    return cli.main()


def mcp_main() -> int:
    """Run understander-mcp, or end with exit code 2 like main, and with any argument if the
    optional package mcp is missing."""
    # Only the package mcp itself counts. If it is there and a package it needs is missing, the
    # installation is broken and the import below reports it.
    if find_spec("mcp") is None:
        _start_message()
        message = _(
            "understander-mcp needs the optional package mcp of understander. Install it with "
            "pipx: {command}"
        ).format(command='pipx install --force "understander[mcp]"')
        sys.stderr.write(f"{message}\n")
        return EXIT_ERROR
    if not _pyoxigraph_loads():
        return EXIT_ERROR
    from understander import mcp  # noqa: PLC0415 - imports pyoxigraph and the package mcp

    return mcp.main()


def _pyoxigraph_loads() -> bool:
    """True if pyoxigraph loads, otherwise the reason on stderr under Windows."""
    try:
        import pyoxigraph  # noqa: F401, PLC0415 - loads the library before cli imports it
    except ImportError as error:
        # A missing package is a broken installation, not a missing library of Windows
        if sys.platform != "win32" or isinstance(error, ModuleNotFoundError):
            raise
        _start_message()
        cause = _("understander cannot load pyoxigraph: {error}").format(error=error)
        hint = _("Under Windows, pyoxigraph needs the Microsoft Visual C++ Redistributable: {url}")
        sys.stderr.write(f"{cause}\n{hint.format(url=VC_REDIST_URL)}\n")
        return False
    return True


def _start_message() -> None:
    """Prepare stderr for a message in the language of the project, before cli can do it."""
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    i18n.activate(language(project_folder(sys.argv[1:])))
