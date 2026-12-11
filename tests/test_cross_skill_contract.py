"""commute-analyzer and google-routes together, in one process (#74).

commute-analyzer's own tests use hand-made google-routes results. Here the real
google-routes CLI code answers every dependency call, with only the HTTP layer
replaced, so a change on either side that breaks the contract between them fails.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ROUTES_SCRIPTS = ROOT / "skills" / "google-routes" / "scripts"
COMMUTE = ROOT / "skills" / "commute-analyzer"
sys.path.insert(0, str(ROUTES_SCRIPTS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


google_routes = _load("google_routes_cross", ROUTES_SCRIPTS / "google_routes.py")
commute_analyzer = _load("commute_analyzer_cross", COMMUTE / "scripts" / "commute_analyzer.py")

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)
# Leg times that do not divide evenly and a route total that differs from the leg
# sum by one second, as Google rounds legs and totals separately.
LEG_SECONDS = (613, 607, 599)
LEG_METERS = (4321, 1234, 987)


class ProviderFake:
    """Answers Compute Routes like Google: one leg per stop, integer-second strings."""

    def __init__(self) -> None:
        self.calls = 0

    def send(self, url, headers, body, timeout_seconds):
        self.calls += 1
        leg_count = len(body.get("intermediates", [])) + 1
        legs = [
            {
                "distanceMeters": LEG_METERS[index],
                "duration": f"{LEG_SECONDS[index]}s",
                "staticDuration": f"{LEG_SECONDS[index] - 30}s",
            }
            for index in range(leg_count)
        ]
        total = sum(LEG_SECONDS[:leg_count])
        route = {
            "distanceMeters": sum(LEG_METERS[:leg_count]),
            "duration": f"{total + 1}s",
            "staticDuration": f"{total - 30 * leg_count}s",
            "legs": legs,
        }
        return google_routes.HttpResponse(200, {"routes": [route]}, {})


class InProcessGoogleRoutes:
    """A commute-analyzer dependency_runner that runs google-routes' run() directly."""

    def __init__(self, credential_path: Path) -> None:
        self.credential_path = credential_path
        self.provider = ProviderFake()
        self.commands: list[str] = []

    def __call__(self, skill_path, command, payload, environ):
        self.commands.append(command)
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = google_routes.run(
            [command],
            # Same ASCII-escaped JSON the real subprocess runner sends.
            stdin=io.StringIO("" if payload is None else json.dumps(payload, ensure_ascii=True)),
            stdout=stdout,
            stderr=stderr,
            environ={},
            transport=self.provider,
            platform_name="linux",
            credential_path=self.credential_path,
        )
        return exit_code, stdout.getvalue(), stderr.getvalue()


class CrossSkillContractTests(unittest.TestCase):
    def test_plan_and_run_through_real_google_routes_code(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            credential = root / "google-routes.toml"
            credential.write_text(
                'schema_version = "1"\napi_key = "test-key-not-real"\n', encoding="utf-8"
            )
            if os.name != "nt":
                credential.chmod(0o600)
            runner = InProcessGoogleRoutes(credential)
            common = {
                "environ": {},
                "home": root / "home",
                "platform_name": "linux",
                "now": NOW,
                "dependency_runner": runner,
            }

            plan_out = io.StringIO()
            plan_exit = commute_analyzer.run_cli(
                ["plan", "--config", str(COMMUTE / "examples" / "config-v2.json")],
                stdin=io.StringIO(
                    (COMMUTE / "examples" / "plan-request-v2.json").read_text(encoding="utf-8")
                ),
                stdout=plan_out,
                stderr=io.StringIO(),
                **common,
            )
            self.assertEqual(plan_exit, 0, plan_out.getvalue())
            plan = json.loads(plan_out.getvalue())

            run_out = io.StringIO()
            run_exit = commute_analyzer.run_cli(
                ["run", "--output-dir", str(root / "reports")],
                stdin=io.StringIO(json.dumps(plan)),
                stdout=run_out,
                stderr=io.StringIO(),
                **common,
            )
            result = json.loads(run_out.getvalue())

        self.assertEqual(run_exit, 0, result)
        self.assertEqual(runner.commands, ["capabilities", "capabilities", "query"])
        self.assertEqual(runner.provider.calls, plan["preview"]["request_count"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["request_summary"]["failed"], 0)

        samples = {
            sample["request_id"]: sample
            for journey in result["journeys"]
            for mode in journey["modes"].values()
            for sample in mode["samples"]
        }
        self.assertEqual(len(samples), plan["preview"]["request_count"])
        for planned in plan["samples"]:
            analyzed = samples[planned["request_id"]]
            leg_count = len(planned["points"]) - 1
            self.assertEqual(analyzed["status"], "success")
            self.assertEqual(analyzed["duration_seconds"], sum(LEG_SECONDS[:leg_count]) + 1)
            self.assertEqual(
                [leg["duration_seconds"] for leg in analyzed["legs"]],
                list(LEG_SECONDS[:leg_count]),
            )
            self.assertEqual(
                [leg["from_label"] for leg in analyzed["legs"]],
                [point["label"] for point in planned["points"][:-1]],
            )


    def test_confirmed_plan_above_twenty_requests_runs_through_google_routes(self) -> None:
        # Above 20 requests google-routes needs confirmed_request_count; the CLI used to
        # drop it while validating and then reject its own validated batch.
        request = json.loads(
            (COMMUTE / "examples" / "plan-request-v2.json").read_text(encoding="utf-8")
        )
        request.update({"weeks": 2, "weekdays": [1, 2, 3, 4, 5], "rate_limit_qpm": 3000})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            credential = root / "google-routes.toml"
            credential.write_text(
                'schema_version = "1"\napi_key = "test-key-not-real"\n', encoding="utf-8"
            )
            if os.name != "nt":
                credential.chmod(0o600)
            runner = InProcessGoogleRoutes(credential)
            common = {
                "environ": {},
                "home": root / "home",
                "platform_name": "linux",
                "now": NOW,
                "dependency_runner": runner,
            }
            plan_out = io.StringIO()
            plan_exit = commute_analyzer.run_cli(
                ["plan", "--config", str(COMMUTE / "examples" / "config-v2.json")],
                stdin=io.StringIO(json.dumps(request)),
                stdout=plan_out,
                stderr=io.StringIO(),
                **common,
            )
            self.assertEqual(plan_exit, 0, plan_out.getvalue())
            plan = json.loads(plan_out.getvalue())
            self.assertGreater(plan["preview"]["request_count"], 20)

            run_out = io.StringIO()
            run_exit = commute_analyzer.run_cli(
                ["run", "--output-dir", str(root / "reports"), "--confirm-plan-id", plan["plan_id"]],
                stdin=io.StringIO(json.dumps(plan)),
                stdout=run_out,
                stderr=io.StringIO(),
                **common,
            )
            result = json.loads(run_out.getvalue())

        self.assertEqual(run_exit, 0, result)
        self.assertEqual(runner.provider.calls, plan["preview"]["request_count"])
        self.assertEqual(result["request_summary"]["failed"], 0)

if __name__ == "__main__":
    unittest.main()
