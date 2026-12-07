"""The google-routes message catalog, shared by its CLI modules.

Kept separate so it imports on any Python version: the CLI uses it to explain
that the interpreter is too old.
"""

from __future__ import annotations

from pathlib import Path

import skill_i18n

DEFAULT_LOCALE = "zh-TW"
MESSAGES = skill_i18n.Messages(Path(__file__).resolve().parent.parent / "locales", DEFAULT_LOCALE)
_t = MESSAGES.text
