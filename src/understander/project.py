"""The project folder: understander.yml, paths inside the folder and the language of the project.

The module needs no pyoxigraph, so that start can name the project language in the message that
pyoxigraph cannot be loaded.
"""

from __future__ import annotations

import argparse
import os
import stat
import unicodedata
from pathlib import Path, PureWindowsPath
from typing import Any

import yaml

from understander import i18n

CONFIG_FILE = "understander.yml"

# Reparse tag of a junction under Windows. The stat module defines the name only there.
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003


def is_link(path: Path) -> bool:
    """True for a symbolic link and, under Windows, for a junction."""
    try:
        status = os.lstat(path)
    except OSError:
        return False
    tag = getattr(status, "st_reparse_tag", 0)
    return stat.S_ISLNK(status.st_mode) or tag == IO_REPARSE_TAG_MOUNT_POINT


def entry_is_link(entry: os.DirEntry[str]) -> bool:
    """is_link for an entry of os.scandir, without a further system call.

    Under Windows, the entry holds the reparse tag from the listing of the folder. Elsewhere only a
    symbolic link is a link, and is_symlink reads it from the listing.
    """
    if entry.is_symlink():
        return True
    if os.name != "nt":
        return False
    tag = getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0)
    return tag == IO_REPARSE_TAG_MOUNT_POINT


def inside_project(project: Path, path: Path) -> bool:
    """True if the resolved path lies in the resolved project folder.

    The resolved path follows symbolic links and, under Windows, junctions. os.path.realpath
    also returns a path for a loop of links, where Path.resolve raises under Python 3.11.

    realpath keeps the case and the Unicode form that a link names. Under macOS, CaseProj and
    caseproj or a name in NFC and in NFD can be the same folder. If the comparison as text fails,
    a folder above the resolved path counts as the project folder if it is the same file.
    """
    resolved = Path(os.path.realpath(path))
    root = Path(os.path.realpath(project))
    if resolved.is_relative_to(root):
        return True
    try:
        root_status = root.stat()
    except OSError:
        return False
    for parent in resolved.parents:
        try:
            if os.path.samestat(parent.stat(), root_status):
                return True
        except OSError:
            continue
    return False


def normalize_path(value: str) -> str | None:
    """Path relative to the project folder with / between folders.

    \\ becomes /. ./ at the start, / at the end, double / and sections . are dropped, so
    ./notes/ becomes notes. An empty result stands for the whole project folder. None for an
    absolute path or a path with a section .., which leave the project folder.
    """
    text = value.replace("\\", "/")
    if text.startswith("/") or PureWindowsPath(text).drive:
        return None
    sections = [s for s in text.split("/") if s not in {"", "."}]
    if ".." in sections:
        return None
    return "/".join(sections)


def config_option(arguments: list[str]) -> str | None:
    """Value of the global option --config, or None without it or if it cannot be read.

    The project folder decides the language and the team commands, which the parser needs, so
    the value is read before the parser. Errors of the option show when the parser reads it.
    """
    pre = argparse.ArgumentParser(add_help=False, exit_on_error=False)
    pre.add_argument("--config", "-c")
    try:
        known, _rest = pre.parse_known_args(arguments)
    except argparse.ArgumentError:
        return None
    return known.config


def project_folder(arguments: list[str]) -> Path:
    """Folder of the file that --config names, otherwise the current folder."""
    value = config_option(arguments)
    return Path.cwd() if value is None else (Path.cwd() / value).parent


def _settings(project: Path) -> dict[str, Any]:
    """understander.yml as a mapping, or an empty mapping if it cannot be read.

    For the settings that a call needs before it loads the configuration. Errors in the file
    show when the command loads it. A file outside the project folder is not read.
    """
    if not inside_project(project, project / CONFIG_FILE):
        return {}
    try:
        data = yaml.safe_load((project / CONFIG_FILE).read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, OverflowError, yaml.YAMLError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def language(project: Path) -> str:
    """Language from understander.yml, or English if the file or the key cannot be read.

    A call of understander writes all texts in this language, also the errors that load
    reports.
    """
    value = _settings(project).get("language")
    return value if isinstance(value, str) and value in i18n.languages() else i18n.DEFAULT_LANGUAGE


def imported_commands(project: Path) -> str | None:
    """Folder under import.commands in understander.yml, normalized, or None."""
    imports = _settings(project).get("import")
    value = imports.get("commands") if isinstance(imports, dict) else None
    # Paths are compared in NFC, like in the configuration
    return normalize_path(unicodedata.normalize("NFC", value)) if isinstance(value, str) else None
