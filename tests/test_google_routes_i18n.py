"""User-message catalogs for google-routes (#88).

Default output stays Traditional Chinese; ``--locale`` or COMMAND1264_SKILLS_LOCALE
selects another catalog. JSON fields, error codes and exit codes never change.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "google-routes"
SCRIPTS = SKILL / "scripts"
LOCALES = SKILL / "locales"
sys.path.insert(0, str(SCRIPTS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


google_routes = _load("google_routes_i18n", SCRIPTS / "google_routes.py")
skill_i18n = _load("skill_i18n_test", SCRIPTS / "skill_i18n.py")

CJK = re.compile(r"[　-〿一-鿿＀-￯]")
BAD_QUERY = {"schema_version": "1", "profile": "summary", "rate_limit_qpm": 0, "requests": []}


def _catalog(tag: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{tag}.json").read_text(encoding="utf-8"))


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def _run(argv, *, stdin_text: str = "", environ=None):
    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = google_routes.run(
        argv,
        stdin=io.StringIO(stdin_text),
        stdout=stdout,
        stderr=stderr,
        environ={} if environ is None else environ,
    )
    return exit_code, stdout.getvalue(), stderr.getvalue()


class IsolatedModeTests(unittest.TestCase):
    """python -I leaves the script directory off sys.path; entry scripts must still import."""

    def _run_isolated(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / script), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_google_routes_capabilities_runs_in_isolated_mode(self) -> None:
        completed = self._run_isolated("google_routes.py", "capabilities")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["skill_version"], google_routes.SKILL_VERSION)

    def test_smoke_test_help_runs_in_isolated_mode(self) -> None:
        completed = self._run_isolated("smoke_test.py", "--help")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("--confirm-billable-smoke", completed.stdout)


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
        source = "\n".join(
            path.read_text(encoding="utf-8") for path in SCRIPTS.glob("*.py")
        )
        used = set(re.findall(r'_t\(\s*"([a-z0-9_.]+)"', source))
        used |= {"locale.unsupported", "locale.catalog_invalid"}
        self.assertEqual(sorted(used), sorted(_catalog("zh-TW")))

    def test_loader_copies_are_identical_across_skills(self) -> None:
        copies = sorted((ROOT / "skills").glob("*/scripts/skill_i18n.py"))
        self.assertGreaterEqual(len(copies), 1)
        reference = copies[0].read_bytes()
        for copy in copies[1:]:
            self.assertEqual(copy.read_bytes(), reference, copy)


class LocaleSelectionTests(unittest.TestCase):
    def test_default_output_is_unchanged_traditional_chinese(self) -> None:
        exit_code, stdout, stderr = _run(["query"], stdin_text=json.dumps(BAD_QUERY))

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout)["error"]
        self.assertEqual(error["code"], "invalid_input")
        self.assertEqual(error["message"], "必須是 1 到 3000 的整數")
        self.assertIn("輸入錯誤", stderr)

    def test_locale_option_switches_messages_but_not_codes(self) -> None:
        for argv in (["--locale", "en", "query"], ["query", "--locale=en"]):
            with self.subTest(argv=argv):
                exit_code, stdout, stderr = _run(argv, stdin_text=json.dumps(BAD_QUERY))

                self.assertEqual(exit_code, 2)
                error = json.loads(stdout)["error"]
                self.assertEqual(error["code"], "invalid_input")
                self.assertEqual(error["path"], "$.rate_limit_qpm")
                self.assertIsNone(CJK.search(error["message"]), error["message"])
                self.assertIsNone(CJK.search(stderr), stderr)

    def test_environment_variable_selects_locale(self) -> None:
        exit_code, stdout, _ = _run(
            ["frobnicate"], environ={"COMMAND1264_SKILLS_LOCALE": "en_US"}
        )

        self.assertEqual(exit_code, 2)
        error = json.loads(stdout)["error"]
        self.assertEqual(error["code"], "usage_error")
        self.assertIsNone(CJK.search(error["message"]), error["message"])

    def test_option_wins_over_environment(self) -> None:
        _, stdout, _ = _run(
            ["--locale", "zh-TW", "frobnicate"], environ={"COMMAND1264_SKILLS_LOCALE": "en"}
        )

        self.assertIsNotNone(CJK.search(json.loads(stdout)["error"]["message"]))

    def test_unsupported_locale_warns_and_uses_default(self) -> None:
        exit_code, stdout, stderr = _run(["--locale", "fr", "capabilities"])

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(stdout)["skill_name"], "google-routes")
        self.assertIn("fr", stderr)
        self.assertIn("zh-TW", stderr)

    def test_locale_option_without_value_is_a_usage_error(self) -> None:
        exit_code, stdout, _ = _run(["capabilities", "--locale"])

        self.assertEqual(exit_code, 2)
        self.assertEqual(json.loads(stdout)["error"]["code"], "usage_error")

    def test_capabilities_list_supported_locales(self) -> None:
        result = google_routes.capabilities()

        self.assertEqual(result["locales"], ["en", "zh-TW"])
        self.assertEqual(result["default_locale"], "zh-TW")

    def test_python_version_message_follows_requested_locale(self) -> None:
        old = (3, 10, 12, "final", 0)
        chinese = google_routes._unsupported_python_message(old)
        english = google_routes._unsupported_python_message(old, ["--locale", "en"], {})

        self.assertIn("python_version_unsupported", chinese)
        self.assertIsNotNone(CJK.search(chinese))
        self.assertIn("python_version_unsupported", english)
        self.assertIn("3.10.12", english)
        self.assertIsNone(CJK.search(english), english)


class LoaderTests(unittest.TestCase):
    def _messages(self, catalogs: dict[str, object]):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        for tag, content in catalogs.items():
            text = content if isinstance(content, str) else json.dumps(content)
            (folder / f"{tag}.json").write_text(text, encoding="utf-8")
        return skill_i18n.Messages(folder, "zh-TW")

    def _base(self) -> dict[str, str]:
        return {
            "hello": "你好 {name}",
            "locale.unsupported": "不支援 {requested}；可用 {available}；改用 {default}",
            "locale.catalog_invalid": "{locale} 無效；改用 {default}",
        }

    def test_missing_key_in_selected_catalog_uses_default_text(self) -> None:
        messages = self._messages({"zh-TW": self._base(), "en": {"other": "x"}})

        self.assertEqual(messages.select("en"), "en")
        self.assertEqual(messages.text("hello", name="A"), "你好 A")

    def test_invalid_non_default_catalog_warns_and_uses_default(self) -> None:
        messages = self._messages({"zh-TW": self._base(), "en": "{not json"})
        warnings: list[str] = []

        self.assertEqual(messages.select("en", warnings.append), "zh-TW")
        self.assertEqual(len(warnings), 1)
        self.assertIn("en", warnings[0])

    def test_invalid_default_catalog_is_an_installation_error(self) -> None:
        messages = self._messages({"zh-TW": ["not", "an", "object"]})

        with self.assertRaises(skill_i18n.CatalogError):
            messages.text("hello", name="A")

    def test_unknown_key_is_a_programming_error(self) -> None:
        messages = self._messages({"zh-TW": self._base()})

        with self.assertRaises(KeyError):
            messages.text("missing")

    def test_tags_are_normalized_and_match_primary_language(self) -> None:
        messages = self._messages({"zh-TW": self._base(), "en": self._base()})

        self.assertEqual(messages.select("EN_us"), "en")
        self.assertEqual(messages.select("zh_tw"), "zh-TW")
        warnings: list[str] = []
        self.assertEqual(messages.select("zh-CN", warnings.append), "zh-TW")
        self.assertEqual(len(warnings), 1)

    def test_split_locale_option(self) -> None:
        split = skill_i18n.split_locale_option
        self.assertEqual(split(["query", "--locale", "en"]), (["query"], "en", None))
        self.assertEqual(split(["--locale=en", "query"]), (["query"], "en", None))
        self.assertEqual(split(["query", "--locale"]), (["query"], None, "missing_value"))
        self.assertEqual(split(["query"]), (["query"], None, None))


if __name__ == "__main__":
    unittest.main()
