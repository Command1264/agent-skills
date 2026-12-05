from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, TextIO

# Let sibling commute_* modules import when this file is loaded by path or
# run with python -I, which leaves the script directory off sys.path.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

# Names below are also re-exported for tests and smoke_test.py, which load this file by path.
from commute_analysis import (
    _route_query_from_plan,
    analyze_route_results,
)
from commute_common import (
    InputError,
    _content_id,
    _nonempty_string,
    _read_json,
    _read_json_file,
    _require_object,
)
from commute_dependency import (
    INSTALL_COMMAND,
    _call_dependency,
    _dependency_error_code,
    _run_google_routes,
    discover_google_routes,
    validate_google_routes_capabilities,
)
from commute_inputs import (
    _validate_config,
)
from commute_plan import (
    MAXIMUM_CONFIRMATION_THRESHOLD,
    MAXIMUM_PLAN_REQUESTS,
    build_plan,
    validate_execution_plan,
)
from commute_storage import (
    _config_metadata,
    _print_config_warnings,
    append_usage_ledger,
    default_private_paths,
    legacy_windows_private_paths,
    resolve_private_config,
    write_private_outputs,
)


SKILL_VERSION = "2.2.0"
CLI_CONTRACT_VERSION = "2.0.0"
BILLED_FAILURE_EXIT_CODE = 5


def capabilities() -> dict[str, object]:
    return {
        "skill_name": "commute-analyzer",
        "skill_version": SKILL_VERSION,
        "cli_contract_version": CLI_CONTRACT_VERSION,
        "config_schema_versions": ["1", "2"],
        "plan_request_schema_versions": ["1", "2"],
        "plan_schema_versions": ["2"],
        "result_schema_versions": ["2"],
        "commands": [
            "capabilities",
            "config path",
            "config check",
            "plan",
            "run",
        ],
        "required_google_routes": {
            "skill_major": 2,
            "cli_contract_version": "2.0.0",
            "schema_version": "2",
            "output_profile": "itinerary_summary",
            "minimum_points": 2,
            "maximum_points": 12,
            "maximum_intermediate_waypoints": 10,
            "waypoint_order": "fixed",
        },
        "default_weeks": 1,
        "default_weekdays": [1, 2, 3, 4, 5],
        "default_travel_modes": ["TWO_WHEELER", "DRIVE"],
        "default_confirmation_threshold": 20,
        "maximum_confirmation_threshold": MAXIMUM_CONFIRMATION_THRESHOLD,
        "maximum_plan_requests": MAXIMUM_PLAN_REQUESTS,
    }


def _write_json(stream: TextIO, value: object) -> None:
    json.dump(value, stream, ensure_ascii=True, separators=(",", ":"))
    stream.write("\n")


def run_cli(
    argv: list[str],
    *,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    environ: Mapping[str, str],
    cwd: Path | None = None,
    home: Path | None = None,
    platform_name: str | None = None,
    now: datetime | None = None,
    dependency_runner: Callable[
        [Path, str, object, dict[str, str]], tuple[int, str, str]
    ] | None = None,
) -> int:
    if argv == ["capabilities"]:
        _write_json(stdout, capabilities())
        return 0
    if argv == ["config", "path"]:
        resolution = resolve_private_config(
            platform_name=sys.platform if platform_name is None else platform_name,
            environ=environ,
            home=Path.home() if home is None else home,
        )
        _write_json(
            stdout,
            {
                "schema_version": "1",
                "config": _config_metadata(resolution),
            },
        )
        return 0
    if argv == ["config", "check"]:
        resolution = resolve_private_config(
            platform_name=sys.platform if platform_name is None else platform_name,
            environ=environ,
            home=Path.home() if home is None else home,
        )
        try:
            config = _validate_config(_read_json_file(Path(resolution["path"])))
        except InputError as error:
            return _write_input_error(error, stdout, stderr)
        metadata = _config_metadata(resolution)
        metadata["content_schema_version"] = config["schema_version"]
        metadata["schema_migration"] = {
            "target_schema_version": "2",
            "recommended": config["schema_version"] == "1",
            "automatic": False,
        }
        _write_json(stdout, {"schema_version": "2", "config": metadata})
        _print_config_warnings(resolution, stderr)
        print("私人通勤設定有效。", file=stderr)
        return 0
    if argv and argv[0] == "plan":
        config_argument: str | None = None
        config_resolution: dict[str, object] | None = None
        if len(argv) == 3 and argv[1] == "--config":
            config_argument = argv[2]
        elif len(argv) != 1:
            return _write_usage_error(stdout, stderr)
        try:
            request_value = _read_json(stdin, "plan request")
            effective_home = Path.home() if home is None else home
            effective_cwd = Path.cwd() if cwd is None else cwd
            effective_platform = sys.platform if platform_name is None else platform_name
            if config_argument:
                config_path = Path(config_argument)
            else:
                config_resolution = resolve_private_config(
                    platform_name=effective_platform,
                    environ=environ,
                    home=effective_home,
                )
                config_path = Path(config_resolution["path"])
            config_value = _read_json_file(config_path)
            commute_skill_dir = Path(__file__).resolve().parents[1]
            dependency_path = discover_google_routes(
                environ=environ,
                commute_skill_dir=commute_skill_dir,
                cwd=effective_cwd,
                home=effective_home,
            )
            runner = _run_google_routes if dependency_runner is None else dependency_runner
            exit_code, dependency_stdout, _ = _call_dependency(
                runner, dependency_path, "capabilities", None, dict(environ)
            )
            if exit_code != 0:
                raise InputError(
                    "GOOGLE_ROUTES_INCOMPATIBLE",
                    "google-routes capabilities 執行失敗。請更新 google-routes："
                    + INSTALL_COMMAND,
                )
            try:
                dependency_capabilities = json.loads(dependency_stdout)
            except json.JSONDecodeError as exc:
                raise InputError(
                    "GOOGLE_ROUTES_INCOMPATIBLE",
                    "google-routes capabilities 未回傳有效 JSON。請更新 google-routes："
                    + INSTALL_COMMAND,
                ) from exc
            dependency = validate_google_routes_capabilities(
                dependency_capabilities, dependency_path
            )
            plan = build_plan(
                request_value,
                config_value,
                dependency,
                now=datetime.now(timezone.utc) if now is None else now,
            )
        except InputError as error:
            return _write_input_error(error, stdout, stderr)
        _write_json(stdout, plan)
        if config_resolution is not None:
            _print_config_warnings(config_resolution, stderr)
        print(
            "計畫已建立，不會呼叫 Routes API："
            f"{plan['preview']['request_count']} 筆 request。",
            file=stderr,
        )
        return 0
    if argv and argv[0] == "run":
        try:
            output_argument, confirmed_plan_id = _parse_run_arguments(argv[1:])
            effective_home = Path.home() if home is None else home
            effective_cwd = Path.cwd() if cwd is None else cwd
            effective_platform = sys.platform if platform_name is None else platform_name
            effective_now = datetime.now(timezone.utc) if now is None else now
            plan = validate_execution_plan(
                _read_json(stdin, "execution plan"), now=effective_now
            )
            preview = _require_object(plan["preview"], "$.preview")
            if preview.get("confirmation_required") is True:
                if confirmed_plan_id != plan["plan_id"]:
                    raise InputError(
                        "PLAN_CONFIRMATION_REQUIRED",
                        "request 數超過門檻；請以 --confirm-plan-id 確認同一個 plan_id",
                        "$.plan_id",
                    )
            dependency = _require_object(plan["dependency"], "$.dependency")
            dependency_path = Path(
                _nonempty_string(dependency.get("path"), "$.dependency.path")
            )
            resolved_dependency_path = discover_google_routes(
                environ=environ,
                commute_skill_dir=Path(__file__).resolve().parents[1],
                cwd=effective_cwd,
                home=effective_home,
            )
            if resolved_dependency_path != dependency_path.resolve():
                raise InputError(
                    "PLAN_DEPENDENCY_CHANGED",
                    "目前解析的 google-routes 路徑與 plan 不同；請重新執行 plan",
                    "$.dependency.path",
                )
            dependency_path = resolved_dependency_path
            runner = _run_google_routes if dependency_runner is None else dependency_runner
            environment = dict(environ)
            cap_exit, cap_stdout, _ = _call_dependency(
                runner, dependency_path, "capabilities", None, environment
            )
            if cap_exit != 0:
                raise InputError(
                    "GOOGLE_ROUTES_INCOMPATIBLE",
                    "google-routes capabilities 執行失敗；請重新執行 plan",
                    "$.dependency",
                )
            try:
                current_capabilities = json.loads(cap_stdout)
            except json.JSONDecodeError as exc:
                raise InputError(
                    "GOOGLE_ROUTES_INCOMPATIBLE",
                    "google-routes capabilities 未回傳有效 JSON",
                    "$.dependency",
                ) from exc
            current_dependency = validate_google_routes_capabilities(
                current_capabilities, dependency_path
            )
            if current_dependency != dependency:
                raise InputError(
                    "PLAN_DEPENDENCY_CHANGED",
                    "google-routes 能力或路徑已改變；請重新執行 plan",
                    "$.dependency",
                )
            private_paths = default_private_paths(
                platform_name=effective_platform,
                environ=environ,
                home=effective_home,
            )
            query = _route_query_from_plan(plan)
            query_exit, query_stdout, _ = _call_dependency(
                runner, dependency_path, "query", query, environment
            )
            if query_exit == 2:
                # google-routes rejects input and credentials before any HTTP call.
                raise InputError(
                    "GOOGLE_ROUTES_EXECUTION_FAILED",
                    "google-routes query 拒絕執行（"
                    + _dependency_error_code(query_stdout)
                    + "）；未呼叫 Google API",
                    "$dependency",
                )
        except InputError as error:
            return _write_input_error(error, stdout, stderr)
        try:
            result = _finish_paid_run(
                plan,
                query_exit,
                query_stdout,
                output_dir=Path(output_argument) if output_argument else private_paths["reports"],
                ledger_path=private_paths["ledger"],
                now=effective_now,
            )
        except InputError as error:
            return _write_billed_error(error, stdout, stderr)
        _write_json(stdout, result)
        print(
            "通勤分析完成："
            f"{result['request_summary']['success']} 成功、"
            f"{result['request_summary']['degraded']} 降級、"
            f"{result['request_summary']['failed']} 失敗。",
            file=stderr,
        )
        return {"success": 0, "partial_success": 3, "failure": 4}[str(result["status"])]
    return _write_usage_error(stdout, stderr)


def _finish_paid_run(
    plan: Mapping[str, object],
    query_exit: int,
    query_stdout: str,
    *,
    output_dir: Path,
    ledger_path: Path,
    now: datetime,
) -> dict[str, object]:
    """Record usage first; everything after google-routes may already be billed."""
    route_result: object = None
    if query_exit in {0, 3, 4}:
        try:
            route_result = json.loads(query_stdout)
        except json.JSONDecodeError:
            route_result = None
    append_usage_ledger(plan, route_result, ledger_path=ledger_path, now=now)
    if route_result is None:
        raise InputError(
            "GOOGLE_ROUTES_EXECUTION_FAILED",
            "google-routes query 中途失敗，未回傳可分析結果",
            "$dependency",
        )
    analysis = analyze_route_results(plan, route_result, now=now)
    outputs = write_private_outputs(analysis, plan, output_dir=output_dir, now=now)
    outputs["usage_ledger"] = str(ledger_path.resolve())
    return {**analysis, "outputs": outputs}


def _parse_run_arguments(arguments: list[str]) -> tuple[str | None, str | None]:
    output_dir: str | None = None
    confirmed_plan_id: str | None = None
    index = 0
    while index < len(arguments):
        option = arguments[index]
        if option not in {"--output-dir", "--confirm-plan-id"} or index + 1 >= len(arguments):
            raise InputError("USAGE_ERROR", "run 參數無效", "$command")
        value = arguments[index + 1]
        if option == "--output-dir":
            if output_dir is not None:
                raise InputError("USAGE_ERROR", "--output-dir 不得重複", "$command")
            output_dir = value
        else:
            if confirmed_plan_id is not None:
                raise InputError("USAGE_ERROR", "--confirm-plan-id 不得重複", "$command")
            confirmed_plan_id = value
        index += 2
    return output_dir, confirmed_plan_id


def _write_input_error(error: InputError, stdout: TextIO, stderr: TextIO) -> int:
    _write_json(
        stdout,
        {
            "schema_version": "1",
            "error": {
                "code": error.code,
                "path": error.path,
                "message": error.message,
            },
        },
    )
    print(f"輸入或設定錯誤：{error.code}（{error.path}）。", file=stderr)
    return 2


def _write_billed_error(error: InputError, stdout: TextIO, stderr: TextIO) -> int:
    """A failure after google-routes ran: requests may be billed, so do not just rerun."""
    _write_json(
        stdout,
        {
            "schema_version": "1",
            "error": {
                "code": error.code,
                "path": error.path,
                "message": error.message
                + "；已呼叫 Google Routes API，可能已計費，用量已記入 usage ledger，請勿直接重跑",
                "billed": True,
            },
        },
    )
    print(
        f"已呼叫付費 API 後失敗：{error.code}（{error.path}）。請先檢查原因，不要直接重跑。",
        file=stderr,
    )
    return BILLED_FAILURE_EXIT_CODE


def _write_usage_error(stdout: TextIO, stderr: TextIO) -> int:
    _write_json(
        stdout,
        {
            "schema_version": "1",
            "error": {
                "code": "USAGE_ERROR",
                "path": "$command",
                "message": (
                    "用法：commute_analyzer.py capabilities | config path | "
                    "config check | plan [--config PATH] | run"
                ),
            },
        },
    )
    print("請指定 capabilities、config path、config check、plan 或 run。", file=stderr)
    return 2


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="strict")
    return run_cli(
        sys.argv[1:],
        stdin=sys.stdin,
        stdout=sys.stdout,
        stderr=sys.stderr,
        environ=os.environ,
    )


if __name__ == "__main__":
    raise SystemExit(main())
