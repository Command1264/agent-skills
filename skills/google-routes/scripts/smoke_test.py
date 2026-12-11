#!/usr/bin/env python3
"""Run a deliberately bounded and redacted real Google Routes smoke test."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Mapping, TextIO

# Let sibling modules import when this file is loaded by path or run with
# python -I, which leaves the script directory off sys.path.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import google_routes
import google_routes_credentials
import skill_i18n
from google_routes_messages import MESSAGES, _t


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--confirm-billable-smoke",
        action="store_true",
        help="Explicitly allow at most two billable Compute Routes requests",
    )
    parser.add_argument("--locale", help="Message language, for example en or zh-TW")
    parser.add_argument("input", type=Path, help="Private query envelope outside the repository")
    return parser.parse_args(argv)


def run(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] = os.environ,
    credential_path: Path | None = None,
    platform_name: str | None = None,
    home: Path | None = None,
    transport: google_routes.Transport | None = None,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
) -> int:
    arguments = parse_args(argv)
    MESSAGES.select(
        skill_i18n.requested_locale(arguments.locale, environ),
        lambda message: print(message, file=stderr),
    )
    try:
        return _run_smoke(
            arguments,
            environ=environ,
            credential_path=credential_path,
            platform_name=platform_name,
            home=home,
            transport=transport,
            stdout=stdout,
            stderr=stderr,
        )
    finally:
        MESSAGES.select(None)


def _run_smoke(
    arguments: argparse.Namespace,
    *,
    environ: Mapping[str, str],
    credential_path: Path | None,
    platform_name: str | None,
    home: Path | None,
    transport: google_routes.Transport | None,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    if not arguments.confirm_billable_smoke:
        print(_t("smoke.confirm_required"), file=stderr)
        return 2
    try:
        payload = json.loads(arguments.input.read_text(encoding="utf-8-sig"))
        validated = google_routes.validate_batch(payload)
    except (OSError, ValueError) as error:
        # ValueError covers JSONDecodeError, UnicodeDecodeError and InputError.
        print(_t("smoke.invalid_input", error_type=type(error).__name__), file=stderr)
        return 2
    requests = validated["requests"]
    modes = [item["travel_mode"] for item in requests]
    if len(requests) > 2 or any(modes.count(mode) > 1 for mode in set(modes)):
        print(_t("smoke.too_many"), file=stderr)
        return 2
    resolved_credential_path = credential_path or google_routes_credentials.default_credentials_path(
        platform_name=sys.platform if platform_name is None else platform_name,
        environ=environ,
        home=Path.home() if home is None else home,
    )
    try:
        stored = google_routes_credentials.load_credentials(
            path=resolved_credential_path,
            environ=environ,
        )
    except google_routes_credentials.CredentialError as error:
        print(_t("smoke.credential_error", code=error.code, path=error.path), file=stderr)
        return 2
    # The release smoke authorization is a hard cap on actual HTTP calls, so each
    # selected mode gets exactly one attempt even though normal queries retry.
    print(
        _t(
            "smoke.about_to_send",
            count=len(requests),
            modes=_t("list.separator").join(str(mode) for mode in modes),
        ),
        file=stderr,
    )
    # Already validated above; its output has no confirmed_request_count to validate again.
    result, exit_code = google_routes._execute_validated(
        validated,
        api_key=stored.api_key,
        transport=transport,
        max_retries=0,
    )
    evidence = {
        "schema_version": google_routes.SCHEMA_VERSION,
        "smoke_test": {
            "skill_version": google_routes.SKILL_VERSION,
            "status": result["status"],
            "request_count": len(requests),
            "results": [_evidence_item(item) for item in result["results"]],
        },
    }
    json.dump(evidence, stdout, ensure_ascii=False, separators=(",", ":"))
    stdout.write("\n")
    return exit_code


def _evidence_item(item: Mapping[str, object]) -> dict[str, object]:
    evidence: dict[str, object] = {
        "request_id": item["request_id"],
        "travel_mode": item["travel_mode"],
        "status": item["status"],
        "attempts": item["attempts"],
    }
    error = item.get("error")
    if isinstance(error, dict):
        # Only the code and HTTP status: provider messages may echo request content.
        evidence["error_code"] = error.get("code")
        if "http_status" in error:
            evidence["http_status"] = error["http_status"]
    return evidence


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
