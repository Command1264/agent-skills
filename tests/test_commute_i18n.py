"""User-message and report catalogs for commute-analyzer (#91).

Default output stays Traditional Chinese. ``--locale``, COMMUTE1264_SKILLS_LOCALE
and the optional config v2 ``locale`` select another catalog, in that order.
Codes, paths, JSON fields, plan_id and exit codes never change.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import string
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "commute-analyzer"
SCRIPTS = SKILL / "scripts"
LOCALES = SKILL / "locales"
EXAMPLES = SKILL / "examples"
sys.path.insert(0, str(SCRIPTS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


commute_analyzer = _load("commute_analyzer_i18n", SCRIPTS / "commute_analyzer.py")
import commute_messages  # noqa: E402
import commute_storage  # noqa: E402

CJK = re.compile(r"[　-〿一-鿿＀-￯]")
NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)
VARIABLE = "COMMAND1264_SKILLS_LOCALE"


def _catalog(tag: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{tag}.json").read_text(encoding="utf-8"))


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


class _Cli:
    """run_cli with a temporary private config and a recording dependency runner."""

    def __init__(self, test: unittest.TestCase, config: dict[str, object] | None) -> None:
        temporary = tempfile.TemporaryDirectory()
        test.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config_path = self.root / "config.json"
        if config is not None:
            self.config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        self.dependency_environ: list[dict[str, str]] = []

    def runner(self, skill_path, command, payload, environ):
        self.dependency_environ.append(dict(environ))
        return 1, "", "not installed"

    def run(self, argv, *, stdin_text: str = "", environ=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        merged = {"COMMUTE_ANALYZER_CONFIG": str(self.config_path), **(environ or {})}
        exit_code = commute_analyzer.run_cli(
            argv,
            stdin=io.StringIO(stdin_text),
            stdout=stdout,
            stderr=stderr,
            environ=merged,
            cwd=self.root,
            home=self.root / "home",
            platform_name="linux",
            now=NOW,
            dependency_runner=self.runner,
        )
        return exit_code, stdout.getvalue(), stderr.getvalue()


def _config(**extra: object) -> dict[str, object]:
    config = json.loads((EXAMPLES / "config-v2.json").read_text(encoding="utf-8"))
    config.update(extra)
    return config


class CatalogContentTests(unittest.TestCase):
    def test_catalogs_have_the_same_keys_and_placeholders(self) -> None:
        default = _catalog("zh-TW")
        english = _catalog("en")
        self.assertEqual(sorted(default), sorted(english))
        for key, template in default.items():
            self.assertEqual(_placeholders(template), _placeholders(english[key]), key)

    def test_english_catalog_has_no_chinese_text(self) -> None:
        for key, template in _catalog("en").items():
            self.assertIsNone(CJK.search(template), key)

    def test_every_key_in_code_exists_and_every_catalog_key_is_used(self) -> None:
        source = "\n".join(path.read_text(encoding="utf-8") for path in SCRIPTS.glob("*.py"))
        used = set(re.findall(r'_t\(\s*"([a-z0-9_.]+)"', source))
        used |= {"locale.unsupported", "locale.catalog_invalid"}
        self.assertEqual(sorted(used), sorted(_catalog("zh-TW")))

    def test_loader_is_identical_to_google_routes_copy(self) -> None:
        ours = (SCRIPTS / "skill_i18n.py").read_bytes()
        theirs = (ROOT / "skills" / "google-routes" / "scripts" / "skill_i18n.py").read_bytes()
        self.assertEqual(ours, theirs)


class LocaleSelectionTests(unittest.TestCase):
    def test_default_output_is_unchanged_traditional_chinese(self) -> None:
        cli = _Cli(self, _config())

        exit_code, _, stderr = cli.run(["config", "check"])

        self.assertEqual(exit_code, 0)
        self.assertIn("私人通勤設定有效。", stderr)

    def test_locale_option_switches_messages_but_not_codes(self) -> None:
        cli = _Cli(self, _config())
        for argv in (["--locale", "en", "frobnicate"], ["frobnicate", "--locale=en"]):
            with self.subTest(argv=argv):
                exit_code, stdout, stderr = cli.run(argv)

                self.assertEqual(exit_code, 2)
                error = json.loads(stdout)["error"]
                self.assertEqual(error["code"], "USAGE_ERROR")
                self.assertIsNone(CJK.search(error["message"]), error["message"])
                self.assertIsNone(CJK.search(stderr), stderr)

    def test_environment_variable_selects_locale(self) -> None:
        cli = _Cli(self, _config())

        exit_code, stdout, _ = cli.run(["plan"], stdin_text="[]", environ={VARIABLE: "en"})

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout)["error"]
        self.assertIsNone(CJK.search(error["message"]), error["message"])

    def test_config_locale_applies_and_option_wins(self) -> None:
        cli = _Cli(self, _config(locale="en"))

        _, _, english = cli.run(["config", "check"])
        _, _, chinese = cli.run(["--locale", "zh-TW", "config", "check"])
        _, _, environment = cli.run(["config", "check"], environ={VARIABLE: "zh-TW"})

        self.assertIsNone(CJK.search(english), english)
        self.assertIn("私人通勤設定有效。", chinese)
        self.assertIn("私人通勤設定有效。", environment)

    def test_run_reads_config_locale(self) -> None:
        cli = _Cli(self, _config(locale="en"))

        exit_code, stdout, _ = cli.run(["run"], stdin_text="{}")

        self.assertEqual(exit_code, 2)
        self.assertIsNone(CJK.search(json.loads(stdout)["error"]["message"]))

    def test_unreadable_config_does_not_block_locale_resolution(self) -> None:
        cli = _Cli(self, None)
        cli.config_path.write_text("{not json", encoding="utf-8")

        exit_code, stdout, _ = cli.run(["run"], stdin_text="{}")

        self.assertEqual(exit_code, 2)
        self.assertEqual(json.loads(stdout)["error"]["code"], "INVALID_PLAN")

    def test_invalid_config_locale_type_is_a_config_error(self) -> None:
        cli = _Cli(self, _config(locale=5))

        exit_code, stdout, _ = cli.run(["config", "check"])

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout)["error"]
        self.assertEqual(error["code"], "INVALID_CONFIG")
        self.assertEqual(error["path"], "$config.locale")

    def test_unsupported_config_locale_warns_and_uses_default(self) -> None:
        cli = _Cli(self, _config(locale="fr"))

        exit_code, _, stderr = cli.run(["config", "check"])

        self.assertEqual(exit_code, 0)
        self.assertIn("fr", stderr)
        self.assertIn("私人通勤設定有效。", stderr)

    def test_selected_locale_is_passed_to_google_routes(self) -> None:
        cli = _Cli(self, _config())
        request = (EXAMPLES / "plan-request-v2.json").read_text(encoding="utf-8")

        cli.run(["--locale", "en", "plan", "--config", str(cli.config_path)], stdin_text=request)
        cli.run(["plan", "--config", str(cli.config_path)], stdin_text=request)

        self.assertEqual(cli.dependency_environ[0].get(VARIABLE), "en")
        self.assertEqual(cli.dependency_environ[-1].get(VARIABLE), "zh-TW")

    def test_config_locale_does_not_change_plan_id(self) -> None:
        request = json.loads((EXAMPLES / "plan-request-v2.json").read_text(encoding="utf-8"))
        dependency = {
            "path": "/opt/skills/google-routes",
            "skill_version": "2.3.0",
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
            "max_retries": 2,
            "unconfirmed_request_limit": 20,
            "request_confirmation_field": "confirmed_request_count",
        }
        plain = commute_analyzer.build_plan(request, _config(), dependency, now=NOW)
        with_locale = commute_analyzer.build_plan(request, _config(locale="en"), dependency, now=NOW)

        self.assertEqual(plain["plan_id"], with_locale["plan_id"])

    def test_capabilities_list_supported_locales(self) -> None:
        result = commute_analyzer.capabilities()

        self.assertEqual(result["locales"], ["en", "zh-TW"])
        self.assertEqual(result["default_locale"], "zh-TW")


class ReportTests(unittest.TestCase):
    def _english_report(self) -> tuple[str, dict[str, object]]:
        analysis = json.loads((EXAMPLES / "result-v2.json").read_text(encoding="utf-8"))
        commute_messages.MESSAGES.select("en")
        try:
            return commute_storage._render_markdown(analysis), analysis
        finally:
            commute_messages.MESSAGES.select(None)

    def test_english_report_has_no_chinese_outside_user_labels(self) -> None:
        report, analysis = self._english_report()
        for journey in analysis["journeys"]:
            report = report.replace(commute_storage._markdown_text(journey["journey_label"]), "")

        self.assertIn("# Predicted commute analysis", report)
        self.assertIsNone(CJK.search(report), report)

    def test_default_report_is_unchanged(self) -> None:
        analysis = json.loads((EXAMPLES / "result-v2.json").read_text(encoding="utf-8"))

        self.assertTrue(commute_storage._render_markdown(analysis).startswith("# 預測通勤分析\n"))


if __name__ == "__main__":
    unittest.main()
