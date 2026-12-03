from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "skill-scan" / "scripts" / "digest_report.py"


def _issue(rule: str, severity: str, file: str, line: int, *more_lines: int) -> dict:
    occurrences = [{"file": file, "start_line": n, "end_line": n} for n in (line, *more_lines)]
    return {
        "id": rule,
        "category": "Category " + rule,
        "pattern": "Pattern " + rule,
        "severity": severity,
        "confidence": 0.8,
        "location": {"file": file, "start_line": line, "end_line": line},
        "finding": "match " + rule,
        "explanation": "long explanation that the digest drops",
        "remediation": "long remediation that the digest drops",
        "code_snippet": "snippet",
        "occurrences": occurrences,
    }


def _report(issues: list[dict], *, successful: bool = True) -> dict:
    return {
        "skill": {"name": "demo"},
        "risk_assessment": {
            "score": 100,
            "severity": "CRITICAL",
            "recommendation": "DO_NOT_INSTALL",
            "max_issue_severity": "CRITICAL",
        },
        "issues": issues,
        "metadata": {"skillspector_version": "2.13.7", "llm_requested": False},
        "execution_successful": successful,
        "analysis_completeness": {
            "coverage_percent": 90.0,
            "is_complete": False,
            "status": "partial",
            "partially_inspected_files": 1,
            "entirely_uninspected_files": 0,
            "limitations": ["big file truncated"],
        },
    }


class DigestReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.skill = self.tmp / "skill"
        (self.skill / "scripts").mkdir(parents=True)
        (self.skill / "SKILL.md").write_text(
            "\n".join(f"line {n}" for n in range(1, 21)) + "\n", encoding="utf-8"
        )
        (self.skill / "scripts" / "run.py").write_text("a = 1\neval(input())\nb = 2\n", encoding="utf-8")
        (self.tmp / "outside.txt").write_text("secret outside\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_digest(self, report: dict | str, *extra: str) -> subprocess.CompletedProcess[str]:
        report_path = self.tmp / "report.json"
        text = report if isinstance(report, str) else json.dumps(report)
        report_path.write_text(text, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(report_path), "--root", str(self.skill), *extra],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def digest(self, report: dict, *extra: str) -> dict:
        result = self.run_digest(report, *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_groups_by_rule_and_file_and_sorts_by_severity(self) -> None:
        out = self.digest(
            _report(
                [
                    _issue("E1", "MEDIUM", "SKILL.md", 3),
                    _issue("P1", "HIGH", "SKILL.md", 5),
                    _issue("P1", "HIGH", "SKILL.md", 9),
                    _issue("TT5", "CRITICAL", "scripts/run.py", 2),
                ]
            )
        )
        self.assertEqual(out["schema"], "skill-scan-digest/v1")
        self.assertEqual([f["rule"] for f in out["findings"]], ["TT5", "P1", "E1"])
        p1 = out["findings"][1]
        self.assertEqual(p1["lines"], [5, 9])
        self.assertEqual(out["counts"], {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 1, "LOW": 0, "INFO": 0})
        self.assertNotIn("explanation", p1)

    def test_includes_numbered_context_from_the_scanned_file(self) -> None:
        out = self.digest(_report([_issue("TT5", "CRITICAL", "scripts/run.py", 2)]), "--context", "1")
        context = out["findings"][0]["context"][0]
        self.assertEqual(context["line"], 2)
        self.assertEqual(
            context["text"], [{"n": 1, "text": "a = 1"}, {"n": 2, "text": "eval(input())"}, {"n": 3, "text": "b = 2"}]
        )

    def test_long_lines_are_windowed_around_the_match(self) -> None:
        long_line = "a" * 500 + " 169.254.169.254 " + "b" * 500
        (self.skill / "SKILL.md").write_text(f"x\n{long_line}\ny\n", encoding="utf-8")
        issue = _issue("SSRF1", "HIGH", "SKILL.md", 2)
        issue["finding"] = "169.254.169.254"
        out = self.digest(_report([issue]), "--context", "0")
        text = out["findings"][0]["context"][0]["text"][0]["text"]
        self.assertIn("169.254.169.254", text)
        self.assertLessEqual(len(text), 310)
        self.assertTrue(text.startswith("…") and text.endswith("…"))

    def test_refuses_context_outside_the_root(self) -> None:
        out = self.digest(_report([_issue("X1", "HIGH", "../outside.txt", 1)]))
        finding = out["findings"][0]
        self.assertEqual(finding["context"], [])
        self.assertIn("outside", finding["context_note"])
        self.assertNotIn("secret outside", json.dumps(out))

    def test_reports_completeness_and_execution_status(self) -> None:
        out = self.digest(_report([], successful=False))
        self.assertFalse(out["execution_successful"])
        self.assertEqual(out["completeness"]["status"], "partial")
        self.assertEqual(out["completeness"]["limitations"], ["big file truncated"])
        self.assertEqual(out["skillspector_version"], "2.13.7")
        self.assertEqual(out["risk"]["recommendation"], "DO_NOT_INSTALL")

    def test_min_severity_filters_but_counts_everything(self) -> None:
        out = self.digest(
            _report([_issue("E1", "MEDIUM", "SKILL.md", 3), _issue("P1", "HIGH", "SKILL.md", 5)]),
            "--min-severity",
            "HIGH",
        )
        self.assertEqual([f["rule"] for f in out["findings"]], ["P1"])
        self.assertEqual(out["counts"]["MEDIUM"], 1)
        self.assertEqual(out["omitted_below_min_severity"], 1)

    def test_rejects_invalid_report_with_actionable_error(self) -> None:
        result = self.run_digest("not json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("report.json", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_rejects_report_without_issues_list(self) -> None:
        result = self.run_digest({"risk_assessment": {}})
        self.assertEqual(result.returncode, 2)
        self.assertIn("issues", result.stderr)


if __name__ == "__main__":
    unittest.main()
