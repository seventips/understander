"""Language of the texts for people, with gettext and the catalogs under locale/.

The language comes from language in understander.yml and never from the settings of the
computer, so that a project gives the same output on every computer. The texts in the code are
English, marked with _() or ngettext so that Babel can extract them into the catalogs.
"""

from __future__ import annotations

import argparse
import gettext
from pathlib import Path

DOMAIN = "understander"
LOCALE_DIR = Path(__file__).parent / "locale"
DEFAULT_LANGUAGE = "en"

_translation: gettext.NullTranslations = gettext.NullTranslations()


def languages() -> list[str]:
    """English, in which the texts stand in the code, and each language with a catalog."""
    catalogs = LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.mo")
    return sorted({DEFAULT_LANGUAGE, *(path.parents[1].name for path in catalogs)})


def activate(language: str) -> None:
    """Write all texts of this call in the language, also the texts of argparse."""
    global _translation  # noqa: PLW0603 - one language for the whole call of understander
    _translation = gettext.translation(DOMAIN, LOCALE_DIR, languages=[language], fallback=True)
    # argparse translates its texts with the functions gettext and ngettext it imported. These
    # would choose the language from LANG. The catalog of understander contains the texts of
    # argparse that a user can see, listed in ARGPARSE_TEXTS. Both names are missing in the
    # type stubs of argparse because they are not part of its documented interface.
    argparse._ = _translation.gettext  # ty: ignore[missing-attribute]
    argparse.ngettext = _translation.ngettext  # ty: ignore[missing-attribute]


def _(message: str) -> str:
    """Text in the language of the call."""
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    """Text with a number in the language of the call, with the plural forms of the language."""
    return _translation.ngettext(singular, plural, n)


def N_(message: str) -> str:  # noqa: N802 - the usual name of the marker in gettext
    """Mark a text for the catalog that another module translates."""
    return message


def all_of(items: list[str]) -> str:
    """The items separated by commas, before the last one "and", such as a, b and c."""
    if len(items) < 2:  # noqa: PLR2004 - one item stands alone
        return "".join(items)
    return _("{items} and {last}").format(items=", ".join(items[:-1]), last=items[-1])


def one_of(items: list[str]) -> str:
    """The items separated by commas, before the last one "or", such as a, b or c."""
    if len(items) < 2:  # noqa: PLR2004 - one item stands alone
        return "".join(items)
    return _("{items} or {last}").format(items=", ".join(items[:-1]), last=items[-1])


# Texts of argparse that a user of understander can see, in Python 3.11 to 3.15. Python 3.14 and
# later suggest a similar command for a mistyped one.
ARGPARSE_TEXTS = (
    N_("usage: "),
    N_("positional arguments"),
    N_("options"),
    N_("show this help message and exit"),
    N_("%(prog)s: error: %(message)s\n"),
    N_("argument %(argument_name)s: %(message)s"),
    N_("the following arguments are required: %s"),
    N_("one of the arguments %s is required"),
    N_("not allowed with argument %s"),
    N_("unrecognized arguments: %s"),
    N_("invalid choice: %(value)r (choose from %(choices)s)"),
    N_("invalid choice: %(value)r, maybe you meant %(closest)r? (choose from %(choices)s)"),
    N_("expected one argument"),
    N_("ambiguous option: %(option)s could match %(matches)s"),
    N_("ignored explicit argument %r"),
)
