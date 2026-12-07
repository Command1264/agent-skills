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

import skill_i18n
from commute_messages import DEFAULT_LOCALE, MESSAGES, _t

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
    REQUIRED_GOOGLE_ROUTES,
    _call_dependency,
    _dependency_error_code,
    _run_google_routes,
    discover_google_routes,
    validate_google_routes_capabilities,
    verify_dependency,
    verify_planned_dependency,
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
    is_within,
    legacy_windows_private_paths,
    migrate_legacy_windows_data,
    public_source_boundary,
    require_private_output_dir,
    resolve_private_config,
    write_private_outputs,
)


SKILL_VERSION = "2.4.0"
# Earliest date a major version may switch the default locale to en (#108, docs/agents/release.md).
DEFAULT_LOCALE_CHANGE_NOT_BEFORE = "2027-02-02"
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
            "config migrate",
            "plan",
            "run",
        ],
        "required_google_routes": _required_google_routes_summary(),
        "default_weeks": 1,
        "default_weekdays": [1, 2, 3, 4, 5],
        "default_travel_modes": ["TWO_WHEELER", "DRIVE"],
        "default_confirmation_threshold": 20,
        "maximum_confirmation_threshold": MAXIMUM_CONFIRMATION_THRESHOLD,
        "maximum_plan_requests": MAXIMUM_PLAN_REQUESTS,
        "locales": MESSAGES.available(),
        "default_locale": DEFAULT_LOCALE,
    }


def _required_google_routes_summary() -> dict[str, object]:
    required = REQUIRED_GOOGLE_ROUTES
    return {
        "skill_major": required["skill_major"],
        "cli_contract_major": required["cli_contract_major"],
        "schema_version": required["schema_version"],
        "output_profile": required["output_profile"],
        **required["itinerary_limits"],
        "max_retries": required["max_retries"],
        "unconfirmed_request_limit": required["unconfirmed_request_limit"],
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
    home: Path | None = None,
    platform_name: str | None = None,
    **options: object,
) -> int:
    arguments, locale_option, locale_error = skill_i18n.split_locale_option(argv)
    requested = skill_i18n.requested_locale(locale_option, environ) or _config_locale(
        arguments, environ=environ, home=home, platform_name=platform_name
    )
    selected = MESSAGES.select(requested, lambda message: print(message, file=stderr))
    if not requested:
        print(_t("locale.default_changing", date=DEFAULT_LOCALE_CHANGE_NOT_BEFORE), file=stderr)
    # google-routes shows its own messages in the same language and does not repeat the notice.
    environ = {**environ, skill_i18n.LOCALE_ENVIRONMENT_VARIABLE: selected}
    try:
        if locale_error is not None:
            return _write_usage_error(stdout, stderr, _t("cli.locale_missing_value"))
        return _run_command(
            arguments,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            environ=environ,
            home=home,
            platform_name=platform_name,
            **options,
        )
    finally:
        # Functions called directly after run_cli() (tests, smoke) get the default.
        MESSAGES.select(None)


def _config_locale(
    arguments: list[str],
    *,
    environ: Mapping[str, str],
    home: Path | None,
    platform_name: str | None,
) -> str | None:
    """The config v2 locale, if a config can be read; never raises."""
    try:
        if len(arguments) == 3 and arguments[:2] == ["plan", "--config"]:
            path = Path(arguments[2])
        else:
            path = Path(
                resolve_private_config(
                    platform_name=sys.platform if platform_name is None else platform_name,
                    environ=environ,
                    home=Path.home() if home is None else home,
                )["path"]
            )
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if isinstance(value, dict) and value.get("schema_version") == "2":
        locale = value.get("locale")
        if isinstance(locale, str) and locale:
            return locale
    return None


def _run_command(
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
        print(_t("cli.config_valid"), file=stderr)
        return 0
    if argv == ["config", "migrate"]:
        try:
            migration = migrate_legacy_windows_data(
                platform_name=sys.platform if platform_name is None else platform_name,
                environ=environ,
                home=Path.home() if home is None else home,
            )
        except InputError as error:
            return _write_input_error(error, stdout, stderr)
        _write_json(stdout, {"schema_version": "2", "migration": migration})
        _print_migration_summary(migration, stderr)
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
            dependency = verify_dependency(runner, dependency_path, environ)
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
            _t("cli.plan_created", count=plan["preview"]["request_count"]),
            file=stderr,
        )
        return 0
    if argv and argv[0] == "run":
        try:
            output_argument, confirmed_plan_id = _parse_run_arguments(argv[1:])
            if output_argument:
                # Checked before any paid request, not after.
                require_private_output_dir(Path(output_argument))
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
                        _t("cli.confirmation_required"),
                        "$.plan_id",
                    )
            dependency = _require_object(plan["dependency"], "$.dependency")
            runner = _run_google_routes if dependency_runner is None else dependency_runner
            environment = dict(environ)
            dependency_path = verify_planned_dependency(
                dependency,
                runner,
                discover_google_routes(
                    environ=environ,
                    commute_skill_dir=Path(__file__).resolve().parents[1],
                    cwd=effective_cwd,
                    home=effective_home,
                ),
                environment,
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
                    _t("cli.query_rejected", code=_dependency_error_code(query_stdout)),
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
                home=effective_home,
            )
        except InputError as error:
            return _write_billed_error(error, stdout, stderr)
        _write_json(stdout, result)
        print(
            _t(
                "cli.run_summary",
                success=result["request_summary"]["success"],
                degraded=result["request_summary"]["degraded"],
                failed=result["request_summary"]["failed"],
            ),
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
    home: Path,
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
            _t("cli.query_crashed"),
            "$dependency",
        )
    analysis = analyze_route_results(plan, route_result, now=now, home=home)
    outputs = write_private_outputs(analysis, plan, output_dir=output_dir, now=now)
    outputs["usage_ledger"] = str(ledger_path.resolve())
    return {**analysis, "outputs": outputs}


def _print_migration_summary(migration: Mapping[str, object], stderr: TextIO) -> None:
    if not migration["applicable"]:
        print(_t("cli.migration_not_applicable"), file=stderr)
        return
    files = migration["files"]
    assert isinstance(files, list)
    copied = sum(1 for item in files if item["status"] == "copied")
    skipped = sum(1 for item in files if item["status"] == "skipped_existing")
    print(
        _t("cli.migration_summary", copied=copied, skipped=skipped),
        file=stderr,
    )


def _parse_run_arguments(arguments: list[str]) -> tuple[str | None, str | None]:
    output_dir: str | None = None
    confirmed_plan_id: str | None = None
    index = 0
    while index < len(arguments):
        option = arguments[index]
        if option not in {"--output-dir", "--confirm-plan-id"} or index + 1 >= len(arguments):
            raise InputError("USAGE_ERROR", _t("cli.run_arguments_invalid"), "$command")
        value = arguments[index + 1]
        if option == "--output-dir":
            if output_dir is not None:
                raise InputError("USAGE_ERROR", _t("cli.output_dir_repeated"), "$command")
            output_dir = value
        else:
            if confirmed_plan_id is not None:
                raise InputError("USAGE_ERROR", _t("cli.confirm_plan_id_repeated"), "$command")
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
    print(_t("cli.input_error", code=error.code, path=error.path), file=stderr)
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
                + _t("cli.billed_suffix"),
                "billed": True,
            },
        },
    )
    print(
        _t("cli.billed_error", code=error.code, path=error.path),
        file=stderr,
    )
    return BILLED_FAILURE_EXIT_CODE


def _write_usage_error(
    stdout: TextIO, stderr: TextIO, message: str | None = None
) -> int:
    _write_json(
        stdout,
        {
            "schema_version": "1",
            "error": {
                "code": "USAGE_ERROR",
                "path": "$command",
                "message": _t("cli.usage") if message is None else message,
            },
        },
    )
    print(_t("cli.usage_hint") if message is None else message, file=stderr)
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
