"""Find the google-routes Skill, check its capabilities and run it as a subprocess."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping

from commute_common import (
    InputError,
    _nonempty_string,
    _reject_unknown,
    _require_fields,
    _require_object,
    _string_list,
)


GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT = 20
# The single google-routes requirement: checked from capabilities, from the
# dependency recorded in a plan, and published by commute-analyzer capabilities.
REQUIRED_GOOGLE_ROUTES: dict[str, object] = {
    "skill_major": 2,
    "cli_contract_major": 2,
    "schema_version": "2",
    "travel_modes": ["DRIVE", "TWO_WHEELER"],
    "output_profile": "itinerary_summary",
    "itinerary_limits": {
        "minimum_points": 2,
        "maximum_points": 12,
        "maximum_intermediate_waypoints": 10,
        "waypoint_order": "fixed",
    },
    "intermediate_type": "stopover",
    "optimization_supported": False,
    "max_retries": 2,
    "unconfirmed_request_limit": GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT,
    "request_confirmation_field": "confirmed_request_count",
}
INSTALL_COMMAND = "npx skills add Command1264/agent-skills"


def discover_google_routes(
    *,
    environ: Mapping[str, str],
    commute_skill_dir: Path,
    cwd: Path,
    home: Path,
) -> Path:
    candidates: list[Path] = []
    override = environ.get("GOOGLE_ROUTES_SKILL_DIR")
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(
        [
            commute_skill_dir.parent / "google-routes",
            cwd / ".agents" / "skills" / "google-routes",
            home / ".agents" / "skills" / "google-routes",
        ]
    )
    for candidate in candidates:
        if (
            (candidate / "SKILL.md").is_file()
            and (candidate / "scripts" / "google_routes.py").is_file()
        ):
            return candidate.resolve()
    raise InputError(
        "GOOGLE_ROUTES_NOT_FOUND",
        "找不到可執行的 google-routes Skill。請先執行：" + INSTALL_COMMAND,
    )


def validate_google_routes_capabilities(
    value: object, dependency_path: Path
) -> dict[str, object]:
    """Check google-routes capabilities against REQUIRED_GOOGLE_ROUTES."""
    required = REQUIRED_GOOGLE_ROUTES
    problems: list[str] = []
    if not isinstance(value, dict):
        problems.append("capabilities 不是 JSON object")
        capabilities_value: dict[str, object] = {}
    else:
        capabilities_value = value

    skill_version = capabilities_value.get("skill_version")
    cli_contract_version = capabilities_value.get("cli_contract_version")
    if capabilities_value.get("skill_name") != "google-routes":
        problems.append("skill_name 必須是 google-routes")
    if _major(skill_version) != required["skill_major"]:
        problems.append(f"skill_version major 必須是 {required['skill_major']}")
    if _major(cli_contract_version) != required["cli_contract_major"]:
        problems.append(
            f"cli_contract_version major 必須是 {required['cli_contract_major']}"
        )
    if required["schema_version"] not in _string_list(
        capabilities_value.get("schema_versions")
    ):
        problems.append(f"必須支援 schema version {required['schema_version']}")
    modes = set(_string_list(capabilities_value.get("travel_modes")))
    if not set(required["travel_modes"]).issubset(modes):
        problems.append("必須支援 " + " 與 ".join(required["travel_modes"]))
    if required["output_profile"] not in _string_list(
        capabilities_value.get("output_profiles")
    ):
        problems.append(f"必須支援 {required['output_profile']} profile")
    limits_value = capabilities_value.get("itinerary_limits")
    limits = limits_value if isinstance(limits_value, dict) else {}
    expected_limits = {
        **required["itinerary_limits"],
        "intermediate_type": required["intermediate_type"],
        "optimization_supported": required["optimization_supported"],
    }
    for key, expected in expected_limits.items():
        if limits.get(key) != expected or type(limits.get(key)) is not type(expected):
            problems.append(f"itinerary_limits.{key} 必須是 {expected}")
    if _strict_int(capabilities_value.get("max_retries")) != required["max_retries"]:
        problems.append(
            f"max_retries 必須是 {required['max_retries']}（plan 預覽依此計算最多 HTTP request）"
        )
    if (
        _strict_int(capabilities_value.get("unconfirmed_request_limit"))
        != required["unconfirmed_request_limit"]
        or capabilities_value.get("request_confirmation_field")
        != required["request_confirmation_field"]
    ):
        problems.append(
            "必須支援 unconfirmed_request_limit "
            f"{required['unconfirmed_request_limit']} 與 "
            f"{required['request_confirmation_field']}（google-routes 2.2.0 以上）"
        )
    if problems:
        raise InputError(
            "GOOGLE_ROUTES_INCOMPATIBLE",
            "已找到 google-routes，但能力不相容："
            + "；".join(problems)
            + "。請更新 google-routes："
            + INSTALL_COMMAND,
        )
    return {
        "path": str(dependency_path.resolve()),
        "skill_version": skill_version,
        "cli_contract_version": cli_contract_version,
        "schema_version": required["schema_version"],
        "travel_modes": list(required["travel_modes"]),
        "output_profile": required["output_profile"],
        "itinerary_limits": dict(required["itinerary_limits"]),
    }


def check_dependency_record(value: object) -> None:
    """Validate the dependency record stored in an execution plan."""
    required = REQUIRED_GOOGLE_ROUTES
    fields = {
        "path",
        "skill_version",
        "cli_contract_version",
        "schema_version",
        "travel_modes",
        "output_profile",
        "itinerary_limits",
    }
    dependency = _require_object(value, "$.dependency")
    _reject_unknown(dependency, fields, "$.dependency")
    _require_fields(dependency, fields, "$.dependency", "INVALID_PLAN")
    _nonempty_string(dependency["path"], "$.dependency.path")
    for key, major_key in (
        ("skill_version", "skill_major"),
        ("cli_contract_version", "cli_contract_major"),
    ):
        version = _nonempty_string(dependency[key], f"$.dependency.{key}")
        if _major(version) != required[major_key]:
            raise InputError(
                "INVALID_PLAN",
                f"{key} major 必須是 {required[major_key]}",
                f"$.dependency.{key}",
            )
    for key in ("schema_version", "travel_modes", "output_profile"):
        if dependency[key] != required[key]:
            raise InputError("INVALID_PLAN", f"{key} 不相容", f"$.dependency.{key}")
    limits = _require_object(dependency["itinerary_limits"], "$.dependency.itinerary_limits")
    if limits != required["itinerary_limits"]:
        raise InputError(
            "INVALID_PLAN",
            "itinerary_limits 不相容",
            "$.dependency.itinerary_limits",
        )


def verify_dependency(
    runner: Callable[[Path, str, object, dict[str, str]], tuple[int, str, str]],
    dependency_path: Path,
    environ: Mapping[str, str],
    *,
    error_path: str = "$",
) -> dict[str, object]:
    """Run google-routes capabilities and return the validated dependency record."""
    exit_code, stdout_text, _ = _call_dependency(
        runner, dependency_path, "capabilities", None, dict(environ)
    )
    if exit_code != 0:
        raise InputError(
            "GOOGLE_ROUTES_INCOMPATIBLE",
            "google-routes capabilities 執行失敗。請更新 google-routes：" + INSTALL_COMMAND,
            error_path,
        )
    try:
        capabilities_value = json.loads(stdout_text)
    except json.JSONDecodeError as exc:
        raise InputError(
            "GOOGLE_ROUTES_INCOMPATIBLE",
            "google-routes capabilities 未回傳有效 JSON。請更新 google-routes："
            + INSTALL_COMMAND,
            error_path,
        ) from exc
    return validate_google_routes_capabilities(capabilities_value, dependency_path)


def verify_planned_dependency(
    planned: Mapping[str, object],
    runner: Callable[[Path, str, object, dict[str, str]], tuple[int, str, str]],
    discovered_path: Path,
    environ: Mapping[str, str],
) -> Path:
    """Confirm the google-routes found now is the one the plan was built with."""
    planned_path = Path(_nonempty_string(planned.get("path"), "$.dependency.path"))
    if discovered_path != planned_path.resolve():
        raise InputError(
            "PLAN_DEPENDENCY_CHANGED",
            "目前解析的 google-routes 路徑與 plan 不同；請重新執行 plan",
            "$.dependency.path",
        )
    current = verify_dependency(
        runner, discovered_path, environ, error_path="$.dependency"
    )
    if current != planned:
        raise InputError(
            "PLAN_DEPENDENCY_CHANGED",
            "google-routes 能力或路徑已改變；請重新執行 plan",
            "$.dependency",
        )
    return discovered_path


def _major(version: object) -> int | None:
    if not isinstance(version, str):
        return None
    first = version.split(".", 1)[0]
    return int(first) if first.isdigit() and "." in version else None


def _strict_int(value: object) -> int | None:
    return value if type(value) is int else None


def _call_dependency(
    runner: Callable[[Path, str, object, dict[str, str]], tuple[int, str, str]],
    skill_path: Path,
    command: str,
    payload: object,
    environ: dict[str, str],
) -> tuple[int, str, str]:
    try:
        return runner(skill_path, command, payload, environ)
    except OSError as error:
        raise InputError(
            "GOOGLE_ROUTES_PROCESS_FAILED",
            "無法啟動 google-routes；請確認 Python 與 Skill 安裝後重新執行 plan",
            "$.dependency",
        ) from error


def _dependency_error_code(stdout_text: str) -> str:
    try:
        error = json.loads(stdout_text).get("error", {})
        code = error.get("code") if isinstance(error, dict) else None
    except (json.JSONDecodeError, AttributeError):
        code = None
    # Only a plain identifier is passed on; messages may contain private detail.
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", code):
        return code
    return "unknown_error"


def _run_google_routes(
    skill_path: Path,
    command: str,
    payload: object,
    environ: dict[str, str],
) -> tuple[int, str, str]:
    process = subprocess.run(
        [sys.executable, str(skill_path / "scripts" / "google_routes.py"), command],
        # ASCII escapes survive a child that decodes stdin with the ANSI code page.
        input="" if payload is None else json.dumps(payload, ensure_ascii=True),
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=skill_path,
        env=environ,
        check=False,
    )
    return process.returncode, process.stdout, process.stderr
