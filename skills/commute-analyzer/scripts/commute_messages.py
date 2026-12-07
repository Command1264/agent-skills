"""The commute-analyzer message catalog, shared by its modules."""

from __future__ import annotations

from pathlib import Path

import skill_i18n

DEFAULT_LOCALE = "zh-TW"
MESSAGES = skill_i18n.Messages(Path(__file__).resolve().parent.parent / "locales", DEFAULT_LOCALE)
_t = MESSAGES.text
