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
    _string_list,
)


GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT = 20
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
    problems: list[str] = []
    if not isinstance(value, dict):
        problems.append("capabilities 不是 JSON object")
        capabilities_value: dict[str, object] = {}
    else:
        capabilities_value = value

    skill_version = capabilities_value.get("skill_version")
    major = None
    if isinstance(skill_version, str):
        first = skill_version.split(".", 1)[0]
        if first.isdigit():
            major = int(first)
    if capabilities_value.get("skill_name") != "google-routes":
        problems.append("skill_name 必須是 google-routes")
    if major != 2:
        problems.append("skill_version major 必須是 2")
    if capabilities_value.get("cli_contract_version") != "2.0.0":
        problems.append("cli_contract_version 必須是 2.0.0")
    if "2" not in _string_list(capabilities_value.get("schema_versions")):
        problems.append("必須支援 schema version 2")
    modes = set(_string_list(capabilities_value.get("travel_modes")))
    if not {"DRIVE", "TWO_WHEELER"}.issubset(modes):
        problems.append("必須支援 DRIVE 與 TWO_WHEELER")
    if "itinerary_summary" not in _string_list(
        capabilities_value.get("output_profiles")
    ):
        problems.append("必須支援 itinerary_summary profile")
    limits_value = capabilities_value.get("itinerary_limits")
    limits = limits_value if isinstance(limits_value, dict) else {}
    required_limits = {
        "minimum_points": 2,
        "maximum_points": 12,
        "maximum_intermediate_waypoints": 10,
        "waypoint_order": "fixed",
    }
    for key, expected in required_limits.items():
        if limits.get(key) != expected:
            problems.append(f"itinerary_limits.{key} 必須是 {expected}")
    if limits.get("intermediate_type") != "stopover":
        problems.append("itinerary_limits.intermediate_type 必須是 stopover")
    if limits.get("optimization_supported") is not False:
        problems.append("itinerary_limits.optimization_supported 必須是 false")
    if (
        capabilities_value.get("unconfirmed_request_limit")
        != GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT
        or capabilities_value.get("request_confirmation_field")
        != "confirmed_request_count"
    ):
        problems.append(
            "必須支援 unconfirmed_request_limit "
            f"{GOOGLE_ROUTES_UNCONFIRMED_REQUEST_LIMIT} 與 confirmed_request_count（google-routes 2.2.0 以上）"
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
        "cli_contract_version": "2.0.0",
        "schema_version": "2",
        "travel_modes": ["DRIVE", "TWO_WHEELER"],
        "output_profile": "itinerary_summary",
        "itinerary_limits": required_limits,
    }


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
