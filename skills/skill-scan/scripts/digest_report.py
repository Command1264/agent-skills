"""Condense a SkillSpector JSON report into a triage digest.

Reads the report written by ``skillspector scan ... --format json``, groups findings by
rule and file, attaches numbered source context from the scanned directory, and prints
one JSON object (schema ``skill-scan-digest/v1``) on stdout. Errors go to stderr with
exit code 2. Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

# python -I leaves the script folder off sys.path.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import skill_i18n  # noqa: E402

SCHEMA = "skill-scan-digest/v1"
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")
RANK = {name: index for index, name in enumerate(SEVERITIES)}
MAX_CONTEXT_LOCATIONS = 5
MAX_LINE_CHARS = 300
DEFAULT_LOCALE = "zh-TW"
# Earliest date a major version may switch the default locale to en (#108, docs/agents/release.md).
DEFAULT_LOCALE_CHANGE_NOT_BEFORE = "2027-02-02"
MESSAGES = skill_i18n.Messages(Path(__file__).resolve().parent.parent / "locales", DEFAULT_LOCALE)
_t = MESSAGES.text


class DigestError(Exception):
    """A problem the caller can fix; printed as one line on stderr."""


def _severity(value: Any) -> str:
    text = str(value or "").upper()
    return text if text in RANK else "INFO"


def _load_report(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise DigestError(_t("error.read_report", path=path, reason=exc)) from exc
    try:
        report = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DigestError(_t("error.not_json", path=path, reason=exc.msg, line=exc.lineno)) from exc
    if not isinstance(report, dict) or not isinstance(report.get("issues"), list):
        raise DigestError(_t("error.missing_issues", path=path))
    return report


def _occurrence_lines(issue: dict[str, Any]) -> list[tuple[str, int]]:
    places: list[tuple[str, int]] = []
    occurrences = issue.get("occurrences") or [issue.get("location") or {}]
    for occ in occurrences:
        if not isinstance(occ, dict):
            continue
        file = occ.get("file")
        line = occ.get("start_line")
        if isinstance(file, str) and file:
            places.append((file, line if isinstance(line, int) and line > 0 else 0))
    return places


def _resolve_inside(root: Path, relative: str) -> Path | None:
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def _clip(text: str, match: str) -> str:
    """Shorten a long line, keeping the matched text visible when possible."""
    if len(text) <= MAX_LINE_CHARS:
        return text
    index = text.find(match) if match else -1
    if index < 0:
        return text[:MAX_LINE_CHARS] + "…"
    start = max(0, index + len(match) // 2 - MAX_LINE_CHARS // 2)
    end = min(len(text), start + MAX_LINE_CHARS)
    start = max(0, end - MAX_LINE_CHARS)
    return ("…" if start > 0 else "") + text[start:end] + ("…" if end < len(text) else "")


def _context(
    root: Path, file: str, lines: list[int], radius: int, match: str
) -> tuple[list[dict[str, Any]], str | None]:
    target = _resolve_inside(root, file)
    if target is None:
        return [], "path resolves outside the scanned root; context not read"
    if not target.is_file():
        return [], "file not found under the scanned root"
    try:
        source = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return [], f"file could not be read: {exc}"
    blocks: list[dict[str, Any]] = []
    for line in [n for n in lines if n > 0][:MAX_CONTEXT_LOCATIONS]:
        start = max(1, line - radius)
        end = min(len(source), line + radius)
        text = [{"n": n, "text": _clip(source[n - 1], match)} for n in range(start, end + 1)]
        blocks.append({"line": line, "text": text})
    return blocks, None


def build_digest(report: dict[str, Any], root: Path, radius: int, min_severity: str) -> dict[str, Any]:
    counts = {name: 0 for name in SEVERITIES}
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for issue in report["issues"]:
        if not isinstance(issue, dict):
            continue
        severity = _severity(issue.get("severity"))
        rule = str(issue.get("id") or "UNKNOWN")
        places = _occurrence_lines(issue) or [("", 0)]
        file = places[0][0]
        key = (rule, file)
        if key not in groups:
            counts[severity] += 1
            groups[key] = {
                "rule": rule,
                "severity": severity,
                "confidence": issue.get("confidence"),
                "category": issue.get("category"),
                "pattern": issue.get("pattern"),
                "file": file,
                "match": str(issue.get("finding") or "")[:MAX_LINE_CHARS],
                "lines": set(),
            }
        group = groups[key]
        if RANK[severity] < RANK[group["severity"]]:
            counts[group["severity"]] -= 1
            counts[severity] += 1
            group["severity"] = severity
        group["lines"].update(line for place_file, line in places if place_file == file and line > 0)

    findings: list[dict[str, Any]] = []
    omitted = 0
    for group in sorted(groups.values(), key=lambda g: (RANK[g["severity"]], g["file"], g["rule"])):
        if RANK[group["severity"]] > RANK[min_severity]:
            omitted += 1
            continue
        group["lines"] = sorted(group["lines"])
        if group["file"]:
            context, note = _context(root, group["file"], group["lines"], radius, group["match"])
        else:
            context, note = [], "no file"
        group["context"] = context
        if note:
            group["context_note"] = note
        findings.append(group)

    completeness = report.get("analysis_completeness") or {}
    metadata = report.get("metadata") or {}
    risk = report.get("risk_assessment") or {}
    return {
        "schema": SCHEMA,
        "skill": (report.get("skill") or {}).get("name"),
        "skillspector_version": metadata.get("skillspector_version"),
        "llm_requested": metadata.get("llm_requested"),
        "execution_successful": report.get("execution_successful"),
        "risk": {key: risk.get(key) for key in ("score", "severity", "recommendation")},
        "completeness": {
            key: completeness.get(key)
            for key in (
                "coverage_percent",
                "is_complete",
                "status",
                "partially_inspected_files",
                "entirely_uninspected_files",
                "limitations",
            )
        },
        "counts": counts,
        "omitted_below_min_severity": omitted,
        "findings": findings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=_t("help.description"))
    parser.add_argument("report", type=Path, help=_t("help.report"))
    parser.add_argument("--root", type=Path, required=True, help=_t("help.root"))
    parser.add_argument("--context", type=int, default=2, help=_t("help.context"))
    parser.add_argument(
        "--min-severity",
        type=str.upper,
        choices=SEVERITIES,
        default="INFO",
        help=_t("help.min_severity"),
    )
    # Already removed by split_locale_option; declared so --help lists it.
    parser.add_argument("--locale", metavar="TAG", help=_t("help.locale"))
    return parser


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    arguments, locale_option, locale_error = skill_i18n.split_locale_option(
        sys.argv[1:] if argv is None else argv
    )
    requested = skill_i18n.requested_locale(locale_option, os.environ)
    MESSAGES.select(requested, lambda message: print(message, file=sys.stderr))
    if not requested:
        print(_t("locale.default_changing", date=DEFAULT_LOCALE_CHANGE_NOT_BEFORE), file=sys.stderr)
    try:
        if locale_error is not None:
            raise DigestError(_t("error.locale_missing_value"))
        args = build_parser().parse_args(arguments)
        if not args.root.is_dir():
            raise DigestError(_t("error.root_not_dir", root=args.root))
        if args.context < 0:
            raise DigestError(_t("error.context_negative"))
        report = _load_report(args.report)
        digest = build_digest(report, args.root.resolve(), args.context, args.min_severity)
    except DigestError as exc:
        print(f"digest_report: {exc}", file=sys.stderr)
        return 2
    finally:
        MESSAGES.select(None)
    json.dump(digest, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
