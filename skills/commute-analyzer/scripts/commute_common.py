"""Shared errors, input parsers and helpers for commute-analyzer."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import time, timedelta, timezone
from pathlib import Path
from typing import Mapping, TextIO


SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
UTC_OFFSET = re.compile(r"^([+-])(\d{2}):(\d{2})$")
LOCAL_TIME = re.compile(r"^(\d{2}):(\d{2})$")


class InputError(ValueError):
    def __init__(self, code: str, message: str, path: str = "$") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path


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
        raise InputError(code, "缺少必要欄位", f"{path}.{missing[0]}")


def _safe_id(value: object, path: str, code: str) -> str:
    text = _nonempty_string(value, path)
    if not SAFE_ID.fullmatch(text):
        raise InputError(code, "id 必須是安全識別符", path)
    return text


def _label(value: object, path: str, code: str) -> str:
    text = _nonempty_string(value, path)
    if len(text) > 80:
        raise InputError(code, "label 最多 80 個字元", path)
    return text


def _validate_location(value: object, path: str) -> dict[str, str]:
    location = _require_object(value, path)
    _reject_unknown(location, {"address", "place_id"}, path)
    present = [key for key in ("address", "place_id") if key in location]
    if len(present) != 1:
        raise InputError("INVALID_INPUT", "必須且只能提供 address 或 place_id", path)
    key = present[0]
    return {key: _nonempty_string(location[key], f"{path}.{key}")}


def _parse_utc_offset(value: object, path: str) -> timezone:
    text = _nonempty_string(value, path)
    match = UTC_OFFSET.fullmatch(text)
    if not match:
        raise InputError("INVALID_INPUT", "必須是明確 UTC offset，例如 +08:00", path)
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 14 or minutes > 59 or (hours == 14 and minutes != 0):
        raise InputError("INVALID_INPUT", "UTC offset 超出範圍", path)
    total = hours * 60 + minutes
    if match.group(1) == "-":
        total = -total
    return timezone(timedelta(minutes=total))


def _local_time(value: object, path: str) -> time:
    text = _nonempty_string(value, path)
    match = LOCAL_TIME.fullmatch(text)
    if not match:
        raise InputError("INVALID_INPUT", "時間必須使用 HH:MM", path)
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        raise InputError("INVALID_INPUT", "時間超出範圍", path)
    return time(hours, minutes)


def _require_return_after_outbound(
    outbound: time, return_time: time, return_path: str, code: str
) -> None:
    # Both directions are sampled on the same date.
    if return_time <= outbound:
        raise InputError(code, "回程出發時間必須晚於去程出發時間", return_path)


def _weekdays(value: object) -> list[int]:
    return _weekdays_at_path(value, "$.weekdays")


def _weekdays_at_path(value: object, path: str) -> list[int]:
    if not isinstance(value, list) or not value:
        raise InputError("INVALID_INPUT", "weekdays 必須是非空 array", path)
    if any(type(item) is not int or not 1 <= item <= 7 for item in value):
        raise InputError("INVALID_INPUT", "weekdays 必須是 1 到 7", path)
    if len(set(value)) != len(value):
        raise InputError("INVALID_INPUT", "weekdays 不得重複", path)
    return sorted(value)


def _travel_modes(value: object, path: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise InputError("INVALID_INPUT", "travel_modes 必須是非空 array", path)
    if any(item not in {"DRIVE", "TWO_WHEELER"} for item in value):
        raise InputError("INVALID_INPUT", "只支援 DRIVE 與 TWO_WHEELER", path)
    if len(set(value)) != len(value):
        raise InputError("INVALID_INPUT", "travel_modes 不得重複", path)
    return list(value)


def _bounded_int(value: object, path: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise InputError("INVALID_INPUT", f"必須是 {minimum} 到 {maximum} 的整數", path)
    return value


def _require_object(value: object, path: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise InputError("INVALID_INPUT", "必須是 object", path)
    return dict(value)


def _reject_unknown(value: Mapping[str, object], allowed: set[str], path: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise InputError("INVALID_INPUT", "未知欄位", f"{path}.{unknown[0]}")


def _nonempty_string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError("INVALID_INPUT", "必須是非空字串", path)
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
            raise InputError("INVALID_JSON", f"{label} 必須是 UTF-8 JSON") from error
        raise InputError(
            "INVALID_JSON",
            f"{label} 不是有效 JSON（第 {error.lineno} 行第 {error.colno} 欄）",
        ) from error


def _read_json_file(path: Path) -> object:
    try:
        with path.open("r", encoding="utf-8-sig") as stream:
            return json.load(stream)
    except FileNotFoundError as error:
        raise InputError(
            "CONFIG_NOT_FOUND",
            "找不到私人設定檔；請執行 config path 查看預設路徑後建立 config；"
            "Windows 舊 AppData 位置的 config 可用 config migrate 遷移",
            "$config",
        ) from error
    except UnicodeDecodeError as error:
        raise InputError(
            "INVALID_CONFIG",
            "私人設定檔必須以 UTF-8 儲存；請用文字編輯器另存為 UTF-8",
            "$config",
        ) from error
    except json.JSONDecodeError as error:
        raise InputError(
            "INVALID_CONFIG",
            f"私人設定檔不是有效 JSON（第 {error.lineno} 行第 {error.colno} 欄）",
            "$config",
        ) from error
    except OSError as error:
        raise InputError("INVALID_CONFIG", "私人設定檔無法讀取", "$config") from error
