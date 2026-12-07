"""Private paths, config location, reports and the usage ledger."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, TextIO
from commute_messages import _t

from commute_common import (
    InputError,
    _require_object,
)


SKILL_DIR = Path(__file__).resolve().parents[1]
# Earliest date a major version may stop reading the old AppData config (#84, docs/agents/release.md).
LEGACY_APPDATA_REMOVAL_NOT_BEFORE = "2027-02-02"


def public_source_boundary() -> Path:
    """The public repository holding this Skill, or the Skill folder when installed."""
    repository_candidate = SKILL_DIR.parent.parent
    if (repository_candidate / ".git").exists():
        return repository_candidate
    return SKILL_DIR


def is_within(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def require_private_output_dir(output_dir: Path) -> None:
    if is_within(output_dir, public_source_boundary()):
        raise InputError(
            "PRIVATE_OUTPUT_REQUIRED",
            _t("storage.output_dir_public"),
            "$command.output_dir",
        )


def default_private_paths(
    *, platform_name: str, environ: Mapping[str, str], home: Path
) -> dict[str, Path]:
    if platform_name == "win32":
        config_base = home / ".config"
        data_base = home / ".local" / "share"
    elif platform_name == "darwin":
        config_base = home / "Library" / "Application Support"
        data_base = config_base
    else:
        config_base = Path(environ.get("XDG_CONFIG_HOME", str(home / ".config")))
        data_base = Path(environ.get("XDG_DATA_HOME", str(home / ".local" / "share")))
    relative = Path("command1264-skills") / "commute-analyzer"
    config = Path(
        environ.get(
            "COMMUTE_ANALYZER_CONFIG",
            str(config_base / relative / "config.json"),
        )
    )
    data = data_base / relative
    return {
        "config": config,
        "data": data,
        "reports": data / "reports",
        "ledger": data / "usage.jsonl",
    }


def legacy_windows_private_paths(
    *, environ: Mapping[str, str], home: Path
) -> dict[str, Path]:
    config_base = Path(environ.get("APPDATA", str(home / "AppData" / "Roaming")))
    data_base = Path(environ.get("LOCALAPPDATA", str(home / "AppData" / "Local")))
    relative = Path("command1264-skills") / "commute-analyzer"
    data = data_base / relative
    return {
        "config": config_base / relative / "config.json",
        "data": data,
        "reports": data / "reports",
        "ledger": data / "usage.jsonl",
    }


def resolve_private_config(
    *, platform_name: str, environ: Mapping[str, str], home: Path
) -> dict[str, object]:
    default_environ = {
        key: value
        for key, value in environ.items()
        if key != "COMMUTE_ANALYZER_CONFIG"
    }
    default_path = default_private_paths(
        platform_name=platform_name,
        environ=default_environ,
        home=home,
    )["config"]
    override = environ.get("COMMUTE_ANALYZER_CONFIG")
    legacy_path = None
    if platform_name == "win32":
        legacy_path = legacy_windows_private_paths(environ=environ, home=home)["config"]
    if override:
        path = Path(override)
        source = "environment_override"
        migration_required = False
        warnings: list[dict[str, str]] = []
    elif default_path.is_file() or legacy_path is None or not legacy_path.is_file():
        path = default_path
        source = "cross_runtime_default"
        migration_required = False
        warnings = []
    else:
        path = legacy_path
        source = "legacy_windows_appdata"
        migration_required = True
        warnings = [
            {
                "code": "legacy_windows_appdata_path",
                "message": _t("storage.legacy_config", date=LEGACY_APPDATA_REMOVAL_NOT_BEFORE),
            }
        ]
    return {
        "path": path,
        "default_path": default_path,
        "source": source,
        "configured": path.is_file(),
        "migration_required": migration_required,
        "legacy_path": legacy_path,
        "warnings": warnings,
    }


def migrate_legacy_windows_data(
    *, platform_name: str, environ: Mapping[str, str], home: Path
) -> dict[str, object]:
    """Copy config, usage ledger and reports from the pre-1.1 Windows AppData paths.

    Runs inside Python so it sees the same files as the CLI (MSIX packaged Python
    redirects AppData per package). Existing targets are never overwritten and the
    legacy files are kept for the user to delete.
    """
    if platform_name != "win32":
        return {"applicable": False, "files": []}
    legacy = legacy_windows_private_paths(environ=environ, home=home)
    target = default_private_paths(
        platform_name=platform_name,
        environ={k: v for k, v in environ.items() if k != "COMMUTE_ANALYZER_CONFIG"},
        home=home,
    )
    pairs = [
        ("config", legacy["config"], target["config"]),
        ("usage_ledger", legacy["ledger"], target["ledger"]),
    ]
    if legacy["reports"].is_dir():
        pairs.extend(
            ("report", source, target["reports"] / source.name)
            for source in sorted(legacy["reports"].iterdir())
            if source.is_file()
        )
    files = []
    for kind, source, destination in pairs:
        if not source.is_file():
            status = "missing"
        elif _copy_without_overwrite(source, destination):
            status = "copied"
        else:
            status = "skipped_existing"
        files.append(
            {
                "kind": kind,
                "source": str(source),
                "target": str(destination),
                "status": status,
            }
        )
    return {"applicable": True, "files": files}


def _copy_without_overwrite(source: Path, destination: Path) -> bool:
    """Copy unless the destination exists; return whether a copy was made."""
    if destination.exists():
        return False
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise _migration_error(source) from error
    try:
        with source.open("rb") as reader, destination.open("xb") as writer:
            shutil.copyfileobj(reader, writer)
    except FileExistsError:
        return False  # Created after the check; keep that file.
    except OSError as error:
        destination.unlink(missing_ok=True)
        raise _migration_error(source) from error
    return True


def _migration_error(source: Path) -> InputError:
    return InputError(
        "MIGRATION_FAILED",
        _t("storage.migration_failed", name=source.name),
        "$migration",
    )


def _config_metadata(resolution: Mapping[str, object]) -> dict[str, object]:
    return {
        "path": str(resolution["path"]),
        "default_path": str(resolution["default_path"]),
        "source": resolution["source"],
        "configured": resolution["configured"],
        "migration_required": resolution["migration_required"],
        "legacy_path": (
            str(resolution["legacy_path"])
            if resolution["legacy_path"] is not None
            else None
        ),
        "warnings": resolution["warnings"],
    }


def _print_config_warnings(
    resolution: Mapping[str, object], stderr: TextIO
) -> None:
    warnings = resolution.get("warnings")
    if not isinstance(warnings, list):
        return
    for warning in warnings:
        if not isinstance(warning, dict):
            continue
        print(
            f"Config warning [{warning.get('code')}]: {warning.get('message')}",
            file=stderr,
        )


def write_private_outputs(
    analysis: Mapping[str, object],
    plan: Mapping[str, object],
    *,
    output_dir: Path,
    now: datetime,
) -> dict[str, str]:
    try:
        _make_private_dir(output_dir)
        report_id = str(plan["plan_id"]).split(":", 1)[-1][:12]
        # One report per run: a rerun of the same plan adds a ledger line, so it must
        # not replace the earlier report.
        base = f"{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}-{report_id}"
        suffix = 1
        while True:
            stem = base if suffix == 1 else f"{base}-{suffix}"
            json_path = output_dir / f"{stem}.json"
            markdown_path = output_dir / f"{stem}.md"
            if not json_path.exists() and not markdown_path.exists():
                break
            suffix += 1
        _write_private_file(
            json_path, json.dumps(analysis, ensure_ascii=False, indent=2) + "\n"
        )
        _write_private_file(markdown_path, _render_markdown(analysis))
    except OSError as error:
        raise InputError(
            "PRIVATE_OUTPUT_FAILED",
            _t("storage.report_failed"),
            "$outputs",
        ) from error
    return {
        "json_report": str(json_path.resolve()),
        "markdown_report": str(markdown_path.resolve()),
    }


def append_usage_ledger(
    plan: Mapping[str, object],
    route_result: object,
    *,
    ledger_path: Path,
    now: datetime,
) -> None:
    """Append one usage line from google-routes' own result, before any analysis.

    Counts are null when google-routes returned no readable result (for example it
    crashed mid-batch); some requests may still have been billed.
    """
    preview = _require_object(plan.get("preview"), "$.preview")
    schedule = _require_object(plan.get("schedule"), "$.schedule")
    results = route_result.get("results") if isinstance(route_result, dict) else None
    counts: dict[str, int | None] = dict.fromkeys(
        ("actual_http_requests", "success", "degraded", "failed", "retries")
    )
    if isinstance(results, list):
        items = [item for item in results if isinstance(item, dict)]
        attempts = sum(
            item["attempts"] for item in items if type(item.get("attempts")) is int
        )
        counts = {
            "actual_http_requests": attempts,
            "success": sum(1 for item in items if item.get("status") == "success"),
            "degraded": sum(1 for item in items if item.get("status") == "degraded"),
            "failed": sum(
                1 for item in items if item.get("status") not in {"success", "degraded"}
            ),
            "retries": max(0, attempts - len(items)),
        }
    ledger_entry = {
        "schema_version": "2",
        "executed_at": now.isoformat(),
        "plan_id": plan["plan_id"],
        "planned_requests": preview["request_count"],
        **counts,
        "travel_modes": schedule["travel_modes"],
        "estimated_sku_requests": preview["estimated_sku_requests"],
    }
    try:
        _make_private_dir(ledger_path.parent)
        line = json.dumps(ledger_entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        descriptor = os.open(ledger_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(line)
        _restrict_to_owner(ledger_path, 0o600)
    except OSError as error:
        raise InputError(
            "PRIVATE_OUTPUT_FAILED",
            _t("storage.ledger_failed"),
            "$outputs.usage_ledger",
        ) from error


def _make_private_dir(path: Path) -> None:
    """Create path; on POSIX the folders created here are owner-only (0700)."""
    missing = [item for item in (path, *path.parents) if not item.exists()]
    path.mkdir(parents=True, exist_ok=True)
    for item in missing:
        _restrict_to_owner(item, 0o700)


def _write_private_file(path: Path, text: str) -> None:
    # O_EXCL: never replace an existing report. 0600 on POSIX; ignored on Windows.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    _restrict_to_owner(path, 0o600)


def _restrict_to_owner(path: Path, mode: int) -> None:
    # Creation modes are reduced by umask but never widened; chmod makes them exact
    # and also tightens a ledger created by an older version.
    if os.name != "nt":
        os.chmod(path, mode)


def _render_markdown(analysis: Mapping[str, object]) -> str:
    lines = [
        _t("report.title"),
        "",
        _t("report.disclaimer"),
        "",
    ]
    ranking = analysis.get("ranking")
    if isinstance(ranking, list) and ranking:
        lines.extend([_t("report.ranking_heading"), ""])
        for item in ranking:
            lines.append(
                _t(
                    "report.ranking_item",
                    rank=item["rank"],
                    label=_markdown_text(item["journey_label"]),
                    duration=_format_seconds(item["daily_round_trip_average_seconds"]),
                )
            )
        lines.append("")
    lines.extend([_t("report.journeys_heading"), ""])
    for journey in analysis.get("journeys", []):
        lines.extend([f"### {_markdown_text(journey['journey_label'])}", ""])
        if not journey["ranking_eligible"]:
            reasons = journey.get("ranking_exclusion_reasons", [])
            explanation = _t("list.separator").join(_reason_text(reason) for reason in reasons)
            lines.append(_t("report.excluded", reasons=explanation))
        for mode, mode_result in journey["modes"].items():
            if mode_result["complete"]:
                lines.append(_t("report.mode_complete", mode=mode))
            else:
                lines.append(_t("report.mode_incomplete", mode=mode))
            statistics_value = mode_result["statistics"]
            _append_markdown_statistics(lines, _t("report.outbound"), statistics_value["outbound"])
            _append_markdown_statistics(lines, _t("report.return"), statistics_value["return"])
            _append_markdown_statistics(
                lines, _t("report.daily_round_trip"), statistics_value["daily_round_trip"]
            )
            if mode_result["weekly_total_seconds"] is not None:
                lines.append(
                    _t("report.weekly_total", duration=_format_seconds(mode_result["weekly_total_seconds"]))
                )
                lines.append(
                    _t(
                        "report.four_week_estimate",
                        duration=_format_seconds(mode_result["four_week_month_estimate_seconds"]),
                    )
                )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _markdown_text(value: object) -> str:
    text = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return re.sub(r"([\\`*_[\]{}()#+\-.!|>])", r"\\\1", text)


def _append_markdown_statistics(
    lines: list[str], label: str, value: Mapping[str, object] | None
) -> None:
    if value is None:
        return
    lines.append(
        _t(
            "report.statistics",
            label=label,
            average=_format_seconds(value["average_seconds"]),
            median=_format_seconds(value["median_seconds"]),
            minimum=_format_seconds(value["minimum_seconds"]),
            maximum=_format_seconds(value["maximum_seconds"]),
        )
    )


def _format_seconds(value: int | float) -> str:
    minutes = float(value) / 60
    return _t("report.duration", seconds=value, minutes=f"{minutes:.1f}")


# ranking_exclusion_reasons stay in Traditional Chinese in the JSON result (data);
# only the Markdown report shows them in the selected language.
def _reason_text(reason: object) -> str:
    if reason == "未要求機車模式":
        return _t("report.reason.no_motorcycle")
    if reason == "機車必要樣本不完整":
        return _t("report.reason.motorcycle_incomplete")
    return str(reason)
