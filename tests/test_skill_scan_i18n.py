"""Message locales for skill-scan (#99)."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/skill-scan"
SCRIPT = SKILL / "scripts/digest_report.py"
LOCALES = SKILL / "locales"
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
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
        temp = tempfile.TemporaryDirectory(prefix="skill-scan-i18n-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.report = self.root / "report.json"
        self.report.write_text("not json", encoding="utf-8")
        self.env = {key: value for key, value in os.environ.items() if key != "COMMAND1264_SKILLS_LOCALE"}

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args],
            capture_output=True, encoding="utf-8", env=self.env, cwd=self.root, timeout=60,
        )

    def bad_report(self, *extra):
        return self.run_cli(str(self.report), "--root", str(self.root), *extra)

    def test_default_errors_are_traditional_chinese(self):
        result = self.bad_report()
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.splitlines()[-1].startswith("digest_report: "))
        self.assertIsNotNone(CJK.search(result.stderr))

    def test_english_errors_have_no_cjk(self):
        for extra in ((), ("--context", "-1")):
            result = self.bad_report("--locale", "en", *extra)
            self.assertEqual(result.returncode, 2)
            self.assertTrue(result.stderr.startswith("digest_report: "), result.stderr)
            self.assertIsNone(CJK.search(result.stderr), result.stderr)
        missing_root = self.run_cli(str(self.report), "--root", str(self.root / "nope"), "--locale=en")
        self.assertEqual(missing_root.returncode, 2)
        self.assertIsNone(CJK.search(missing_root.stderr), missing_root.stderr)

    def test_environment_selects_english_and_cli_overrides(self):
        self.env["COMMAND1264_SKILLS_LOCALE"] = "en-US"
        self.assertIsNone(CJK.search(self.bad_report().stderr))
        self.assertIsNotNone(CJK.search(self.bad_report("--locale", "zh-TW").stderr))

    def test_unsupported_locale_warns_and_uses_default(self):
        result = self.bad_report("--locale", "fr")
        self.assertEqual(result.returncode, 2)
        self.assertIn("fr", result.stderr.splitlines()[0])
        self.assertTrue(result.stderr.splitlines()[-1].startswith("digest_report: "))
        self.assertIsNotNone(CJK.search(result.stderr.splitlines()[-1]))

    def test_locale_without_value_is_a_usage_error(self):
        result = self.bad_report("--locale")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.splitlines()[-1].startswith("digest_report: "), result.stderr)

    def test_help_is_translated(self):
        english = self.run_cli("--locale", "en", "--help")
        self.assertEqual(english.returncode, 0)
        self.assertIsNone(CJK.search(english.stdout), english.stdout)
        self.assertIn("--locale", english.stdout)
        chinese = self.run_cli("--help")
        self.assertIsNotNone(CJK.search(chinese.stdout))


if __name__ == "__main__":
    unittest.main()
