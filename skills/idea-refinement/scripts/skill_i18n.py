"""Message catalogs for Skill CLIs.

Every Skill in this library ships an identical copy of this file next to its own
``locales/`` folder; Skills are installed separately and cannot import each other.
The copies are kept identical by a repository test. Do not add Skill-specific code.

A catalog is ``locales/<tag>.json``: a flat JSON object mapping message keys to
templates with ``{name}`` placeholders. It holds message text only, never data.

This module must import and run on old Python versions, because CLIs use it to
explain that the interpreter is too old.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Dict, Mapping, Optional, Sequence

LOCALE_ENVIRONMENT_VARIABLE = "COMMAND1264_SKILLS_LOCALE"
LOCALE_OPTION = "--locale"


def normalize_tag(value: str) -> str:
    """Return a tag such as ``zh-TW`` or ``en`` from ``zh_tw`` or ``EN``."""
    parts = value.strip().replace("_", "-").split("-")
    if not parts or not parts[0]:
        return ""
    head = parts[0].lower()
    tail = [part.upper() if len(part) == 2 else part.title() for part in parts[1:] if part]
    return "-".join([head, *tail])


def split_locale_option(arguments: Sequence[str]) -> tuple:
    """Remove ``--locale X`` or ``--locale=X`` from arguments.

    Returns ``(remaining_arguments, value_or_None, error_or_None)``. ``error`` is
    ``"missing_value"`` when the option has no value.
    """
    remaining = []
    value = None
    index = 0
    items = list(arguments)
    while index < len(items):
        item = items[index]
        if item == LOCALE_OPTION:
            if index + 1 >= len(items):
                return remaining, None, "missing_value"
            value = items[index + 1]
            index += 2
            continue
        if item.startswith(LOCALE_OPTION + "="):
            value = item[len(LOCALE_OPTION) + 1 :]
            index += 1
            continue
        remaining.append(item)
        index += 1
    return remaining, value, None


def requested_locale(option_value: Optional[str], environ: Mapping[str, str]) -> Optional[str]:
    """The locale the caller asked for: the CLI option first, then the environment."""
    if option_value:
        return option_value
    value = environ.get(LOCALE_ENVIRONMENT_VARIABLE, "")
    return value or None


class CatalogError(RuntimeError):
    """The default catalog is missing or invalid: the Skill is installed incorrectly."""


class Messages:
    """Look up message templates in the selected catalog, falling back to the default."""

    def __init__(self, locales_dir: Path, default_locale: str) -> None:
        self.locales_dir = Path(locales_dir)
        self.default_locale = default_locale
        self.locale = default_locale
        self._catalogs: Dict[str, Dict[str, str]] = {}

    def available(self) -> list:
        return sorted(path.stem for path in self.locales_dir.glob("*.json"))

    def select(
        self,
        requested: Optional[str],
        warn: Optional[Callable[[str], None]] = None,
    ) -> str:
        """Use the requested locale when a valid catalog exists; otherwise the default.

        ``warn`` receives a message, in the default locale, for each fallback.
        """
        self.locale = self.default_locale
        if not requested:
            return self.locale
        tag = self._match(normalize_tag(requested))
        if tag is None:
            if warn is not None:
                warn(
                    self.text(
                        "locale.unsupported",
                        requested=requested,
                        available=", ".join(self.available()),
                        default=self.default_locale,
                    )
                )
            return self.locale
        try:
            self._catalog(tag)
        except CatalogError:
            if tag == self.default_locale:
                raise
            if warn is not None:
                warn(self.text("locale.catalog_invalid", locale=tag, default=self.default_locale))
            return self.locale
        self.locale = tag
        return self.locale

    def text(self, key: str, **params: object) -> str:
        """Format a message; a key missing from the selected catalog uses the default."""
        template = self._catalog(self.locale).get(key)
        if template is None:
            template = self._catalog(self.default_locale).get(key)
        if template is None:
            raise KeyError(f"message key not in default catalog: {key}")
        return template.format(**params)

    def _match(self, tag: str) -> Optional[str]:
        available = self.available()
        if tag in available:
            return tag
        primary = tag.split("-")[0]
        if primary in available:
            return primary
        return None

    def _catalog(self, tag: str) -> Dict[str, str]:
        if tag not in self._catalogs:
            self._catalogs[tag] = _load_catalog(self.locales_dir / f"{tag}.json")
        return self._catalogs[tag]


def _load_catalog(path: Path) -> Dict[str, str]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise CatalogError(f"cannot read message catalog {path.name}: {error}") from error
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(text, str) for key, text in value.items()
    ):
        raise CatalogError(f"message catalog {path.name} must map string keys to strings")
    return value
