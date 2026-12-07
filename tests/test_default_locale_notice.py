"""The notice that the default locale will change to English (#108)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DATE = "2027-02-02"
VARIABLE = "COMMAND1264_SKILLS_LOCALE"
CAPABILITIES = {
    "google-routes": "google_routes.py",
    "commute-analyzer": "commute_analyzer.py",
    "idea-assessment": "idea_assessment.py",
    "idea-refinement": "idea_refinement.py",
}
CONFIG_SKILLS = {"commute-analyzer", "idea-assessment", "idea-refinement"}


def catalog(skill, tag):
    return json.loads((ROOT / "skills" / skill / "locales" / f"{tag}.json").read_text(encoding="utf-8"))


class DefaultLocaleNoticeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="default-locale-notice-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        home = self.root / "home"
        home.mkdir()
        self.env = {
            key: value for key, value in os.environ.items()
            if key != VARIABLE and not key.endswith("_CONFIG") and not key.startswith("XDG_")
            and key != "IDEA_ASSESSMENT_SKILL_DIR"
        }
        self.env.update({"HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home), "LOCALAPPDATA": str(home)})

    def run_script(self, skill, script, *args, env=None):
        return subprocess.run(
            [sys.executable, "-I", str(ROOT / "skills" / skill / "scripts" / script), *args],
            capture_output=True, encoding="utf-8", env=env or self.env, cwd=self.root, timeout=60,
        )

    def notices(self, stderr):
        return [line for line in stderr.splitlines() if DATE in line]

    def test_unspecified_locale_prints_one_notice_and_keeps_output(self):
        for skill, script in CAPABILITIES.items():
            with self.subTest(skill=skill):
                result = self.run_script(skill, script, "capabilities")
                self.assertEqual(result.returncode, 0, result.stderr)
                json.loads(result.stdout)
                self.assertEqual(len(self.notices(result.stderr)), 1, result.stderr)
                self.assertIn("COMMAND1264_SKILLS_LOCALE=zh-TW", result.stderr)

    def test_explicit_locale_has_no_notice(self):
        for skill, script in CAPABILITIES.items():
            for args, env in (
                (("--locale", "zh-TW"), None),
                (("--locale=en",), None),
                ((), {**self.env, VARIABLE: "zh-TW"}),
            ):
                with self.subTest(skill=skill, args=args, env=env is not None):
                    result = self.run_script(skill, script, "capabilities", *args, env=env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(self.notices(result.stderr), [], result.stderr)

    def test_config_locale_has_no_notice(self):
        config = self.root / "idea-assessment.json"
        config.write_text(json.dumps({"schema_version": 1, "locale": "zh-TW"}), encoding="utf-8")
        result = self.run_script("idea-assessment", "idea_assessment.py", "capabilities",
                                 env={**self.env, "IDEA_ASSESSMENT_CONFIG": str(config)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.notices(result.stderr), [])

    def test_skill_scan_notice_comes_before_the_error_line(self):
        report = self.root / "report.json"
        report.write_text("not json", encoding="utf-8")
        result = self.run_script("skill-scan", "digest_report.py", str(report), "--root", str(self.root))
        self.assertEqual(result.returncode, 2)
        lines = result.stderr.splitlines()
        self.assertEqual(len(self.notices(result.stderr)), 1, result.stderr)
        self.assertTrue(lines[-1].startswith("digest_report: "), result.stderr)
        quiet = self.run_script("skill-scan", "digest_report.py", str(report), "--root", str(self.root),
                                "--locale", "zh-TW")
        self.assertEqual(self.notices(quiet.stderr), [])

    def test_idea_refinement_passes_the_default_locale_to_idea_assessment(self):
        fake = self.root / "fake-idea-assessment"
        (fake / "scripts").mkdir(parents=True)
        (fake / "SKILL.md").write_text("---\nname: idea-assessment\n---\n", encoding="utf-8")
        (fake / "scripts" / "idea_assessment.py").write_text(
            "import json, os, sys\n"
            "value = os.environ.get('COMMAND1264_SKILLS_LOCALE', 'unset')\n"
            "print(json.dumps({'error': {'code': 'X', 'message': 'locale=' + value}}), file=sys.stderr)\n"
            "sys.exit(2)\n",
            encoding="utf-8",
        )
        result = self.run_script("idea-refinement", "idea_refinement.py", "locate",
                                 env={**self.env, "IDEA_ASSESSMENT_SKILL_DIR": str(fake)})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.notices(result.stderr)), 1, result.stderr)
        self.assertIn("locale=zh-TW", json.loads(result.stderr.strip().splitlines()[-1])["error"]["message"])

    def test_notice_names_the_ways_to_keep_traditional_chinese(self):
        for skill in [*CAPABILITIES, "skill-scan", "new-project-worktree"]:
            for tag in ("zh-TW", "en"):
                with self.subTest(skill=skill, tag=tag):
                    text = catalog(skill, tag)["locale.default_changing"]
                    self.assertIn("{date}", text)
                    self.assertIn("COMMAND1264_SKILLS_LOCALE=zh-TW", text)
                    self.assertIn("-Locale zh-TW" if skill == "new-project-worktree" else "--locale zh-TW", text)
                    self.assertEqual('"locale": "zh-TW"' in text, skill in CONFIG_SKILLS)


if __name__ == "__main__":
    unittest.main()
