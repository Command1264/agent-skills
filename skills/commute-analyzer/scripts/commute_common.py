"""Shared errors, input parsers and helpers for commute-analyzer."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import time, timedelta, timezone
from pathlib import Path
from typing import Mapping, TextIO
from commute_messages import _t


SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
UTC_OFFSET = re.compile(r"^([+-])(\d{2}):(\d{2})$")
LOCAL_TIME = re.compile(r"^(\d{2}):(\d{2})$")


class InputError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        path: str = "$",
        details: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        # Safe diagnostic fields (check names, relative fields, numbers); never labels.
        self.details = dict(details or {})


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _require_fields(
    value: Mapping[str, object],
    required: set[str],
    path: str,
    code: str,
) -> None:
    missing = sorted(required - value.keys())
    if missing:
        raise InputError(code, _t("input.missing_field"), f"{path}.{missing[0]}")


def _safe_id(value: object, path: str, code: str) -> str:
    text = _nonempty_string(value, path)
    if not SAFE_ID.fullmatch(text):
        raise InputError(code, _t("input.unsafe_id"), path)
    return text


def _label(value: object, path: str, code: str) -> str:
    text = _nonempty_string(value, path)
    if len(text) > 80:
        raise InputError(code, _t("input.label_too_long"), path)
    return text


def _validate_location(value: object, path: str) -> dict[str, str]:
    location = _require_object(value, path)
    _reject_unknown(location, {"address", "place_id"}, path)
    present = [key for key in ("address", "place_id") if key in location]
    if len(present) != 1:
        raise InputError("INVALID_INPUT", _t("input.location_one_of"), path)
    key = present[0]
    return {key: _nonempty_string(location[key], f"{path}.{key}")}


def _parse_utc_offset(value: object, path: str) -> timezone:
    text = _nonempty_string(value, path)
    match = UTC_OFFSET.fullmatch(text)
    if not match:
        raise InputError("INVALID_INPUT", _t("input.utc_offset_format"), path)
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 14 or minutes > 59 or (hours == 14 and minutes != 0):
        raise InputError("INVALID_INPUT", _t("input.utc_offset_range"), path)
    total = hours * 60 + minutes
    if match.group(1) == "-":
        total = -total
    return timezone(timedelta(minutes=total))


def _local_time(value: object, path: str) -> time:
    text = _nonempty_string(value, path)
    match = LOCAL_TIME.fullmatch(text)
    if not match:
        raise InputError("INVALID_INPUT", _t("input.time_format"), path)
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        raise InputError("INVALID_INPUT", _t("input.time_range"), path)
    return time(hours, minutes)


def _require_return_after_outbound(
    outbound: time, return_time: time, return_path: str, code: str
) -> None:
    # Both directions are sampled on the same date.
    if return_time <= outbound:
        raise InputError(code, _t("input.return_after_outbound"), return_path)


def _weekdays(value: object) -> list[int]:
    return _weekdays_at_path(value, "$.weekdays")


def _weekdays_at_path(value: object, path: str) -> list[int]:
    if not isinstance(value, list) or not value:
        raise InputError("INVALID_INPUT", _t("input.weekdays_empty"), path)
    if any(type(item) is not int or not 1 <= item <= 7 for item in value):
        raise InputError("INVALID_INPUT", _t("input.weekdays_range"), path)
    if len(set(value)) != len(value):
        raise InputError("INVALID_INPUT", _t("input.weekdays_duplicate"), path)
    return sorted(value)


def _travel_modes(value: object, path: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise InputError("INVALID_INPUT", _t("input.travel_modes_empty"), path)
    if any(item not in {"DRIVE", "TWO_WHEELER"} for item in value):
        raise InputError("INVALID_INPUT", _t("input.travel_modes_supported"), path)
    if len(set(value)) != len(value):
        raise InputError("INVALID_INPUT", _t("input.travel_modes_duplicate"), path)
    return list(value)


def _bounded_int(value: object, path: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise InputError("INVALID_INPUT", _t("input.integer_range", minimum=minimum, maximum=maximum), path)
    return value


def _require_object(value: object, path: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise InputError("INVALID_INPUT", _t("input.object"), path)
    return dict(value)


def _reject_unknown(value: Mapping[str, object], allowed: set[str], path: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise InputError("INVALID_INPUT", _t("input.unknown_field"), f"{path}.{unknown[0]}")


def _nonempty_string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError("INVALID_INPUT", _t("input.nonempty_string"), path)
    return value.strip()


def _content_id(value: object) -> str:
    canonical = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def _read_json(stream: TextIO, label: str) -> object:
    try:
        return json.load(stream)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        if isinstance(error, UnicodeDecodeError):
            raise InputError("INVALID_JSON", _t("input.not_utf8", label=label)) from error
        raise InputError(
            "INVALID_JSON",
            _t("input.invalid_json", label=label, line=error.lineno, column=error.colno),
        ) from error


def _read_json_file(path: Path) -> object:
    try:
        with path.open("r", encoding="utf-8-sig") as stream:
            return json.load(stream)
    except FileNotFoundError as error:
        raise InputError(
            "CONFIG_NOT_FOUND",
            _t("config.not_found"),
            "$config",
        ) from error
    except UnicodeDecodeError as error:
        raise InputError(
            "INVALID_CONFIG",
            _t("config.not_utf8"),
            "$config",
        ) from error
    except json.JSONDecodeError as error:
        raise InputError(
            "INVALID_CONFIG",
            _t("config.invalid_json", line=error.lineno, column=error.colno),
            "$config",
        ) from error
    except OSError as error:
        raise InputError("INVALID_CONFIG", _t("config.unreadable"), "$config") from error
