"""Message locales for new-project-worktree (#100)."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_project_worktree import GIT, PWSH, PWSH_ENCODING, SCRIPT

LOCALES = SCRIPT.parents[1] / "locales"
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

    def test_catalog_keys_match_the_script_and_no_message_is_left_in_it(self):
        source = SCRIPT.read_text(encoding="utf-8")
        used = set(re.findall(r"""Get-Text\s+['"]([a-z0-9_.-]+)['"]""", source))
        self.assertEqual(used, set(catalog("zh-TW")))
        self.assertIsNone(CJK.search(source), "messages belong in locales/")


class LocaleCliTests(unittest.TestCase):
    def setUp(self):
        if not PWSH or not GIT:
            self.fail("Worktree integration tests require Git and PowerShell 7.2 or later.")
        temp = tempfile.TemporaryDirectory(prefix="project-worktree-i18n-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("GIT_") and key != "COMMAND1264_SKILLS_LOCALE"
        }
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"
        self.env["GIT_CONFIG_GLOBAL"] = str(self.root / "empty.gitconfig")
        self.repo = self.root / "sample" / "repo"
        self.repo.mkdir(parents=True)
        for args in (("init", "-b", "develop"),
                     ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                      "commit", "--allow-empty", "-m", "Fixture")):
            subprocess.run([GIT, "-C", str(self.repo), *args], capture_output=True, check=True,
                           env=self.env, timeout=30)

    def run_script(self, *options, env=None):
        return subprocess.run(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(SCRIPT), "-Type", "feat", "-Name", "sample-task",
             *options],
            cwd=self.repo, capture_output=True, encoding=PWSH_ENCODING, env=env or self.env, timeout=30,
        )

    def git_dir_error(self, *options, **env):
        result = self.run_script(*options, env={**self.env, "GIT_DIR": str(self.repo / ".git"), **env})
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("GIT_DIR", result.stderr)
        return result

    def test_default_errors_are_traditional_chinese(self):
        self.assertIn("Git 環境變數 GIT_DIR", self.git_dir_error().stderr)

    def test_english_errors_have_no_cjk(self):
        for options in (("-Locale", "en"), ("-Locale", "en_us"), ("-Locale", "EN-GB")):
            with self.subTest(options=options):
                result = self.git_dir_error(*options)
                self.assertIsNone(CJK.search(result.stderr), result.stderr)
                self.assertIn("environment variable", result.stderr)
        (self.repo.parent / "worktrees" / "feat-sample-task").mkdir(parents=True)
        result = self.run_script("-Locale", "en", "-Apply")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("The destination already exists", result.stderr)

    def test_environment_selects_english_and_parameter_overrides(self):
        english = self.git_dir_error(COMMAND1264_SKILLS_LOCALE="en")
        self.assertIsNone(CJK.search(english.stderr), english.stderr)
        chinese = self.git_dir_error("-Locale", "zh-TW", COMMAND1264_SKILLS_LOCALE="en")
        self.assertIn("Git 環境變數", chinese.stderr)

    def test_unsupported_locale_warns_and_uses_default(self):
        result = self.git_dir_error("-Locale", "fr")
        self.assertIn("fr", result.stdout + result.stderr)
        self.assertIn("en, zh-TW", result.stdout + result.stderr)
        self.assertIn("Git 環境變數", result.stderr)

    def test_default_locale_notice_goes_to_stderr_only(self):
        script = ("$ErrorActionPreference = 'Stop'; "
                  "& $env:WT_TEST_SCRIPT -Type feat -Name sample-task -Locale $env:WT_TEST_LOCALE | ConvertTo-Json -Compress")
        for locale, expected in (("", 1), ("zh-TW", 0)):
            with self.subTest(locale=locale):
                result = subprocess.run(
                    [PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                    cwd=self.repo, capture_output=True, encoding=PWSH_ENCODING, timeout=30,
                    env={**self.env, "WT_TEST_SCRIPT": str(SCRIPT), "WT_TEST_LOCALE": locale},
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["Status"], "Preview")
                self.assertEqual(result.stderr.count("2027-02-02"), expected, result.stderr)
        result = self.git_dir_error(COMMAND1264_SKILLS_LOCALE="zh-TW")
        self.assertNotIn("2027-02-02", result.stdout + result.stderr)

    def test_preview_object_does_not_depend_on_locale(self):
        outputs = []
        for locale in ("zh-TW", "en"):
            result = subprocess.run(
                [PWSH, "-NoProfile", "-NonInteractive", "-Command",
                 "$ErrorActionPreference = 'Stop'; "
                 "& $env:WT_TEST_SCRIPT -Type feat -Name sample-task -Locale $env:WT_TEST_LOCALE | ConvertTo-Json -Compress"],
                cwd=self.repo, capture_output=True, encoding=PWSH_ENCODING, timeout=30,
                env={**self.env, "WT_TEST_SCRIPT": str(SCRIPT), "WT_TEST_LOCALE": locale},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(json.loads(result.stdout))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0]["Status"], "Preview")


if __name__ == "__main__":
    unittest.main()
