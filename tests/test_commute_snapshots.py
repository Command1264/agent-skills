"""Safety net for splitting commute_analyzer.py into modules (#58).

These snapshots pin outputs that must not change while code only moves:
the plan built from v1 inputs (including plan_id), the Markdown report,
and the names other code loads from the entry module.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "commute-analyzer" / "scripts"
EXAMPLES = ROOT / "skills" / "commute-analyzer" / "examples"
FIXTURES = ROOT / "tests" / "fixtures" / "commute-analyzer"
SPEC = importlib.util.spec_from_file_location(
    "commute_analyzer_snapshot", SCRIPTS / "commute_analyzer.py"
)
assert SPEC is not None and SPEC.loader is not None
commute_analyzer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(commute_analyzer)

FIXED_NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)

# Names that tests, smoke_test.py and other callers load from the entry module.
ENTRY_NAMES = [
    "SKILL_VERSION",
    "InputError",
    "run_cli",
    "main",
    "capabilities",
    "build_plan",
    "validate_execution_plan",
    "discover_google_routes",
    "validate_google_routes_capabilities",
    "analyze_route_results",
    "write_private_outputs",
    "append_usage_ledger",
    "default_private_paths",
    "legacy_windows_private_paths",
    "resolve_private_config",
    "_content_id",
    "_run_google_routes",
    "_call_dependency",
    "_require_object",
    "_nonempty_string",
]


def _v2_dependency() -> dict[str, object]:
    return {
        "path": "/opt/skills/google-routes",
        "skill_version": "2.2.0",
        "cli_contract_version": "2.0.0",
        "schema_version": "2",
        "travel_modes": ["DRIVE", "TWO_WHEELER"],
        "output_profile": "itinerary_summary",
        "itinerary_limits": {
            "minimum_points": 2,
            "maximum_points": 12,
            "maximum_intermediate_waypoints": 10,
            "waypoint_order": "fixed",
        },
    }


def _plan_from_v1_examples() -> dict[str, object]:
    config = json.loads((EXAMPLES / "config.json").read_text(encoding="utf-8"))
    request = json.loads((EXAMPLES / "plan-request.json").read_text(encoding="utf-8"))
    return commute_analyzer.build_plan(request, config, _v2_dependency(), now=FIXED_NOW)


def _markdown_for_v2_example() -> str:
    plan = json.loads((EXAMPLES / "plan-v2.json").read_text(encoding="utf-8"))
    analysis = json.loads((EXAMPLES / "result-v2.json").read_text(encoding="utf-8"))
    del analysis["outputs"]
    with tempfile.TemporaryDirectory() as directory:
        outputs = commute_analyzer.write_private_outputs(
            analysis, plan, output_dir=Path(directory), now=FIXED_NOW
        )
        return Path(outputs["markdown_report"]).read_text(encoding="utf-8")


class SnapshotTests(unittest.TestCase):
    def test_plan_from_v1_inputs_matches_snapshot(self) -> None:
        expected = json.loads(
            (FIXTURES / "plan-from-v1-inputs.json").read_text(encoding="utf-8")
        )

        self.assertEqual(_plan_from_v1_examples(), expected)

    def test_markdown_report_matches_snapshot(self) -> None:
        expected = (FIXTURES / "report-v2.md").read_text(encoding="utf-8")

        self.assertEqual(_markdown_for_v2_example(), expected)

    def test_entry_module_exports_names_callers_use(self) -> None:
        missing = [name for name in ENTRY_NAMES if not hasattr(commute_analyzer, name)]

        self.assertEqual(missing, [])

    def test_entry_runs_in_isolated_mode(self) -> None:
        # python -I drops the script directory from sys.path; sibling modules
        # must still import.
        completed = subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / "commute_analyzer.py"), "capabilities"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout)["skill_version"], commute_analyzer.SKILL_VERSION
        )


def regenerate() -> None:
    """Rewrite the snapshots from the current code. Only for intended changes."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "plan-from-v1-inputs.json").write_text(
        json.dumps(_plan_from_v1_examples(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (FIXTURES / "report-v2.md").write_text(
        _markdown_for_v2_example(), encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--regenerate"]:
        regenerate()
    else:
        unittest.main()
