"""Message locales for idea-refinement (#97)."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/idea-refinement"
SCRIPT = SKILL / "scripts/idea_refinement.py"
EXAMPLES = SKILL / "examples"
LOCALES = SKILL / "locales"
REFINEMENT = "refinement-2026-11-29"
CHOSEN = "building-tool-library"
CJK = re.compile(r"[　-〿一-鿿＀-￯]")
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def catalog(tag):
    return json.loads((LOCALES / f"{tag}.json").read_text(encoding="utf-8"))


def english(value):
    """Replace content written in Chinese, so only the script's fixed text can contain CJK."""
    if isinstance(value, str):
        return "Sample text" if CJK.search(value) else value
    if isinstance(value, list):
        return [english(item) for item in value]
    if isinstance(value, dict):
        return {key: english(item) for key, item in value.items() if key not in {"axis_low_label", "axis_high_label"}}
    return value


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
        temp = tempfile.TemporaryDirectory(prefix="idea-refinement-i18n-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        home = self.root / "home"
        home.mkdir()
        self.env = {
            key: value for key, value in os.environ.items()
            if key not in {"IDEA_ASSESSMENT_CONFIG", "IDEA_REFINEMENT_CONFIG", "IDEA_ASSESSMENT_SKILL_DIR",
                           "XDG_DATA_HOME", "XDG_CONFIG_HOME", "COMMAND1264_SKILLS_LOCALE"}
        }
        self.env.update({"HOME": str(home), "USERPROFILE": str(home)})

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args],
            capture_output=True, encoding="utf-8", env=self.env, cwd=self.root, timeout=60,
        )

    def error(self, result):
        self.assertNotEqual(result.returncode, 0)
        return json.loads(result.stderr.strip().splitlines()[-1])["error"]

    def write_config(self, data):
        path = self.root / "config.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.env["IDEA_REFINEMENT_CONFIG"] = str(path)

    def idea_folder(self, translate=False):
        folder = self.root / "ideas" / "2026-11-28-tools"
        shutil.copytree(EXAMPLES, folder)
        if translate:
            for path in folder.rglob("*.json"):
                data = english(json.loads(path.read_text(encoding="utf-8")))
                path.write_text(json.dumps(data), encoding="utf-8")
        return folder, folder / REFINEMENT / "refinement.json"

    def test_capabilities_list_locales(self):
        value = json.loads(self.run_cli("capabilities").stdout)
        self.assertEqual(value["locales"], ["en", "zh-TW"])
        self.assertEqual(value["default_locale"], "zh-TW")
        self.assertEqual(value["skill_version"], "1.2.0")

    def test_default_report_is_traditional_chinese(self):
        folder, refinement = self.idea_folder()
        result = self.run_cli("render", str(refinement))
        self.assertEqual(result.returncode, 0, result.stderr)
        html = (folder / REFINEMENT / "report.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="zh-Hant">', html)
        self.assertIn("改良目標", html)

    def test_english_reports_have_no_cjk_and_the_variant_report_follows(self):
        folder, refinement = self.idea_folder(translate=True)
        result = self.run_cli("render", str(refinement), "--locale", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = folder / REFINEMENT
        for path in (out / "report.html", out / "report.md", out / "chart.svg", out / CHOSEN / "report.html"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(CJK.search(text), f"{path.name}: {CJK.findall(text)[:10]}")
        # idea-assessment rendered the variant report in the same language.
        self.assertIn('<html lang="en">', (out / CHOSEN / "report.html").read_text(encoding="utf-8"))
        self.assertIn('<html lang="en">', (out / "report.html").read_text(encoding="utf-8"))

    def test_render_warnings_follow_the_locale(self):
        folder, refinement = self.idea_folder()
        data = json.loads(refinement.read_text(encoding="utf-8"))
        variant = data["variants"][0]
        target = variant["targets"][0]
        baseline = json.loads((folder / "assessment.json").read_text(encoding="utf-8"))
        old = next(d["score"] for d in baseline["dimensions"] if d["key"] == target)
        for score in variant["scores"]:
            if score["key"] == target:
                score["score"] = old
                score.pop("note", None)
        refinement.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        result = self.run_cli("render", str(refinement), "--locale", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        warnings = json.loads(result.stdout)["warnings"]
        self.assertTrue(warnings)
        for warning in warnings:
            self.assertIsNone(CJK.search(warning), warning)

    def test_environment_and_config_select_english_and_cli_overrides(self):
        self.env["COMMAND1264_SKILLS_LOCALE"] = "en"
        self.assertIsNone(CJK.search(self.error(self.run_cli("init", "--assessment", "missing.json"))["message"]))
        del self.env["COMMAND1264_SKILLS_LOCALE"]
        self.write_config({"schema_version": 1, "locale": "en"})
        self.assertIsNone(CJK.search(self.error(self.run_cli("init", "--assessment", "missing.json"))["message"]))
        zh = self.error(self.run_cli("--locale=zh-TW", "init", "--assessment", "missing.json"))
        self.assertIsNotNone(CJK.search(zh["message"]))

    def test_invalid_config_locale_is_rejected(self):
        self.write_config({"schema_version": 1, "locale": ""})
        folder, refinement = self.idea_folder()
        error = self.error(self.run_cli("render", str(refinement)))
        self.assertEqual(error["code"], "INVALID_CONFIG")
        self.assertIn("locale", error["message"])

    def test_unsupported_locale_warns_and_uses_default(self):
        result = self.run_cli("init", "--assessment", "missing.json", "--locale", "fr")
        self.assertIn("fr", result.stderr.splitlines()[0])
        self.assertIsNotNone(CJK.search(self.error(result)["message"]))

    def test_locale_without_value_is_a_usage_error(self):
        self.assertEqual(self.error(self.run_cli("capabilities", "--locale"))["code"], "USAGE_ERROR")

    def test_help_is_translated(self):
        result = self.run_cli("--locale", "en", "render", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIsNone(CJK.search(result.stdout), result.stdout)

    def test_dependency_error_after_a_locale_warning_is_still_read(self):
        fake = self.root / "fake-idea-assessment"
        (fake / "scripts").mkdir(parents=True)
        (fake / "SKILL.md").write_text("---\nname: idea-assessment\n---\n", encoding="utf-8")
        (fake / "scripts" / "idea_assessment.py").write_text(
            "import json, sys\n"
            "print('Unsupported locale xx', file=sys.stderr)\n"
            "print(json.dumps({'error': {'code': 'X', 'message': 'dependency says no'}}), file=sys.stderr)\n"
            "sys.exit(2)\n",
            encoding="utf-8",
        )
        self.env["IDEA_ASSESSMENT_SKILL_DIR"] = str(fake)
        error = self.error(self.run_cli("locate"))
        self.assertIn("dependency says no", error["message"])
        self.assertNotIn("Unsupported locale", error["message"])


if __name__ == "__main__":
    unittest.main()
