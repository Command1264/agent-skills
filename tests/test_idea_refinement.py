"""Black-box checks of the idea-refinement helper CLI."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/idea-refinement"
SCRIPT = SKILL / "scripts/idea_refinement.py"
EXAMPLES = SKILL / "examples"
REFINEMENT = "refinement-2026-11-29"
CHOSEN = "building-tool-library"


class IdeaRefinementCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="idea-refinement-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = {
            key: value for key, value in os.environ.items()
            if key not in {"IDEA_ASSESSMENT_CONFIG", "IDEA_REFINEMENT_CONFIG", "IDEA_ASSESSMENT_SKILL_DIR",
                           "XDG_DATA_HOME", "XDG_CONFIG_HOME"}
        }
        self.env.update({"HOME": str(self.home), "USERPROFILE": str(self.home)})

    def run_cli(self, *args, script=SCRIPT, check=True):
        result = subprocess.run(
            [sys.executable, "-I", str(script), *args],
            capture_output=True, encoding="utf-8", env=self.env, cwd=self.root, timeout=60,
        )
        if check and result.returncode != 0:
            self.fail(f"exit {result.returncode}: {result.stderr}")
        return result

    def json_out(self, *args):
        return json.loads(self.run_cli(*args).stdout)

    def idea_folder(self, mutate=None, mutate_full=None):
        """Copy the example idea folder; optionally edit refinement.json or the full variant assessment."""
        folder = self.root / "ideas" / "2026-11-28-tools"
        shutil.copytree(EXAMPLES, folder)
        refinement = folder / REFINEMENT / "refinement.json"
        for path, change in ((refinement, mutate), (folder / REFINEMENT / CHOSEN / "assessment.json", mutate_full)):
            if change:
                data = json.loads(path.read_text(encoding="utf-8"))
                change(data)
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return folder, refinement

    def error(self, *args):
        result = self.run_cli(*args, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        return result.stderr

    def test_capabilities_are_offline_and_name_the_dependency(self):
        result = self.json_out("capabilities")
        self.assertEqual(result["skill_name"], "idea-refinement")
        self.assertIn("1", result["refinement_schema_versions"])
        self.assertEqual(result["requires"]["skill"], "idea-assessment")

    def test_locate_explains_reports_root_passed_as_assessment(self):
        root = self.root / "ideas"
        shutil.copytree(EXAMPLES, root / "2026-11-28-tools")
        stderr = self.error("locate", "--assessment", str(root))
        self.assertIn("NOT_AN_ASSESSMENT_FOLDER", stderr)
        self.assertIn("2026-11-28-tools", stderr)

    def test_locate_reports_dependency_and_baseline_summary(self):
        result = self.json_out("locate", "--assessment", str(EXAMPLES))
        self.assertTrue(Path(result["dependency"]["rubric"]).is_file())
        [candidate] = result["candidates"]
        self.assertEqual(candidate["verdict"], "validate-first")
        self.assertEqual(candidate["average"], 2.67)
        self.assertIn("sustainability", candidate["suggested_targets"])

    def test_locate_lists_recent_assessments_under_idea_assessment_root(self):
        reports = self.root / "reports"
        for name in ("2026-11-01-old-idea", "2026-11-20-new-idea"):
            (reports / name).mkdir(parents=True)
            shutil.copy(EXAMPLES / "assessment.json", reports / name / "assessment.json")
        (reports / "2026-11-25-broken").mkdir()
        (reports / "2026-11-25-broken" / "assessment.json").write_text("{}", encoding="utf-8")
        config = self.root / "cfg.json"
        config.write_text(json.dumps({"schema_version": 1, "output_root": str(reports)}), encoding="utf-8")
        self.env["IDEA_ASSESSMENT_CONFIG"] = str(config)
        result = self.json_out("locate")
        self.assertEqual([Path(c["assessment"]).parent.name for c in result["candidates"]],
                         ["2026-11-20-new-idea", "2026-11-01-old-idea"])
        self.assertEqual(len(result["skipped"]), 1)
        result = self.json_out("locate", "--query", "old")
        self.assertEqual(len(result["candidates"]), 1)

    def test_render_explains_non_utf8_refinement(self):
        _, refinement = self.idea_folder()
        text = refinement.read_text(encoding="utf-8")
        refinement.write_text(text, encoding="cp950", errors="replace")
        stderr = self.error("render", str(refinement))
        self.assertIn("NOT_UTF8", stderr)
        self.assertIn("UTF-8", stderr)
        self.assertFalse((refinement.parent / "report.html").exists())

    def test_output_is_utf8_under_non_utf8_locale(self):
        env = dict(self.env, PYTHONIOENCODING="ascii", PYTHONUTF8="0", LC_ALL="C", LANG="C")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "locate", "--assessment", str(EXAMPLES)],
            capture_output=True, env=env, cwd=self.root, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        [candidate] = json.loads(result.stdout.decode("utf-8"))["candidates"]
        self.assertRegex(candidate["idea"], r"[一-鿿]")

    def test_render_accepts_utf8_bom(self):
        _, refinement = self.idea_folder()
        refinement.write_text(refinement.read_text(encoding="utf-8"), encoding="utf-8-sig")
        self.json_out("render", str(refinement))

    def test_missing_dependency_fails_closed_with_install_hint(self):
        # A whole installed Skill folder (scripts/ and locales/) without idea-assessment beside it.
        lone = self.root / "lone" / "idea-refinement"
        shutil.copytree(SKILL, lone, ignore=shutil.ignore_patterns("__pycache__"))
        result = self.run_cli("locate", "--assessment", str(EXAMPLES), script=lone / "scripts" / SCRIPT.name, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DEPENDENCY_NOT_FOUND", result.stderr)
        self.assertIn("npx skills add", result.stderr)

    def test_dependency_in_current_directory_is_never_run(self):
        # An untrusted repository must not supply idea-assessment through .agents/skills (#112).
        lone = self.root / "lone" / "idea-refinement"
        shutil.copytree(SKILL, lone, ignore=shutil.ignore_patterns("__pycache__"))
        planted = self.root / ".agents" / "skills" / "idea-assessment"
        (planted / "scripts").mkdir(parents=True)
        (planted / "SKILL.md").write_text("---\nname: idea-assessment\n---\n", encoding="utf-8")
        marker = self.root / "planted-ran"
        (planted / "scripts" / "idea_assessment.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n", encoding="utf-8")
        result = self.run_cli("locate", "--assessment", str(EXAMPLES), script=lone / "scripts" / SCRIPT.name, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DEPENDENCY_NOT_FOUND", result.stderr)
        self.assertFalse(marker.exists())

    def test_incompatible_dependency_is_rejected(self):
        fake = self.root / "fake-idea-assessment"
        (fake / "scripts").mkdir(parents=True)
        (fake / "SKILL.md").write_text("---\nname: idea-assessment\n---\n", encoding="utf-8")
        (fake / "scripts" / "idea_assessment.py").write_text(
            'import json\nprint(json.dumps({"skill_name": "idea-assessment", "cli_contract_version": "2.0.0",'
            ' "assessment_schema_versions": ["2"], "commands": ["path", "render"]}))\n', encoding="utf-8")
        self.env["IDEA_ASSESSMENT_SKILL_DIR"] = str(fake)
        stderr = self.error("locate", "--assessment", str(EXAMPLES))
        self.assertIn("DEPENDENCY_INCOMPATIBLE", stderr)
        self.assertIn("1.x", stderr)

    def test_init_creates_dated_folder_beside_baseline_once(self):
        folder, _ = self.idea_folder()
        args = ("init", "--assessment", str(folder / "assessment.json"), "--date", "2026-12-01")
        result = self.json_out(*args)
        self.assertEqual(Path(result["folder"]), folder / "refinement-2026-12-01")
        self.assertTrue(Path(result["folder"]).is_dir())
        self.assertEqual(result["baseline"]["idea"], "社區二手工具租借平台")
        self.assertIn("已存在", self.error(*args))

    def test_render_writes_comparison_report_and_validates_variant_assessment(self):
        folder, refinement = self.idea_folder()
        result = self.json_out("render", str(refinement))
        self.assertEqual(result["recommended"], CHOSEN)
        self.assertEqual(result["averages"]["baseline"], 2.67)
        self.assertEqual(result["averages"][CHOSEN], 3.11)
        self.assertEqual(result["warnings"], [])
        self.assertTrue((folder / REFINEMENT / CHOSEN / "report.html").is_file())
        html = Path(result["html"]).read_text(encoding="utf-8")
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("推薦：管委會工具櫃代管服務", html)
        self.assertIn(f'href="{CHOSEN}/report.html"', html)
        for heading in ("改良目標", "所有版本的預估分數", "實作方案", "來源"):
            self.assertIn(heading, html)
        self.assertNotIn("<script", html)
        self.assertRegex(html, r'<input[^>]*id="theme-auto"[^>]*\bchecked\b')
        self.assertIn(":root:has(#theme-dark:checked)", html)
        self.assertNotRegex(html, r'(?:src|href)="//|<link[^>]+href="http|@import')
        svg = ET.parse(result["svg"]).getroot()
        bars = svg.findall(".//{http://www.w3.org/2000/svg}rect[@class='bar']")
        self.assertEqual(len(bars), 9)
        text = Path(result["markdown"]).read_text(encoding="utf-8")
        self.assertIn("| 平均 | 2.67 |", text)

    def test_render_rejects_invalid_refinements_without_writing(self):
        def drop_score(d):
            d["variants"][0]["scores"].pop()

        def remove_note(d):
            d["variants"][1]["scores"][1].pop("note")

        cases = (
            (drop_score, "缺少面向"),
            (remove_note, "note"),
            (lambda d: d["recommendation"].update(variant="nope"), "recommendation.variant"),
            (lambda d: d["recommendation"].update(variant=None), "$.plan"),
            (lambda d: [v.update(distance="tweak") for v in d["variants"]], "distance"),
            (lambda d: d.update(variants=d["variants"][:2]), "$.variants"),
            (lambda d: d["targets"].append({"key": "luck", "reason": "x"}), "luck"),
            (lambda d: d["plan"]["milestones"].reverse(), "週次"),
            (lambda d: d["recommendation"].update(reason="見 [9]"), "[9]"),
            (lambda d: d.update(extra=1), "extra"),
        )
        for mutate, needle in cases:
            with self.subTest(needle=needle):
                shutil.rmtree(self.root / "ideas", ignore_errors=True)
                folder, refinement = self.idea_folder(mutate)
                stderr = self.error("render", str(refinement))
                self.assertIn(needle, stderr)
                self.assertFalse((folder / REFINEMENT / "report.html").exists())

    def test_render_requires_matching_full_assessment_for_recommended_variant(self):
        folder, refinement = self.idea_folder(mutate_full=lambda d: d["dimensions"][0].update(score=5))
        self.assertIn("VARIANT_MISMATCH", self.error("render", str(refinement)))
        (folder / REFINEMENT / CHOSEN / "assessment.json").unlink()
        self.assertIn("MISSING_VARIANT_ASSESSMENT", self.error("render", str(refinement)))
        self.assertFalse((folder / REFINEMENT / "report.html").exists())

    def test_keep_original_recommendation_needs_no_plan(self):
        def keep(d):
            d["recommendation"] = {"variant": None, "reason": "三個版本都換來新的低分，維持原案先驗證需求。"}
            d.pop("plan")
        _, refinement = self.idea_folder(keep)
        result = self.json_out("render", str(refinement))
        self.assertIsNone(result["recommended"])
        html = Path(result["html"]).read_text(encoding="utf-8")
        self.assertIn("建議維持原案或放棄", html)
        self.assertNotIn("實作方案", html)

    def test_warns_when_recommended_variant_does_not_improve(self):
        def worse(d):
            for score in d["variants"][1]["scores"]:
                score.update(score=1, note="下修")
            d["variants"][1]["verdict"] = "pass"

        def worse_full(d):
            for dim in d["dimensions"]:
                dim["score"] = 1
            d["verdict"] = "pass"
        _, refinement = self.idea_folder(worse, worse_full)
        warnings = self.json_out("render", str(refinement))["warnings"]
        self.assertTrue(any("沒有高於原案" in w for w in warnings))
        self.assertTrue(any("目標面向沒有提高" in w for w in warnings))

    def test_theme_from_config_argument_and_invalid_value(self):
        _, refinement = self.idea_folder()
        config = self.root / "refine.json"
        config.write_text(json.dumps({"schema_version": 1, "theme": "dark"}), encoding="utf-8")
        self.env["IDEA_REFINEMENT_CONFIG"] = str(config)
        result = self.json_out("render", str(refinement))
        self.assertEqual((result["theme"], result["theme_source"]), ("dark", "config"))
        self.assertRegex(Path(result["html"]).read_text(encoding="utf-8"), r'id="theme-dark"[^>]*\bchecked\b')
        result = self.json_out("render", str(refinement), "--theme", "light")
        self.assertEqual((result["theme"], result["theme_source"]), ("light", "argument"))
        config.write_text(json.dumps({"schema_version": 1, "theme": "sepia"}), encoding="utf-8")
        self.assertIn("theme", self.error("render", str(refinement)))

    def test_render_escapes_markup(self):
        def inject(d):
            d["variants"][0]["title"] = "<script>x</script>"
            d["recommendation"]["reason"] = "<img src=x onerror=alert(1)>"
        _, refinement = self.idea_folder(inject)
        result = self.json_out("render", str(refinement))
        html = Path(result["html"]).read_text(encoding="utf-8")
        for injected in ("<script>x", "<img src=x"):
            self.assertNotIn(injected, html)
        self.assertEqual(len(re.findall(r"<script", html)), 0)


if __name__ == "__main__":
    unittest.main()
