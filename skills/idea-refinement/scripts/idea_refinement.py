#!/usr/bin/env python3
"""idea-refinement helper: find the baseline assessment, create the refinement folder, render the report.

Standard library only. stdout carries one JSON object per command; errors go to stderr
as JSON and exit with a non-zero code. Requires the idea-assessment Skill at runtime.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable
from xml.sax.saxutils import escape

# python -I leaves the script folder off sys.path.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import skill_i18n  # noqa: E402

SCHEMA_VERSION = 1
SKILL_VERSION = "1.2.0"
CLI_CONTRACT_VERSION = "1.0.0"
APP_DIR = Path("command1264-skills") / "idea-refinement"
CONFIG_ENV = "IDEA_REFINEMENT_CONFIG"
DEPENDENCY_ENV = "IDEA_ASSESSMENT_SKILL_DIR"
DEPENDENCY = "idea-assessment"
INSTALL_COMMAND = "npx skills add Command1264/agent-skills"
DEFAULT_LOCALE = "zh-TW"
# Earliest date a major version may switch the default locale to en (#108, docs/agents/release.md).
DEFAULT_LOCALE_CHANGE_NOT_BEFORE = "2027-02-02"
MESSAGES = skill_i18n.Messages(Path(__file__).resolve().parent.parent / "locales", DEFAULT_LOCALE)
_t = MESSAGES.text
# Values are message keys; the label is looked up when the report is written.
VERDICTS = {"pursue": "verdict.pursue", "validate-first": "verdict.validate-first", "pass": "verdict.pass"}
DISTANCES = {"tweak": "distance.tweak", "adjacent": "distance.adjacent", "pivot": "distance.pivot"}
CONFIDENCE = {"high": "confidence.high", "medium": "confidence.medium", "low": "confidence.low"}
KEY = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CITATION = re.compile(r"\[(\d+)\]")
COLORS = ("#c0392b", "#c0392b", "#e67e22", "#d4ac0d", "#58a55c", "#1e8449")
BASELINE_COLOR = "#8c959f"
THEMES = ("auto", "light", "dark")
THEME_LABELS = {"auto": "theme.auto", "light": "theme.light", "dark": "theme.dark"}
PALETTES = {
    "light": {"bg": "#f6f8fa", "card": "#ffffff", "fg": "#1f2328", "muted": "#57606a", "line": "#d0d7de",
              "track": "#eaeef2", "pursue": "#1e8449", "validate-first": "#b7791f", "pass": "#c0392b",
              "link": "#0969da", "up": "#1a7f37", "down": "#cf222e"},
    "dark": {"bg": "#0d1117", "card": "#161b22", "fg": "#e6edf3", "muted": "#9198a1", "line": "#30363d",
             "track": "#262c36", "pursue": "#3fb950", "validate-first": "#d29922", "pass": "#f85149",
             "link": "#4493f8", "up": "#3fb950", "down": "#f85149"},
}


class CliError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- files and config


def read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise CliError("FILE_NOT_FOUND", _t("error.file_not_found", what=what, path=path)) from None
    except UnicodeDecodeError:
        raise CliError("NOT_UTF8", _t("error.not_utf8", what=what, path=path)) from None
    except (OSError, UnicodeError) as exc:
        raise CliError("FILE_UNREADABLE", _t("error.file_unreadable", what=what, path=path, error=exc)) from None
    except json.JSONDecodeError as exc:
        raise CliError("INVALID_JSON", _t("error.invalid_json", what=what, path=path, line=exc.lineno)) from None


def default_config_path() -> Path:
    home = Path.home()
    if sys.platform == "win32":
        return home / ".config" / APP_DIR / "config.json"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / APP_DIR / "config.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".config"
    return base / APP_DIR / "config.json"


def config_path_or_none() -> Path | None:
    override = os.environ.get(CONFIG_ENV)
    config_path = Path(override).expanduser() if override else default_config_path()
    if not config_path.is_file():
        if override:
            raise CliError("CONFIG_NOT_FOUND", _t("error.config_not_found", variable=CONFIG_ENV, path=config_path))
        return None
    return config_path


def load_config(config_path: Path) -> dict[str, Any]:
    """Read and validate every config field, so one bad value is reported whichever field is used."""
    config = read_json(config_path, _t("file.config"))
    if not isinstance(config, dict) or config.get("schema_version") != SCHEMA_VERSION:
        raise CliError("INVALID_CONFIG", _t("error.config_shape", version=SCHEMA_VERSION, path=config_path))
    unknown = sorted(set(config) - {"schema_version", "theme", "locale"})
    if unknown:
        raise CliError("INVALID_CONFIG", _t("error.config_unknown", fields=unknown, path=config_path))
    if config.get("theme", "auto") not in THEMES:
        raise CliError("INVALID_CONFIG", _t("error.theme", themes=_t("list.separator").join(THEMES), path=config_path))
    locale = config.get("locale")
    if locale is not None and (not isinstance(locale, str) or not locale.strip()):
        raise CliError("INVALID_CONFIG", _t("error.locale", path=config_path))
    return config


def resolve_theme(theme: str | None) -> tuple[str, str]:
    """Pick the report's initial theme: --theme, then config theme, then auto (follow the system)."""
    if theme:
        return theme, "argument"
    config_path = config_path_or_none()
    config = load_config(config_path) if config_path else {}
    value = config.get("theme", "auto")
    return value, ("config" if "theme" in config else "default")


def config_locale() -> str | None:
    """The config locale, if the config can be read; errors surface later in the command itself."""
    try:
        config_path = config_path_or_none()
        config = read_json(config_path, _t("file.config")) if config_path else None
    except CliError:
        return None
    value = config.get("locale") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value.strip() else None


# ---------------------------------------------------------------- idea-assessment dependency


def discover_dependency() -> Path:
    candidates: list[Path] = []
    override = os.environ.get(DEPENDENCY_ENV)
    if override:
        candidates.append(Path(override).expanduser())
    candidates += [
        Path(__file__).resolve().parents[2] / DEPENDENCY,
        Path.cwd() / ".agents" / "skills" / DEPENDENCY,
        Path.home() / ".agents" / "skills" / DEPENDENCY,
    ]
    for candidate in candidates:
        if (candidate / "SKILL.md").is_file() and (candidate / "scripts" / "idea_assessment.py").is_file():
            return candidate.resolve()
    raise CliError("DEPENDENCY_NOT_FOUND", _t("error.dependency_not_found", skill=DEPENDENCY, command=INSTALL_COMMAND))


def run_dependency(skill_dir: Path, *args: str) -> dict[str, Any]:
    script = skill_dir / "scripts" / "idea_assessment.py"
    environment = dict(os.environ)
    # idea-assessment writes the variant report's fixed text in the same language and
    # does not repeat the default-locale notice.
    environment[skill_i18n.LOCALE_ENVIRONMENT_VARIABLE] = MESSAGES.locale
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(script), *args],
            capture_output=True, encoding="utf-8", errors="replace", timeout=120, env=environment,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CliError("DEPENDENCY_FAILED", _t("error.dependency_cannot_run", script=script, error=exc)) from None
    if result.returncode != 0:
        # idea-assessment 1.2.0 may print a locale warning line before the JSON error.
        lines = result.stderr.strip().splitlines()
        try:
            message = json.loads(lines[-1])["error"]["message"]
        except (IndexError, ValueError, KeyError, TypeError):
            message = result.stderr.strip() or f"exit {result.returncode}"
        raise CliError("DEPENDENCY_FAILED", _t("error.dependency_failed", skill=DEPENDENCY, command=args[0], message=message))
    try:
        value = json.loads(result.stdout)
    except ValueError:
        raise CliError("DEPENDENCY_FAILED", _t("error.dependency_no_json", skill=DEPENDENCY, command=args[0])) from None
    if not isinstance(value, dict):
        raise CliError("DEPENDENCY_FAILED", _t("error.dependency_not_object", skill=DEPENDENCY, command=args[0]))
    return value


def require_dependency() -> dict[str, Any]:
    """Locate idea-assessment and check that its CLI contract is one this Skill can use."""
    skill_dir = discover_dependency()
    try:
        caps = run_dependency(skill_dir, "capabilities")
    except CliError as exc:
        raise CliError("DEPENDENCY_INCOMPATIBLE", _t("error.dependency_too_old", path=skill_dir, skill=DEPENDENCY,
                                                     error=exc, command=INSTALL_COMMAND)) from None
    problems = []
    if caps.get("skill_name") != DEPENDENCY:
        problems.append(_t("dependency.skill_name"))
    if not str(caps.get("cli_contract_version", "")).startswith("1."):
        problems.append(_t("dependency.contract"))
    if str(SCHEMA_VERSION) not in caps.get("assessment_schema_versions", []):
        problems.append(_t("dependency.schema"))
    if not {"path", "render"} <= set(caps.get("commands", [])):
        problems.append(_t("dependency.commands"))
    if problems:
        raise CliError("DEPENDENCY_INCOMPATIBLE", _t("error.dependency_incompatible", path=skill_dir, skill=DEPENDENCY,
                                                     problems=_t("list.problems").join(problems), command=INSTALL_COMMAND))
    return {"path": str(skill_dir), "skill_version": caps.get("skill_version"),
            "rubric": str(skill_dir / "references" / "rubric.md"),
            "assessment_fields": str(skill_dir / "references" / "assessment-fields.md")}


# ---------------------------------------------------------------- baseline assessment


def baseline_file(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        return path
    if not (path / "assessment.json").is_file():
        ideas = sorted((c.name for c in path.iterdir() if (c / "assessment.json").is_file()), reverse=True)
        if ideas:
            shown = _t("list.separator").join(ideas[:5]) + (_t("list.more") if len(ideas) > 5 else "")
            raise CliError("NOT_AN_ASSESSMENT_FOLDER", _t("error.assessments_folder", path=path, ideas=shown))
    return path / "assessment.json"


def load_baseline(path: Path) -> dict[str, Any]:
    data = read_json(path, _t("file.baseline"))
    dims = data.get("dimensions") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION or not isinstance(dims, list)
            or not all(isinstance(d, dict) and {"key", "label", "score"} <= set(d) for d in dims)):
        raise CliError("INVALID_BASELINE", _t("error.invalid_baseline", path=path))
    return data


def average(scores: list[int]) -> float:
    return round(sum(scores) / len(scores), 2)


def baseline_summary(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    dims = data["dimensions"]
    # The lowest three scores, keeping ties, so no equally weak dimension is dropped by list order.
    threshold = sorted(d["score"] for d in dims)[min(2, len(dims) - 1)]
    suggested = [d["key"] for d in dims if d["score"] <= max(threshold, 1)]
    return {
        "assessment": str(path), "idea": data.get("idea"), "date": data.get("date"), "verdict": data.get("verdict"),
        "average": average([d["score"] for d in dims]),
        "scores": {d["key"]: d["score"] for d in dims}, "suggested_targets": suggested,
    }


def cmd_capabilities(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "skill_name": "idea-refinement", "skill_version": SKILL_VERSION,
        "cli_contract_version": CLI_CONTRACT_VERSION, "refinement_schema_versions": [str(SCHEMA_VERSION)],
        "commands": ["capabilities", "locate", "init", "render"],
        "requires": {"skill": DEPENDENCY, "cli_contract_major": 1, "assessment_schema_version": str(SCHEMA_VERSION)},
        "locales": MESSAGES.available(), "default_locale": DEFAULT_LOCALE,
    }


def cmd_locate(args: argparse.Namespace) -> dict[str, Any]:
    dependency = require_dependency()
    if args.assessment:
        path = baseline_file(args.assessment)
        return {"dependency": dependency, "candidates": [baseline_summary(path, load_baseline(path))]}
    root = Path(run_dependency(Path(dependency["path"]), "path")["output_root"])
    candidates, skipped = [], []
    folders = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True) if root.is_dir() else []
    for folder in folders:
        path = folder / "assessment.json"
        if not path.is_file():
            continue
        try:
            summary = baseline_summary(path, load_baseline(path))
        except CliError as exc:
            skipped.append({"assessment": str(path), "reason": str(exc)})
            continue
        if args.query and args.query.lower() not in f"{folder.name} {summary['idea']}".lower():
            continue
        candidates.append(summary)
        if len(candidates) >= args.limit:
            break
    return {"dependency": dependency, "output_root": str(root), "candidates": candidates, "skipped": skipped}


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    dependency = require_dependency()
    path = baseline_file(args.assessment)
    summary = baseline_summary(path, load_baseline(path))
    try:
        date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    except ValueError:
        raise CliError("INVALID_DATE", _t("error.date", value=args.date)) from None
    folder = path.parent / f"refinement-{date.isoformat()}"
    if folder.exists():
        raise CliError("FOLDER_EXISTS", _t("error.folder_exists", path=folder))
    folder.mkdir()
    return {"folder": str(folder), "dependency": dependency, "baseline": summary}


# ---------------------------------------------------------------- refinement validation


class Checker:
    """Collects every problem in one pass so the agent can fix the JSON in one edit."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.texts: list[tuple[str, str]] = []

    def fail(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")

    def obj(self, value: Any, where: str, required: set[str], optional: frozenset[str] = frozenset()) -> bool:
        if not isinstance(value, dict):
            self.fail(where, _t("check.object"))
            return False
        for key in sorted(set(value) - required - optional):
            self.fail(f"{where}.{key}", _t("check.unknown_field"))
        for key in sorted(required - set(value)):
            self.fail(f"{where}.{key}", _t("check.missing_field"))
        return True

    def text(self, value: Any, where: str, max_len: int = 600) -> None:
        if not isinstance(value, str) or not value.strip():
            self.fail(where, _t("check.nonempty_string"))
        elif len(value) > max_len:
            self.fail(where, _t("check.too_long", maximum=max_len))
        else:
            self.texts.append((where, value))

    def array(self, value: Any, where: str, minimum: int = 1, maximum: int = 50) -> list[Any]:
        if not isinstance(value, list) or not minimum <= len(value) <= maximum:
            self.fail(where, _t("check.array", minimum=minimum, maximum=maximum))
            return []
        return value

    def texts_array(self, value: Any, where: str, minimum: int = 1, max_len: int = 300) -> None:
        for index, item in enumerate(self.array(value, where, minimum)):
            self.text(item, f"{where}[{index}]", max_len)

    def enum(self, value: Any, where: str, allowed: dict[str, str] | set[str]) -> None:
        if value not in allowed:
            self.fail(where, _t("check.one_of", values=sorted(allowed)))

    def date(self, value: Any, where: str) -> None:
        try:
            dt.date.fromisoformat(value)
        except (TypeError, ValueError):
            self.fail(where, _t("check.date"))

    def score(self, value: Any, where: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 5:
            self.fail(where, _t("check.score"))


TOP_KEYS = {"schema_version", "date", "targets", "context", "variants", "recommendation", "sources"}
EXPERIMENT_KEYS = {"hypothesis", "method", "duration", "cost", "success", "failure"}


def validate_variant(c: Checker, item: Any, where: str, baseline: dict[str, int]) -> None:
    keys = {"id", "title", "distance", "summary", "changes", "targets", "scores", "tradeoffs", "verdict", "verdict_reason"}
    if not c.obj(item, where, keys):
        return
    if not isinstance(item.get("id"), str) or not KEY.match(item["id"]):
        c.fail(f"{where}.id", _t("check.kebab_case"))
    c.text(item.get("title"), f"{where}.title", 60)
    c.enum(item.get("distance"), f"{where}.distance", DISTANCES)
    c.text(item.get("summary"), f"{where}.summary", 400)
    c.texts_array(item.get("changes"), f"{where}.changes")
    c.texts_array(item.get("tradeoffs"), f"{where}.tradeoffs")
    c.enum(item.get("verdict"), f"{where}.verdict", VERDICTS)
    c.text(item.get("verdict_reason"), f"{where}.verdict_reason", 300)
    for index, key in enumerate(c.array(item.get("targets"), f"{where}.targets", 1, 9)):
        if key not in baseline:
            c.fail(f"{where}.targets[{index}]", _t("check.not_a_dimension", field=key))
    seen: set[str] = set()
    for index, score in enumerate(c.array(item.get("scores"), f"{where}.scores", 1, 20)):
        at = f"{where}.scores[{index}]"
        if not c.obj(score, at, {"key", "score", "confidence"}, frozenset({"note"})):
            continue
        key = score.get("key")
        if key not in baseline:
            c.fail(f"{at}.key", _t("check.not_a_dimension", field=key))
        elif key in seen:
            c.fail(f"{at}.key", _t("check.duplicate_key", field=key))
        seen.add(key)
        c.score(score.get("score"), f"{at}.score")
        c.enum(score.get("confidence"), f"{at}.confidence", CONFIDENCE)
        if "note" in score:
            c.text(score["note"], f"{at}.note", 300)
        elif key in baseline and score.get("score") != baseline[key]:
            c.fail(f"{at}.note", _t("check.note_required"))
    missing = sorted(set(baseline) - seen)
    if missing:
        c.fail(f"{where}.scores", _t("check.missing_dimensions", keys=missing))


def validate_refinement(data: Any, baseline: dict[str, int]) -> list[str]:
    c = Checker()
    if not c.obj(data, "$", TOP_KEYS, frozenset({"plan"})):
        return c.errors
    if data.get("schema_version") != SCHEMA_VERSION:
        c.fail("$.schema_version", _t("check.equals", value=SCHEMA_VERSION))
    c.date(data.get("date"), "$.date")
    for index, item in enumerate(c.array(data.get("targets"), "$.targets", 1, 9)):
        where = f"$.targets[{index}]"
        if c.obj(item, where, {"key", "reason"}):
            if item.get("key") not in baseline:
                c.fail(f"{where}.key", _t("check.not_a_dimension", field=item.get("key")))
            c.text(item.get("reason"), f"{where}.reason", 300)
    for index, item in enumerate(c.array(data.get("context"), "$.context")):
        where = f"$.context[{index}]"
        if c.obj(item, where, {"label", "value", "assumed"}):
            c.text(item.get("label"), f"{where}.label", 40)
            c.text(item.get("value"), f"{where}.value", 500)
            if not isinstance(item.get("assumed"), bool):
                c.fail(f"{where}.assumed", _t("check.boolean"))
    variants = c.array(data.get("variants"), "$.variants", 3, 5)
    for index, item in enumerate(variants):
        validate_variant(c, item, f"$.variants[{index}]", baseline)
    ids = [v.get("id") for v in variants if isinstance(v, dict)]
    if len(ids) != len(set(ids)):
        c.fail("$.variants", _t("check.duplicate_ids"))
    distances = {v.get("distance") for v in variants if isinstance(v, dict)}
    if variants and len(distances) < 2:
        c.fail("$.variants", _t("check.distances"))
    rec = data.get("recommendation")
    chosen = None
    if c.obj(rec, "$.recommendation", {"variant", "reason"}):
        chosen = rec.get("variant")
        if chosen is not None and chosen not in ids:
            c.fail("$.recommendation.variant", _t("check.recommendation"))
        c.text(rec.get("reason"), "$.recommendation.reason", 400)
    plan = data.get("plan")
    if chosen is None and plan is not None:
        c.fail("$.plan", _t("check.plan_without_variant"))
    elif chosen is not None and plan is None:
        c.fail("$.plan", _t("check.plan_required"))
    elif plan is not None:
        validate_plan(c, plan)
    source_ids: set[int] = set()
    for index, item in enumerate(c.array(data.get("sources"), "$.sources", 0, 200)):
        where = f"$.sources[{index}]"
        if not c.obj(item, where, {"id", "title", "url", "accessed"}):
            continue
        sid = item.get("id")
        if isinstance(sid, bool) or not isinstance(sid, int) or sid < 1:
            c.fail(f"{where}.id", _t("check.positive_integer"))
        elif sid in source_ids:
            c.fail(f"{where}.id", _t("check.duplicate_id", id=sid))
        else:
            source_ids.add(sid)
        c.text(item.get("title"), f"{where}.title", 200)
        if not isinstance(item.get("url"), str) or not re.match(r"^https?://[^\s\"'<>]+$", item["url"]):
            c.fail(f"{where}.url", _t("check.url"))
        c.date(item.get("accessed"), f"{where}.accessed")
    for where, value in c.texts:
        for ref in CITATION.findall(value):
            if int(ref) not in source_ids:
                c.fail(where, _t("check.citation", ref=ref))
    return c.errors


def validate_plan(c: Checker, plan: Any) -> None:
    keys = {"mvp_scope", "out_of_scope", "stack", "milestones", "experiment", "kill_criteria"}
    if not c.obj(plan, "$.plan", keys):
        return
    c.texts_array(plan.get("mvp_scope"), "$.plan.mvp_scope")
    c.texts_array(plan.get("out_of_scope"), "$.plan.out_of_scope")
    c.texts_array(plan.get("kill_criteria"), "$.plan.kill_criteria")
    for index, item in enumerate(c.array(plan.get("stack"), "$.plan.stack")):
        where = f"$.plan.stack[{index}]"
        if c.obj(item, where, {"choice", "reason"}):
            c.text(item.get("choice"), f"{where}.choice", 80)
            c.text(item.get("reason"), f"{where}.reason", 300)
    last = 0
    for index, item in enumerate(c.array(plan.get("milestones"), "$.plan.milestones", 1, 26)):
        where = f"$.plan.milestones[{index}]"
        if not c.obj(item, where, {"week", "goal", "deliverable"}):
            continue
        week = item.get("week")
        if isinstance(week, bool) or not isinstance(week, int) or week < 1:
            c.fail(f"{where}.week", _t("check.positive_integer"))
        elif week < last:
            c.fail(f"{where}.week", _t("check.weeks_order"))
        else:
            last = week
        c.text(item.get("goal"), f"{where}.goal", 200)
        c.text(item.get("deliverable"), f"{where}.deliverable", 200)
    experiment = plan.get("experiment")
    if c.obj(experiment, "$.plan.experiment", EXPERIMENT_KEYS):
        for key in sorted(EXPERIMENT_KEYS - {"method"}):
            if key in experiment:
                c.text(experiment[key], f"$.plan.experiment.{key}", 400)
        c.texts_array(experiment.get("method"), "$.plan.experiment.method")


def check_full_assessment(dependency: Path, folder: Path, variant: dict[str, Any]) -> dict[str, Any]:
    """Render the recommended variant's assessment with idea-assessment and require matching scores."""
    path = folder / variant["id"] / "assessment.json"
    if not path.is_file():
        raise CliError("MISSING_VARIANT_ASSESSMENT", _t("error.missing_variant", path=path))
    rendered = run_dependency(dependency, "render", str(path))
    data = read_json(path, _t("file.variant"))
    full = {d["key"]: d["score"] for d in data["dimensions"]}
    expected = {s["key"]: s["score"] for s in variant["scores"]}
    problems = [_t("mismatch.score", field=key, actual=full.get(key), expected=value)
                for key, value in expected.items() if full.get(key) != value]
    if set(full) != set(expected):
        problems.append(_t("mismatch.dimensions", keys=sorted(set(full) ^ set(expected))))
    if data.get("verdict") != variant["verdict"]:
        problems.append(_t("mismatch.verdict", actual=data.get("verdict"), expected=variant["verdict"]))
    if problems:
        raise CliError("VARIANT_MISMATCH", _t("error.variant_mismatch", path=path, problems=_t("list.problems").join(problems)))
    return {"assessment": str(path), "html": rendered.get("html")}


# ---------------------------------------------------------------- report model


def build_model(data: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    dims = [{"key": d["key"], "label": d["label"], "score": d["score"]} for d in baseline["dimensions"]]
    base_avg = average([d["score"] for d in dims])
    variants = []
    for v in data["variants"]:
        scores = {s["key"]: s for s in v["scores"]}
        avg = average([scores[d["key"]]["score"] for d in dims])
        variants.append({**v, "score_map": scores, "average": avg, "delta": round(avg - base_avg, 2)})
    chosen = data["recommendation"]["variant"]
    focus = next((v for v in variants if v["id"] == chosen), None) or max(variants, key=lambda v: v["average"])
    warnings = []
    for v in variants:
        flat = [k for k in v["targets"] if v["score_map"][k]["score"] <= baseline_score(dims, k)]
        if flat:
            warnings.append(_t("warning.targets_flat", id=v["id"], keys=flat))
    if chosen and focus["average"] <= base_avg:
        warnings.append(_t("warning.not_better", id=chosen, average=focus["average"], baseline=base_avg))
    return {"dims": dims, "base_avg": base_avg, "variants": variants, "focus": focus,
            "chosen": chosen, "warnings": warnings}


def baseline_score(dims: list[dict[str, Any]], key: str) -> int:
    return next(d["score"] for d in dims if d["key"] == key)


def delta_text(delta: float) -> str:
    return f"+{delta:g}" if delta > 0 else (f"{delta:g}" if delta < 0 else "±0")


def change_text(old: int, new: int) -> str:
    return _t("report.change", old=old, new=new, delta=delta_text(new - old))


def baseline_average(model: dict[str, Any]) -> str:
    return _t("report.baseline_average", average=f"{model['base_avg']:g}")


def variant_average(variant: dict[str, Any]) -> str:
    return _t("report.variant_average", title=variant["title"], average=f"{variant['average']:g}")


def average_delta(average_value: float, delta: float) -> str:
    return _t("report.average_delta", average=f"{average_value:g}", delta=delta_text(delta))


# ---------------------------------------------------------------- SVG


def render_svg(model: dict[str, Any], idea: str, theme: str) -> str:
    dims, focus = model["dims"], model["focus"]
    label_w, track_w, row_h, top, pad = 190, 400, 46, 84, 16
    width, height = pad + label_w + track_w + 110 + pad, top + row_h * len(dims) + 30
    p = PALETTES["dark" if theme == "dark" else "light"]
    bg = p["bg"] if theme == "dark" else p["card"]
    dark = PALETTES["dark"]
    style = (f'<style>@media (prefers-color-scheme: dark){{.bg{{fill:{dark["bg"]}}}.label{{fill:{dark["fg"]}}}'
             f'.track{{fill:{dark["track"]}}}.meta{{fill:{dark["muted"]}}}}}</style>') if theme == "auto" else ""
    x0 = pad + label_w
    title = _t("report.chart_title", idea=idea, variant=focus["title"])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="system-ui, sans-serif" role="img">' + style,
        f"<title>{escape(title)}</title>",
        f'<rect class="bg" width="{width}" height="{height}" fill="{bg}"/>',
        f'<text class="label" x="{pad}" y="30" font-size="17" font-weight="600" fill="{p["fg"]}">{escape(title)}</text>',
        f'<rect x="{pad}" y="46" width="12" height="12" rx="2" fill="{BASELINE_COLOR}"/>'
        f'<text class="meta" x="{pad + 18}" y="57" font-size="12" fill="{p["muted"]}">'
        f'{escape(baseline_average(model))}</text>',
        f'<rect x="{pad + 170}" y="46" width="12" height="12" rx="2" fill="{COLORS[4]}"/>'
        f'<text class="meta" x="{pad + 188}" y="57" font-size="12" fill="{p["muted"]}">'
        f'{escape(variant_average(focus))}</text>',
    ]
    for index, dim in enumerate(dims):
        y = top + index * row_h
        new = focus["score_map"][dim["key"]]["score"]
        change = new - dim["score"]
        parts += [
            f'<text class="label" x="{x0 - 12}" y="{y + 20}" font-size="14" text-anchor="end" fill="{p["fg"]}">{escape(dim["label"])}</text>',
            f'<rect class="track" x="{x0}" y="{y + 2}" width="{track_w}" height="14" rx="3" fill="{p["track"]}"/>',
            f'<rect class="base" x="{x0}" y="{y + 2}" width="{track_w * dim["score"] / 5:.1f}" height="14" rx="3" fill="{BASELINE_COLOR}"/>',
            f'<rect class="track" x="{x0}" y="{y + 19}" width="{track_w}" height="14" rx="3" fill="{p["track"]}"/>',
            f'<rect class="bar" x="{x0}" y="{y + 19}" width="{track_w * new / 5:.1f}" height="14" rx="3" fill="{COLORS[new]}"/>',
            f'<text class="meta" x="{x0 + track_w + 10}" y="{y + 22}" font-size="13" fill="{p["muted"]}">'
            f'{escape(change_text(dim["score"], new))}</text>',
        ]
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------- HTML


def palette_css(name: str) -> str:
    return f"color-scheme:{name};" + ";".join(f"--{key}:{value}" for key, value in PALETTES[name].items())


# Three radio buttons read by :has() switch the theme, so the report stays script-free.
HTML_STYLE = (
    f":root{{{palette_css('light')}}}\n"
    f"@media (prefers-color-scheme: dark){{:root{{{palette_css('dark')}}}}}\n"
    f":root:has(#theme-light:checked){{{palette_css('light')}}}\n"
    f":root:has(#theme-dark:checked){{{palette_css('dark')}}}\n"
    """
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,-apple-system,"Segoe UI","Noto Sans TC",sans-serif}
main{max-width:960px;margin:0 auto;padding:24px 16px 48px}
header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-start;gap:12px}
header h1{font-size:1.6rem;line-height:1.3;margin:0 0 4px}
header p{margin:0;color:var(--muted)}
.theme{display:flex;border:1px solid var(--line);border-radius:999px;padding:2px;background:var(--card);margin:0}
.theme input{position:absolute;opacity:0;width:1px;height:1px;margin:0}
.theme label{padding:4px 12px;border-radius:999px;cursor:pointer;color:var(--muted);font-size:.9rem;white-space:nowrap}
.theme label:has(:checked){background:var(--track);color:var(--fg);font-weight:600}
.theme label:has(:focus-visible){outline:2px solid var(--link);outline-offset:1px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;margin-top:16px}
.verdict{border-left:6px solid var(--v)}
.verdict .label{font-size:1.4rem;font-weight:700;color:var(--v)}
.verdict p{margin:8px 0 0}
.warn{border-left:6px solid var(--validate-first)}
.legend{display:flex;flex-wrap:wrap;gap:4px 20px;color:var(--muted);font-size:.9rem;margin-bottom:12px}
.legend i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.bars{display:grid;gap:12px}
.row{display:grid;grid-template-columns:minmax(6em,max-content) 1fr 6.5em;gap:4px 12px;align-items:center}
.row .pair{display:grid;gap:3px}
.row .track{height:12px;border-radius:3px;background:var(--track);overflow:hidden}
.row .bar{display:block;height:100%;border-radius:3px}
.row .val{color:var(--muted);font-size:.9rem;white-space:nowrap}
@media (max-width:560px){.row{grid-template-columns:1fr auto}.row .dim{grid-column:1/-1}}
h2{font-size:1.15rem;margin:0}
h3{font-size:1rem;margin:16px 0 6px}
details>summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;align-items:center;gap:12px}
details>summary::-webkit-details-marker{display:none}
details>summary::after{content:"\\FF0B";color:var(--muted)}
details[open]>summary::after{content:"\\FF0D"}
details[open]>summary{margin-bottom:12px}
.badge{font-size:.8rem;color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:1px 8px;margin-left:8px;white-space:nowrap}
.table-wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.95rem}
th,td{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;white-space:nowrap}
td.num{white-space:nowrap}
.up{color:var(--up)}.down{color:var(--down)}
a{color:var(--link)}
.cite{font-size:.8em;text-decoration:none}
.assumed,.muted{color:var(--muted)}
.assumed{font-size:.85em}
ol,ul{margin:0;padding-left:1.4em}
dl{display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;margin:0}
dt{color:var(--muted)}dd{margin:0}
"""
)


def html_text(value: str) -> str:
    return CITATION.sub(r'<a class="cite" href="#src-\1">[\1]</a>', escape(value))


def html_list(items: list[str], tag: str = "ul") -> str:
    return f"<{tag}>" + "".join(f"<li>{html_text(i)}</li>" for i in items) + f"</{tag}>"


def html_section(title: str, body: str, open_: bool, badge: str = "") -> str:
    extra = f'<span class="badge">{escape(badge)}</span>' if badge else ""
    return (f'<details class="card"{" open" if open_ else ""}><summary><h2>{escape(title)}{extra}</h2></summary>'
            f"{body}</details>")


def change_cell(new: int, old: int) -> str:
    change = new - old
    cls = "up" if change > 0 else ("down" if change < 0 else "muted")
    return f'<td class="num">{new} <span class="{cls}">{delta_text(change)}</span></td>'


def html_theme_switch(theme: str) -> str:
    return f'<fieldset class="theme" aria-label="{escape(_t("report.theme_label"))}">' + "".join(
        f'<label><input type="radio" name="theme" id="theme-{name}" value="{name}"'
        + (" checked" if name == theme else "") + f">{escape(_t(THEME_LABELS[name]))}</label>"
        for name in THEMES
    ) + "</fieldset>"


def html_compare(model: dict[str, Any]) -> str:
    focus = model["focus"]
    rows = []
    for dim in model["dims"]:
        new = focus["score_map"][dim["key"]]["score"]
        rows.append(
            f'<div class="row"><span class="dim">{escape(dim["label"])}</span><span class="pair">'
            f'<span class="track"><span class="bar" style="width:{20 * dim["score"]}%;background:{BASELINE_COLOR}"></span></span>'
            f'<span class="track"><span class="bar" style="width:{20 * new}%;background:{COLORS[new]}"></span></span></span>'
            f'<span class="val">{escape(change_text(dim["score"], new))}</span></div>'
        )
    legend = (f'<div class="legend"><span><i style="background:{BASELINE_COLOR}"></i>{escape(baseline_average(model))}</span>'
              f'<span><i style="background:{COLORS[4]}"></i>{escape(variant_average(focus))}</span></div>')
    label = escape(_t("report.compare_label"))
    return f'<section class="card" aria-label="{label}">{legend}<div class="bars">{"".join(rows)}</div></section>'


def html_matrix(model: dict[str, Any]) -> str:
    head = "".join(f"<th>{escape(v['title'])}</th>" for v in model["variants"])
    body = "".join(
        f"<tr><td>{escape(d['label'])}</td><td class=\"num\">{d['score']}</td>"
        + "".join(change_cell(v["score_map"][d["key"]]["score"], d["score"]) for v in model["variants"]) + "</tr>"
        for d in model["dims"]
    )
    foot = (f"<tr><th>{escape(_t('report.average'))}</th><th>{model['base_avg']:g}</th>"
            + "".join(f"<th>{escape(average_delta(v['average'], v['delta']))}</th>" for v in model["variants"]) + "</tr>")
    return (f'<div class="table-wrap"><table><thead><tr><th>{escape(_t("col.dimension"))}</th>'
            f'<th>{escape(_t("report.original"))}</th>{head}</tr></thead>'
            f"<tbody>{body}{foot}</tbody></table></div>")


def term(key: str, value_html: str) -> str:
    return f"<dt>{escape(_t(key))}</dt><dd>{value_html}</dd>"


def table_head(*keys: str) -> str:
    return "".join(f"<th>{escape(_t(key))}</th>" for key in keys)


def html_variant(v: dict[str, Any], model: dict[str, Any], full: dict[str, Any] | None) -> str:
    notes = "".join(
        f"<tr><td>{escape(d['label'])}</td>{change_cell(v['score_map'][d['key']]['score'], d['score'])}"
        f"<td>{escape(_t(CONFIDENCE[v['score_map'][d['key']]['confidence']]))}</td>"
        f"<td>{html_text(v['score_map'][d['key']].get('note', _t('report.keep_note')))}</td></tr>"
        for d in model["dims"]
    )
    link = (f'<p><a href="{escape(v["id"])}/report.html">{escape(_t("report.full_report"))}</a></p>' if full else "")
    verdict = escape(_t(VERDICTS[v["verdict"]]))
    body = (f"<p>{html_text(v['summary'])}</p>{link}<dl>"
            + term("report.estimated_verdict",
                   _t("report.verdict_reason", verdict=verdict, reason=html_text(v["verdict_reason"])))
            + term("report.changes", html_list(v["changes"])) + term("report.tradeoffs", html_list(v["tradeoffs"]))
            + f'</dl><h3>{escape(_t("report.dimension_estimates"))}</h3><div class="table-wrap"><table><thead><tr>'
            + table_head("col.dimension", "col.score", "col.confidence", "col.rationale")
            + f"</tr></thead><tbody>{notes}</tbody></table></div>")
    badge = _t("report.badge", distance=_t(DISTANCES[v["distance"]]), average=f"{v['average']:g}", delta=delta_text(v["delta"]))
    suffix = _t("report.recommended_suffix") if v["id"] == model["chosen"] else ""
    return html_section(v["title"] + suffix, body, v["id"] == model["chosen"], badge)


def html_plan(plan: dict[str, Any]) -> str:
    stack = "".join(f"<dt>{escape(s['choice'])}</dt><dd>{html_text(s['reason'])}</dd>" for s in plan["stack"])
    milestones = "".join(
        f"<tr><td class=\"num\">{escape(_t('report.week', week=m['week']))}</td><td>{html_text(m['goal'])}</td>"
        f"<td>{html_text(m['deliverable'])}</td></tr>"
        for m in plan["milestones"]
    )
    exp = plan["experiment"]
    h3 = lambda key: f"<h3>{escape(_t(key))}</h3>"
    return (h3("report.mvp_scope") + html_list(plan["mvp_scope"]) + h3("report.out_of_scope") + html_list(plan["out_of_scope"])
            + h3("report.stack") + f"<dl>{stack}</dl>"
            + h3("report.milestones") + '<div class="table-wrap"><table><thead><tr>'
            + table_head("col.time", "col.goal", "col.deliverable") + f"</tr></thead><tbody>{milestones}</tbody></table></div>"
            + h3("report.experiment") + "<dl>" + term("exp.hypothesis", html_text(exp["hypothesis"]))
            + term("exp.method", html_list(exp["method"], "ol")) + term("exp.duration", html_text(exp["duration"]))
            + term("exp.cost", html_text(exp["cost"])) + term("exp.success", html_text(exp["success"]))
            + term("exp.failure", html_text(exp["failure"])) + "</dl>"
            + h3("report.kill_criteria") + html_list(plan["kill_criteria"]))


def render_html(data: dict[str, Any], baseline: dict[str, Any], model: dict[str, Any],
                full: dict[str, Any] | None, theme: str) -> str:
    chosen = model["focus"] if model["chosen"] else None
    verdict = chosen["verdict"] if chosen else "pass"
    label = _t("report.recommend", title=chosen["title"]) if chosen else _t("report.keep_original")
    warnings = ("".join(f"<li>{escape(w)}</li>" for w in model["warnings"]))
    targets = "".join(
        f"<dt>{escape(next(d['label'] for d in model['dims'] if d['key'] == t['key']))}</dt><dd>{html_text(t['reason'])}</dd>"
        for t in data["targets"]
    )
    context = "".join(
        f"<dt>{escape(c['label'])}</dt><dd>{html_text(c['value'])}"
        + (f' <span class="assumed">{escape(_t("report.assumed"))}</span>' if c["assumed"] else "") + "</dd>"
        for c in data["context"]
    )
    sources = "".join(
        f'<li id="src-{s["id"]}" value="{s["id"]}">{escape(s["title"])}{escape(_t("title.separator"))}'
        f'<a href="{escape(s["url"], {chr(34): "&quot;"})}" rel="noreferrer">{escape(s["url"])}</a>'
        f'<span class="muted">{escape(_t("report.accessed", date=s["accessed"]))}</span></li>'
        for s in sorted(data["sources"], key=lambda s: s["id"])
    )
    title = escape(baseline["idea"])
    sections = [
        html_section(_t("report.targets"), f"<dl>{targets}</dl>", True),
        html_section(_t("report.all_scores"), html_matrix(model), True, _t("report.estimated_badge")),
        *[html_variant(v, model, full if v["id"] == model["chosen"] else None) for v in model["variants"]],
    ]
    if data.get("plan"):
        sections.append(html_section(_t("report.plan"), html_plan(data["plan"]), True, chosen["title"] if chosen else ""))
    sections.append(html_section(_t("report.context"), f"<dl>{context}</dl>", False))
    no_sources = f'<p class="muted">{escape(_t("report.no_sources"))}</p>'
    sections.append(html_section(_t("report.sources"), f"<ol>{sources}</ol>" if sources else no_sources, False))
    subtitle = _t("report.subtitle", date=data["date"], baseline_date=baseline.get("date"),
                  verdict=_t(VERDICTS.get(baseline.get("verdict"), "verdict.unknown")))
    return (
        "<!doctype html>\n"
        f'<html lang="{_t("html.lang")}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(_t('report.page_title', idea=baseline['idea']))}</title><style>{HTML_STYLE}</style></head><body><main>"
        f"<header><div><h1>{title}</h1><p>{escape(subtitle)}</p></div>{html_theme_switch(theme)}</header>"
        f'<section class="card verdict" style="--v:var(--{verdict})"><div class="label">{escape(label)}</div>'
        f"<p>{html_text(data['recommendation']['reason'])}</p></section>"
        + (f'<section class="card warn"><h2>{escape(_t("report.warnings"))}</h2><ul>{warnings}</ul></section>' if warnings else "")
        + html_compare(model) + "".join(sections) + "</main></body></html>\n"
    )


# ---------------------------------------------------------------- Markdown


def md(text: str) -> str:
    return re.sub(r"([\\`*_<>|!])", r"\\\1", " ".join(text.split()))


def render_markdown(data: dict[str, Any], baseline: dict[str, Any], model: dict[str, Any]) -> str:
    chosen = model["focus"] if model["chosen"] else None
    label = lambda key: _t("md.label", label=_t(key))
    item = lambda name, value: "- " + _t("md.item", label=name, value=value)
    out = [f"# {_t('report.page_title', idea=md(baseline['idea']))}", "",
           _t("md.dates", date=data["date"], baseline_date=baseline.get("date")), "",
           f"**{md(_t('report.recommend', title=chosen['title'])) if chosen else _t('report.keep_original')}**", "",
           md(data["recommendation"]["reason"]), ""]
    if model["warnings"]:
        out += [f"## {_t('report.warnings')}", ""] + [f"- {md(w)}" for w in model["warnings"]] + [""]
    head = " | ".join(md(v["title"]) for v in model["variants"])
    out += [f"## {_t('md.scores_heading')}", "", f"| {_t('col.dimension')} | {_t('report.original')} | {head} |",
            "| --- | --- |" + " --- |" * len(model["variants"])]
    for d in model["dims"]:
        cells = " | ".join(
            f"{v['score_map'][d['key']]['score']} ({delta_text(v['score_map'][d['key']]['score'] - d['score'])})"
            for v in model["variants"])
        out.append(f"| {md(d['label'])} | {d['score']} | {cells} |")
    out.append(f"| {_t('report.average')} | {model['base_avg']:g} | " + " | ".join(
        f"{v['average']:g} ({delta_text(v['delta'])})" for v in model["variants"]) + " |")
    for v in model["variants"]:
        out += ["", "## " + _t("md.variant_heading", title=md(v["title"]), distance=_t(DISTANCES[v["distance"]])), "",
                md(v["summary"]), "",
                _t("md.estimated_verdict", verdict=_t(VERDICTS[v["verdict"]]), reason=md(v["verdict_reason"])), "",
                label("report.changes"), ""]
        out += [f"- {md(c)}" for c in v["changes"]] + ["", label("report.tradeoffs"), ""] + [f"- {md(t)}" for t in v["tradeoffs"]]
    plan = data.get("plan")
    if plan:
        out += ["", f"## {_t('report.plan')}", "", label("report.mvp_scope"), ""] + [f"- {md(i)}" for i in plan["mvp_scope"]]
        out += ["", label("report.out_of_scope"), ""] + [f"- {md(i)}" for i in plan["out_of_scope"]]
        out += ["", label("report.stack"), ""] + [item(md(s["choice"]), md(s["reason"])) for s in plan["stack"]]
        out += ["", f"| {_t('col.time')} | {_t('col.goal')} | {_t('col.deliverable')} |", "| --- | --- | --- |"]
        out += [f"| {_t('report.week', week=m['week'])} | {md(m['goal'])} | {md(m['deliverable'])} |" for m in plan["milestones"]]
        exp = plan["experiment"]
        out += ["", _t("md.experiment", hypothesis=md(exp["hypothesis"]), duration=md(exp["duration"]), cost=md(exp["cost"])), ""]
        out += [f"{i}. {md(m)}" for i, m in enumerate(exp["method"], 1)]
        out += ["", _t("md.item", label=_t("exp.success"), value=md(exp["success"])), "",
                _t("md.item", label=_t("exp.failure"), value=md(exp["failure"])), "", label("report.kill_criteria"), ""]
        out += [f"- {md(k)}" for k in plan["kill_criteria"]]
    if data["sources"]:
        out += ["", f"## {_t('report.sources')}", ""] + [
            _t("md.source", id=s["id"], title=md(s["title"]), url=s["url"], date=s["accessed"])
            for s in sorted(data["sources"], key=lambda s: s["id"])]
    return "\n".join(out) + "\n"


def cmd_render(args: argparse.Namespace) -> dict[str, Any]:
    source = Path(args.refinement).expanduser().resolve()
    folder = source.parent
    baseline_path = folder.parent / "assessment.json"
    baseline = load_baseline(baseline_path)
    data = read_json(source, _t("file.refinement"))
    base_scores = {d["key"]: d["score"] for d in baseline["dimensions"]}
    errors = validate_refinement(data, base_scores)
    if errors:
        raise CliError("INVALID_REFINEMENT", _t("error.invalid_refinement", errors=_t("list.problems").join(errors)))
    theme, theme_source = resolve_theme(args.theme)
    dependency = require_dependency()
    model = build_model(data, baseline)
    full = check_full_assessment(Path(dependency["path"]), folder, model["focus"]) if model["chosen"] else None
    files = {"svg": folder / "chart.svg", "html": folder / "report.html", "markdown": folder / "report.md"}
    files["svg"].write_text(render_svg(model, baseline["idea"], theme), encoding="utf-8", newline="\n")
    files["html"].write_text(render_html(data, baseline, model, full, theme), encoding="utf-8", newline="\n")
    files["markdown"].write_text(render_markdown(data, baseline, model), encoding="utf-8", newline="\n")
    return {"schema_version": SCHEMA_VERSION, **{k: str(v) for k, v in files.items()},
            "baseline": str(baseline_path), "recommended": model["chosen"], "variant_report": full,
            "averages": {"baseline": model["base_avg"], **{v["id"]: v["average"] for v in model["variants"]}},
            "warnings": model["warnings"], "theme": theme, "theme_source": theme_source}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="idea_refinement.py", description=__doc__)
    # main() removes --locale before parsing; it is listed here only for --help.
    parser.add_argument("--locale", help=_t("help.locale"))
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, func: Callable[[argparse.Namespace], dict[str, Any]], help_: str) -> argparse.ArgumentParser:
        command = sub.add_parser(name, help=help_)
        command.set_defaults(func=func)
        return command

    add("capabilities", cmd_capabilities, _t("help.capabilities"))
    locate = add("locate", cmd_locate, _t("help.locate"))
    locate.add_argument("--assessment", help=_t("help.locate_assessment"))
    locate.add_argument("--query", help=_t("help.query"))
    locate.add_argument("--limit", type=int, default=10, help=_t("help.limit"))
    init = add("init", cmd_init, _t("help.init"))
    init.add_argument("--assessment", required=True, help=_t("help.init_assessment"))
    init.add_argument("--date", help=_t("help.date"))
    render = add("render", cmd_render, _t("help.render"))
    render.add_argument("refinement", help=_t("help.refinement"))
    render.add_argument("--theme", choices=THEMES, help=_t("help.theme"))
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    arguments, locale_option, locale_error = skill_i18n.split_locale_option(
        sys.argv[1:] if argv is None else argv
    )
    requested = skill_i18n.requested_locale(locale_option, os.environ) or config_locale()
    MESSAGES.select(requested, lambda message: print(message, file=sys.stderr))
    if not requested:
        print(_t("locale.default_changing", date=DEFAULT_LOCALE_CHANGE_NOT_BEFORE), file=sys.stderr)
    try:
        if locale_error is not None:
            raise CliError("USAGE_ERROR", _t("error.locale_missing_value"))
        args = build_parser().parse_args(arguments)
        result = args.func(args)
    except CliError as exc:
        print(json.dumps({"error": {"code": exc.code, "message": str(exc)}}, ensure_ascii=False), file=sys.stderr)
        return 2
    except OSError as exc:
        print(json.dumps({"error": {"code": "OS_ERROR", "message": str(exc)}}, ensure_ascii=False), file=sys.stderr)
        return 2
    finally:
        MESSAGES.select(None)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
