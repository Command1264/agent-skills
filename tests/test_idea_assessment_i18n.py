"""Message locales for idea-assessment (#94)."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/idea-assessment"
SCRIPT = SKILL / "scripts/idea_assessment.py"
EXAMPLE = SKILL / "examples/assessment.json"
LOCALES = SKILL / "locales"
CJK = re.compile(r"[　-〿一-鿿＀-￯]")
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def catalog(tag):
    return json.loads((LOCALES / f"{tag}.json").read_text(encoding="utf-8"))


class CatalogTests(unittest.TestCase):
    def test_catalogs_have_the_same_keys_and_placeholders(self):
        zh, en = catalog("zh-TW"), catalog("en")
        self.assertEqual(set(zh), set(en))
        for key in zh:
            self.assertEqual(set(PLACEHOLDER.findall(zh[key])), set(PLACEHOLDER.findall(en[key])), key)

    def test_english_catalog_has_no_cjk(self):
        for key, text in catalog("en").items():
            self.assertIsNone(CJK.search(text), key)

    def test_catalog_keys_match_the_code(self):
        source = SCRIPT.read_text(encoding="utf-8")
        used = set(re.findall(r"""_t\(\s*["']([a-z0-9_.-]+)["']""", source))
        keys = set(catalog("zh-TW"))
        self.assertLessEqual(used, keys, "keys used in code but missing from the catalog")
        unused = {
            key for key in keys - {"locale.unsupported", "locale.catalog_invalid"}
            if f'"{key}"' not in source and f"'{key}'" not in source
        }
        self.assertEqual(unused, set(), "catalog keys the code never uses")

    def test_loader_is_identical_to_google_routes(self):
        self.assertEqual(
            (SKILL / "scripts/skill_i18n.py").read_bytes(),
            (ROOT / "skills/google-routes/scripts/skill_i18n.py").read_bytes(),
        )


class LocaleCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="idea-assessment-i18n-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        home = self.root / "home"
        home.mkdir()
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"IDEA_ASSESSMENT_CONFIG", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "COMMAND1264_SKILLS_LOCALE"}
        }
        self.env.update({"HOME": str(home), "USERPROFILE": str(home)})

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args],
            capture_output=True, encoding="utf-8", env=self.env, cwd=self.root, timeout=30,
        )

    def write_config(self, data):
        path = self.root / "config.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.env["IDEA_ASSESSMENT_CONFIG"] = str(path)

    def render(self, *args):
        out = self.root / "out"
        result = self.run_cli("render", str(EXAMPLE), "--output-dir", str(out), *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return out, result

    def error(self, result):
        self.assertNotEqual(result.returncode, 0)
        return json.loads(result.stderr.strip().splitlines()[-1])["error"]

    def test_capabilities_list_locales(self):
        result = self.run_cli("capabilities")
        value = json.loads(result.stdout)
        self.assertEqual(value["locales"], ["en", "zh-TW"])
        self.assertEqual(value["default_locale"], "zh-TW")
        self.assertEqual(value["skill_version"], "1.3.0")

    def test_default_report_is_unchanged_traditional_chinese(self):
        out, _ = self.render()
        html = (out / "report.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="zh-Hant">', html)
        self.assertIn("評分依據", html)
        self.assertIn("## 評分", (out / "report.md").read_text(encoding="utf-8"))

    def test_english_report_has_no_cjk_when_the_content_is_english(self):
        def english(value):
            if isinstance(value, str):
                return "Sample text" if CJK.search(value) else value
            if isinstance(value, list):
                return [english(item) for item in value]
            if isinstance(value, dict):
                return {key: english(item) for key, item in value.items() if key not in {"axis_low_label", "axis_high_label"}}
            return value

        source = self.root / "assessment.json"
        source.write_text(json.dumps(english(json.loads(EXAMPLE.read_text(encoding="utf-8")))), encoding="utf-8")
        out = self.root / "out"
        result = self.run_cli("render", str(source), "--output-dir", str(out), "--locale", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("report.html", "report.md", "chart.svg"):
            text = (out / name).read_text(encoding="utf-8")
            self.assertIsNone(CJK.search(text), f"{name}: {CJK.findall(text)[:10]}")
        self.assertIn('<html lang="en">', (out / "report.html").read_text(encoding="utf-8"))

    def test_environment_variable_selects_english(self):
        self.env["COMMAND1264_SKILLS_LOCALE"] = "en"
        error = self.error(self.run_cli("init", "--slug", "!!!"))
        self.assertEqual(error["code"], "INVALID_SLUG")
        self.assertIsNone(CJK.search(error["message"]))

    def test_locale_option_works_with_equals_and_before_the_command(self):
        for args in (("--locale=en", "init", "--slug", "!!!"), ("--locale", "en", "init", "--slug", "!!!")):
            error = self.error(self.run_cli(*args))
            self.assertIsNone(CJK.search(error["message"]), args)

    def test_config_locale_selects_english_and_cli_overrides_it(self):
        self.write_config({"schema_version": 1, "locale": "en"})
        self.assertIsNone(CJK.search(self.error(self.run_cli("init", "--slug", "!!!"))["message"]))
        self.assertIsNotNone(CJK.search(self.error(self.run_cli("init", "--slug", "!!!", "--locale", "zh-TW"))["message"]))
        self.env["COMMAND1264_SKILLS_LOCALE"] = "zh-TW"
        self.assertIsNotNone(CJK.search(self.error(self.run_cli("init", "--slug", "!!!"))["message"]))

    def test_invalid_config_locale_is_rejected(self):
        self.write_config({"schema_version": 1, "locale": 5})
        error = self.error(self.run_cli("path"))
        self.assertEqual(error["code"], "INVALID_CONFIG")
        self.assertIn("locale", error["message"])

    def test_unsupported_locale_warns_and_uses_default(self):
        result = self.run_cli("init", "--slug", "!!!", "--locale", "fr")
        self.assertIn("fr", result.stderr.splitlines()[0])
        self.assertIsNotNone(CJK.search(self.error(result)["message"]))

    def test_locale_without_value_is_a_usage_error(self):
        error = self.error(self.run_cli("capabilities", "--locale"))
        self.assertEqual(error["code"], "USAGE_ERROR")

    def test_help_is_translated(self):
        result = self.run_cli("--locale", "en", "render", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIsNone(CJK.search(result.stdout), result.stdout)


if __name__ == "__main__":
    unittest.main()
