#!/usr/bin/env python3
"""idea-assessment helper: resolve the private report folder and render score charts.

Standard library only. stdout carries one JSON object per command; errors go to stderr
as JSON and exit with a non-zero code.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from xml.sax.saxutils import escape

# python -I (used by idea-refinement) leaves the script folder off sys.path.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import skill_i18n  # noqa: E402

SCHEMA_VERSION = 1
SKILL_VERSION = "1.3.0"
CLI_CONTRACT_VERSION = "1.0.0"
APP_DIR = Path("command1264-skills") / "idea-assessment"
CONFIG_ENV = "IDEA_ASSESSMENT_CONFIG"
DEFAULT_LOCALE = "zh-TW"
# Earliest date a major version may switch the default locale to en (#108, docs/agents/release.md).
DEFAULT_LOCALE_CHANGE_NOT_BEFORE = "2027-02-02"
MESSAGES = skill_i18n.Messages(Path(__file__).resolve().parent.parent / "locales", DEFAULT_LOCALE)
_t = MESSAGES.text
# Values are message keys; the label is looked up when the report is written.
VERDICTS = {"pursue": "verdict.pursue", "validate-first": "verdict.validate-first", "pass": "verdict.pass"}
CONFIDENCE = {"high": "confidence.high", "medium": "confidence.medium", "low": "confidence.low"}
KEY = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
COLORS = ("#c0392b", "#c0392b", "#e67e22", "#d4ac0d", "#58a55c", "#1e8449")
THEMES = ("auto", "light", "dark")
THEME_LABELS = {"auto": "theme.auto", "light": "theme.light", "dark": "theme.dark"}
PALETTES = {
    "light": {"bg": "#f6f8fa", "card": "#ffffff", "fg": "#1f2328", "muted": "#57606a", "line": "#d0d7de",
              "track": "#eaeef2", "pursue": "#1e8449", "validate-first": "#b7791f", "pass": "#c0392b", "link": "#0969da"},
    "dark": {"bg": "#0d1117", "card": "#161b22", "fg": "#e6edf3", "muted": "#9198a1", "line": "#30363d",
             "track": "#262c36", "pursue": "#3fb950", "validate-first": "#d29922", "pass": "#f85149", "link": "#4493f8"},
}


class CliError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def home() -> Path:
    return Path.home()


def default_data_root() -> Path:
    if sys.platform == "win32":
        return home() / ".local" / "share" / APP_DIR
    if sys.platform == "darwin":
        return home() / "Library" / "Application Support" / APP_DIR
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home() / ".local" / "share"
    return base / APP_DIR


def default_config_path() -> Path:
    if sys.platform == "win32":
        return home() / ".config" / APP_DIR / "config.json"
    if sys.platform == "darwin":
        return home() / "Library" / "Application Support" / APP_DIR / "config.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home() / ".config"
    return base / APP_DIR / "config.json"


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


def config_location() -> tuple[Path, bool]:
    override = os.environ.get(CONFIG_ENV)
    config_path = Path(override).expanduser() if override else default_config_path()
    config_exists = config_path.is_file()
    if override and not config_exists:
        raise CliError("CONFIG_NOT_FOUND", _t("error.config_not_found", variable=CONFIG_ENV, path=config_path))
    return config_path, config_exists


def load_config(config_path: Path) -> dict[str, Any]:
    """Read and validate every config field, so one bad value is reported whichever command runs."""
    config = read_json(config_path, _t("file.config"))
    if not isinstance(config, dict) or config.get("schema_version") != SCHEMA_VERSION:
        raise CliError("INVALID_CONFIG", _t("error.config_shape", version=SCHEMA_VERSION, path=config_path))
    unknown = sorted(set(config) - {"schema_version", "output_root", "theme", "locale"})
    if unknown:
        raise CliError("INVALID_CONFIG", _t("error.config_unknown", fields=unknown, path=config_path))
    value = config.get("output_root")
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise CliError("INVALID_CONFIG", _t("error.output_root", path=config_path))
    if config.get("theme", "auto") not in THEMES:
        raise CliError("INVALID_CONFIG", _t("error.theme", themes=_t("list.separator").join(THEMES), path=config_path))
    locale = config.get("locale")
    if locale is not None and (not isinstance(locale, str) or not locale.strip()):
        raise CliError("INVALID_CONFIG", _t("error.locale", path=config_path))
    return config


def config_locale() -> str | None:
    """The config locale, if the config can be read; errors surface later in the command itself."""
    try:
        config_path, config_exists = config_location()
        config = read_json(config_path, _t("file.config")) if config_exists else None
    except CliError:
        return None
    value = config.get("locale") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value.strip() else None


def resolve_output_root(output_dir: str | None) -> dict[str, Any]:
    """Pick the report root: --output-dir, then config output_root, then the platform default."""
    config_path, config_exists = config_location()
    result = {"schema_version": SCHEMA_VERSION, "config_path": str(config_path), "config_exists": config_exists}
    if output_dir:
        root, source = Path(output_dir).expanduser(), "argument"
        root = root if root.is_absolute() else Path.cwd() / root
    else:
        value = load_config(config_path).get("output_root") if config_exists else None
        if value is None:
            root, source = default_data_root(), "default"
        else:
            root, source = Path(value).expanduser(), "config"
            root = root if root.is_absolute() else (config_path.parent / root).resolve()
    result.update(output_root=str(root), source=source)
    return result


def resolve_theme(theme: str | None) -> tuple[str, str]:
    """Pick the report's initial theme: --theme, then config theme, then auto (follow the system)."""
    if theme:
        return theme, "argument"
    config_path, config_exists = config_location()
    value = load_config(config_path).get("theme") if config_exists else None
    return (value, "config") if value else ("auto", "default")


def slugify(text: str) -> str:
    slug = re.sub(r"[\W_]+", "-", text.strip().lower()).strip("-")[:60].strip("-")
    if not slug:
        raise CliError("INVALID_SLUG", _t("error.slug_empty"))
    return slug


def cmd_path(args: argparse.Namespace) -> dict[str, Any]:
    return resolve_output_root(args.output_dir)


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    resolved = resolve_output_root(args.output_dir)
    try:
        date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    except ValueError:
        raise CliError("INVALID_DATE", _t("error.date", value=args.date)) from None
    folder = Path(resolved["output_root"]) / f"{date.isoformat()}-{slugify(args.slug)}"
    if folder.exists():
        raise CliError("FOLDER_EXISTS", _t("error.folder_exists", path=folder))
    folder.mkdir(parents=True)
    return {**resolved, "folder": str(folder)}


KINDS = {"open": "kind.open", "closed": "kind.closed", "platform": "kind.platform", "workaround": "kind.workaround"}
STATUSES = {"active": "status.active", "stale": "status.stale", "shut-down": "status.shut-down", "unknown": "status.unknown"}
CITATION = re.compile(r"\[(\d+)\]")
TOP_KEYS = {
    "schema_version", "idea", "date", "verdict", "verdict_reason", "scale_max", "axis_low_label",
    "axis_high_label", "dimensions", "context", "competitors", "demand", "trends", "ai_risk",
    "considerations", "experiment", "kill_criteria", "research_gaps", "sources",
}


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

    def text(self, value: Any, where: str, max_len: int = 1000) -> None:
        if not isinstance(value, str) or not value.strip():
            self.fail(where, _t("check.nonempty_string"))
        elif len(value) > max_len:
            self.fail(where, _t("check.too_long", maximum=max_len))
        else:
            self.texts.append((where, value))

    def array(self, value: Any, where: str, minimum: int = 1) -> list[Any]:
        if not isinstance(value, list) or len(value) < minimum:
            self.fail(where, _t("check.array", minimum=minimum))
            return []
        return value

    def texts_array(self, value: Any, where: str, minimum: int = 1) -> None:
        for index, item in enumerate(self.array(value, where, minimum)):
            self.text(item, f"{where}[{index}]")

    def url(self, value: Any, where: str) -> None:
        if not isinstance(value, str) or not re.match(r"^https?://[^\s\"'<>]+$", value):
            self.fail(where, _t("check.url"))

    def date(self, value: Any, where: str) -> None:
        try:
            dt.date.fromisoformat(value)
        except (TypeError, ValueError):
            self.fail(where, _t("check.date"))


def validate_assessment(data: Any) -> list[str]:
    c = Checker()
    optional = frozenset({"axis_low_label", "axis_high_label"})
    if not c.obj(data, "$", TOP_KEYS - optional, optional):
        return c.errors
    if data.get("schema_version") != SCHEMA_VERSION:
        c.fail("$.schema_version", _t("check.equals", value=SCHEMA_VERSION))
    c.text(data.get("idea"), "$.idea", 120)
    c.date(data.get("date"), "$.date")
    if data.get("verdict") not in VERDICTS:
        c.fail("$.verdict", _t("check.one_of", field="verdict", values=sorted(VERDICTS)))
    c.text(data.get("verdict_reason"), "$.verdict_reason", 300)
    if data.get("scale_max") != 5:
        c.fail("$.scale_max", _t("check.equals", value=5))
    for key in sorted(optional & set(data)):
        c.text(data[key], f"$.{key}", 20)
    seen: set[str] = set()
    for index, item in enumerate(c.array(data.get("dimensions"), "$.dimensions")):
        where = f"$.dimensions[{index}]"
        if not c.obj(item, where, {"key", "label", "score", "confidence", "summary"}):
            continue
        key = item.get("key")
        if not isinstance(key, str) or not KEY.match(key):
            c.fail(f"{where}.key", _t("check.kebab_case"))
        elif key in seen:
            c.fail(f"{where}.key", _t("check.duplicate_key", key=key))
        seen.add(key if isinstance(key, str) else "")
        c.text(item.get("label"), f"{where}.label", 40)
        c.text(item.get("summary"), f"{where}.summary", 200)
        score = item.get("score")
        if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 5:
            c.fail(f"{where}.score", _t("check.score"))
        if item.get("confidence") not in CONFIDENCE:
            c.fail(f"{where}.confidence", _t("check.one_of", field="confidence", values=sorted(CONFIDENCE)))
    for index, item in enumerate(c.array(data.get("context"), "$.context")):
        where = f"$.context[{index}]"
        if c.obj(item, where, {"label", "value", "assumed"}):
            c.text(item.get("label"), f"{where}.label", 40)
            c.text(item.get("value"), f"{where}.value", 500)
            if not isinstance(item.get("assumed"), bool):
                c.fail(f"{where}.assumed", _t("check.boolean"))
    for index, item in enumerate(c.array(data.get("competitors"), "$.competitors")):
        where = f"$.competitors[{index}]"
        if not c.obj(item, where, {"name", "kind", "status", "price", "difference", "complaints"}, frozenset({"url"})):
            continue
        c.text(item.get("name"), f"{where}.name", 120)
        if "url" in item:
            c.url(item["url"], f"{where}.url")
        if item.get("kind") not in KINDS:
            c.fail(f"{where}.kind", _t("check.one_of", field="kind", values=sorted(KINDS)))
        if item.get("status") not in STATUSES:
            c.fail(f"{where}.status", _t("check.one_of", field="status", values=sorted(STATUSES)))
        for key in ("price", "difference", "complaints"):
            c.text(item.get(key), f"{where}.{key}", 300)
    c.texts_array(data.get("demand"), "$.demand")
    c.texts_array(data.get("trends"), "$.trends")
    risk = data.get("ai_risk")
    if c.obj(risk, "$.ai_risk", {"general_agent", "platform", "value"}):
        for key in ("general_agent", "platform", "value"):
            if key in risk:
                c.text(risk[key], f"$.ai_risk.{key}", 600)
    for index, item in enumerate(c.array(data.get("considerations"), "$.considerations")):
        where = f"$.considerations[{index}]"
        if c.obj(item, where, {"topic", "note"}):
            c.text(item.get("topic"), f"{where}.topic", 40)
            c.text(item.get("note"), f"{where}.note", 500)
    experiment = data.get("experiment")
    if c.obj(experiment, "$.experiment", {"hypothesis", "method", "duration", "cost", "success", "failure"}):
        for key in ("hypothesis", "duration", "cost", "success", "failure"):
            if key in experiment:
                c.text(experiment[key], f"$.experiment.{key}", 400)
        c.texts_array(experiment.get("method"), "$.experiment.method")
    c.texts_array(data.get("kill_criteria"), "$.kill_criteria")
    for index, item in enumerate(c.array(data.get("research_gaps"), "$.research_gaps", 0)):
        where = f"$.research_gaps[{index}]"
        if c.obj(item, where, {"category", "reason"}):
            c.text(item.get("category"), f"{where}.category", 40)
            c.text(item.get("reason"), f"{where}.reason", 300)
    ids: set[int] = set()
    for index, item in enumerate(c.array(data.get("sources"), "$.sources")):
        where = f"$.sources[{index}]"
        if not c.obj(item, where, {"id", "title", "url", "accessed"}):
            continue
        source_id = item.get("id")
        if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id < 1:
            c.fail(f"{where}.id", _t("check.source_id"))
        elif source_id in ids:
            c.fail(f"{where}.id", _t("check.duplicate_id", id=source_id))
        else:
            ids.add(source_id)
        c.text(item.get("title"), f"{where}.title", 200)
        c.url(item.get("url"), f"{where}.url")
        c.date(item.get("accessed"), f"{where}.accessed")
    for where, value in c.texts:
        for ref in CITATION.findall(value):
            if int(ref) not in ids:
                c.fail(where, _t("check.citation", ref=ref))
    return c.errors


def render_svg(data: dict[str, Any], theme: str = "auto") -> str:
    label_w, track_w, row_h, top, pad = 210, 420, 40, 64, 16
    width = pad + label_w + track_w + 90 + pad
    rows = data["dimensions"]
    height = top + row_h * len(rows) + 44
    low = data.get("axis_low_label", _t("report.axis_low"))
    high = data.get("axis_high_label", _t("report.axis_high"))
    x0 = pad + label_w
    title = data["idea"] + _t("title.separator") + _t(VERDICTS[data["verdict"]])
    p = PALETTES["dark" if theme == "dark" else "light"]
    bg = p["bg"] if theme == "dark" else p["card"]
    dark = PALETTES["dark"]
    style = (f'<style>@media (prefers-color-scheme: dark){{.bg{{fill:{dark["bg"]}}}.label{{fill:{dark["fg"]}}}'
             f'.track{{fill:{dark["track"]}}}.meta{{fill:{dark["muted"]}}}}}</style>') if theme == "auto" else ""
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="system-ui, sans-serif" role="img">' + style,
        f"<title>{escape(title)}</title>",
        f'<rect class="bg" width="{width}" height="{height}" fill="{bg}"/>',
        f'<text class="label" x="{pad}" y="30" font-size="18" font-weight="600" fill="{p["fg"]}">{escape(title)}</text>',
    ]
    for index, item in enumerate(rows):
        y = top + index * row_h
        bar_w = track_w * item["score"] / data["scale_max"]
        parts += [
            f'<text class="label" x="{x0 - 12}" y="{y + 19}" font-size="14" text-anchor="end" fill="{p["fg"]}">{escape(item["label"])}</text>',
            f'<rect class="track" x="{x0}" y="{y + 4}" width="{track_w}" height="22" rx="4" fill="{p["track"]}"/>',
            f'<rect class="bar" x="{x0}" y="{y + 4}" width="{bar_w:.1f}" height="22" rx="4" fill="{COLORS[item["score"]]}"/>',
            f'<text class="meta" x="{x0 + track_w + 10}" y="{y + 20}" font-size="13" fill="{p["muted"]}">'
            f'{escape(score_meta(item, data))}</text>',
        ]
    axis_y = top + row_h * len(rows) + 18
    parts += [
        f'<text class="meta" x="{x0}" y="{axis_y}" font-size="12" fill="{p["muted"]}">← {escape(low)}</text>',
        f'<text class="meta" x="{x0 + track_w}" y="{axis_y}" font-size="12" text-anchor="end" fill="{p["muted"]}">{escape(high)} →</text>',
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


def score_meta(item: dict[str, Any], data: dict[str, Any]) -> str:
    return _t("report.score_meta", score=item["score"], maximum=data["scale_max"],
              confidence=_t(CONFIDENCE[item["confidence"]]))


def strongest_and_weakest(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    ordered = sorted(data["dimensions"], key=lambda item: item["score"])
    return [item["label"] for item in ordered[::-1][:2]], [item["label"] for item in ordered[:2]]


def html_text(value: str) -> str:
    return CITATION.sub(r'<a class="cite" href="#src-\1">[\1]</a>', escape(value))


def palette_css(name: str) -> str:
    return f"color-scheme:{name};" + ";".join(f"--{key}:{value}" for key, value in PALETTES[name].items())


# The theme switch is three radio buttons read by :has(), so the report stays script-free.
# Browsers without :has() ignore those rules and keep following the system setting.
THEME_STYLE = (
    f":root{{{palette_css('light')}}}\n"
    f"@media (prefers-color-scheme: dark){{:root{{{palette_css('dark')}}}}}\n"
    f":root:has(#theme-light:checked){{{palette_css('light')}}}\n"
    f":root:has(#theme-dark:checked){{{palette_css('dark')}}}\n"
)

HTML_STYLE = THEME_STYLE + """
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
.extremes{display:flex;flex-wrap:wrap;gap:8px 24px;margin-top:12px;color:var(--muted)}
.extremes b{color:var(--fg);font-weight:600}
.bars{display:grid;gap:10px}
.row{display:grid;grid-template-columns:minmax(6em,max-content) 1fr 7.5em;gap:12px;align-items:center}
.row .track{height:18px;border-radius:4px;background:var(--track);overflow:hidden}
.row .bar{display:block;height:100%;border-radius:4px}
.row .val{color:var(--muted);font-size:.9rem;white-space:nowrap}
.axis{display:flex;justify-content:space-between;color:var(--muted);font-size:.85rem;margin-top:4px}
@media (max-width:560px){.row{grid-template-columns:1fr auto;gap:4px 12px}.row .dim{grid-column:1/-1}.axis{margin-left:0}}
@media (min-width:561px){.axis{margin-left:calc(6em + 12px);margin-right:calc(7.5em + 12px)}}
h2{font-size:1.15rem;margin:0}
details>summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;align-items:center}
details>summary::-webkit-details-marker{display:none}
details>summary::after{content:"\\FF0B";color:var(--muted)}
details[open]>summary::after{content:"\\FF0D"}
details[open]>summary{margin-bottom:12px}
.table-wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.95rem}
th,td{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;white-space:nowrap}
a{color:var(--link)}
.cite{font-size:.8em;text-decoration:none}
.assumed{color:var(--muted);font-size:.85em}
ol,ul{margin:0;padding-left:1.4em}
dl{display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;margin:0}
dt{color:var(--muted)}dd{margin:0}
.muted{color:var(--muted)}
"""


def html_section(title: str, body: str, open_: bool) -> str:
    flag = " open" if open_ else ""
    return f'<details class="card"{flag}><summary><h2>{escape(title)}</h2></summary>{body}</details>'


def html_bars(data: dict[str, Any]) -> str:
    rows = "".join(
        f'<div class="row"><span class="dim">{escape(d["label"])}</span>'
        f'<span class="track"><span class="bar" style="width:{100 * d["score"] / data["scale_max"]:.0f}%;'
        f'background:{COLORS[d["score"]]}"></span></span>'
        f'<span class="val">{escape(score_meta(d, data))}</span></div>'
        for d in data["dimensions"]
    )
    low = escape(data.get("axis_low_label", _t("report.axis_low")))
    high = escape(data.get("axis_high_label", _t("report.axis_high")))
    return (f'<div class="bars" role="img" aria-label="{escape(_t("report.bars_label"))}">{rows}</div>'
            f'<div class="axis"><span>← {low}</span><span>{high} →</span></div>')


def html_theme_switch(theme: str) -> str:
    options = "".join(
        f'<label><input type="radio" name="theme" id="theme-{name}" value="{name}"'
        + (" checked" if name == theme else "") + f">{escape(_t(THEME_LABELS[name]))}</label>"
        for name in THEMES
    )
    return f'<fieldset class="theme" aria-label="{escape(_t("report.theme_label"))}">{options}</fieldset>'


def extreme(key: str, labels: list[str]) -> str:
    """The strongest/weakest line with the labels in bold; the template holds a {labels} placeholder."""
    before, _, after = _t(key, labels="\0").partition("\0")
    return f"{escape(before)}<b>{escape(_t('list.separator').join(labels))}</b>{escape(after)}"


def render_html(data: dict[str, Any], theme: str = "auto") -> str:
    verdict = data["verdict"]
    strong, weak = strongest_and_weakest(data)
    dims = "".join(
        f"<tr><td>{escape(d['label'])}</td><td>{d['score']}/{data['scale_max']}</td>"
        f"<td>{escape(_t(CONFIDENCE[d['confidence']]))}</td><td>{html_text(d['summary'])}</td></tr>"
        for d in data["dimensions"]
    )
    context = "".join(
        f"<dt>{escape(c['label'])}</dt><dd>{html_text(c['value'])}"
        + (f' <span class="assumed">{escape(_t("report.assumed"))}</span>' if c["assumed"] else "") + "</dd>"
        for c in data["context"]
    )
    competitors = "".join(
        "<tr><td>"
        + (f'<a href="{escape(c["url"], {chr(34): "&quot;"})}" rel="noreferrer">{escape(c["name"])}</a>' if "url" in c else escape(c["name"]))
        + f"</td><td>{escape(_t(KINDS[c['kind']]))}</td><td>{escape(_t(STATUSES[c['status']]))}</td><td>{html_text(c['price'])}</td>"
        f"<td>{html_text(c['difference'])}</td><td>{html_text(c['complaints'])}</td></tr>"
        for c in data["competitors"]
    )
    bullets = lambda items: "<ul>" + "".join(f"<li>{html_text(i)}</li>" for i in items) + "</ul>"
    risk = data["ai_risk"]
    exp = data["experiment"]
    gaps = data["research_gaps"]
    sources = "".join(
        f'<li id="src-{s["id"]}" value="{s["id"]}">{escape(s["title"])}{escape(_t("report.source_separator"))}'
        f'<a href="{escape(s["url"], {chr(34): "&quot;"})}" rel="noreferrer">{escape(s["url"])}</a>'
        f'<span class="muted">{escape(_t("report.accessed", date=s["accessed"]))}</span></li>'
        for s in sorted(data["sources"], key=lambda s: s["id"])
    )
    head = lambda *keys: "".join(f"<th>{escape(_t(key))}</th>" for key in keys)
    term = lambda key, value: f"<dt>{escape(_t(key))}</dt><dd>{value}</dd>"
    sections = [
        html_section(_t("section.scores"), f'<div class="table-wrap"><table><thead><tr>'
                     f'{head("col.dimension", "col.score", "col.confidence", "col.rationale")}'
                     f"</tr></thead><tbody>{dims}</tbody></table></div>", False),
        html_section(_t("section.context"), f"<dl>{context}</dl>", True),
        html_section(_t("section.competitors"), '<div class="table-wrap"><table><thead><tr>'
                     + head("col.name", "col.kind", "col.status", "col.price", "col.difference", "col.complaints")
                     + f"</tr></thead><tbody>{competitors}</tbody></table></div>", True),
        html_section(_t("section.ai_risk"), "<dl>" + term("risk.general_agent", html_text(risk["general_agent"]))
                     + term("risk.platform", html_text(risk["platform"]))
                     + term("risk.value", html_text(risk["value"])) + "</dl>", True),
        html_section(_t("section.experiment"), "<dl>" + term("exp.hypothesis", html_text(exp["hypothesis"]))
                     + term("exp.method", "<ol>" + "".join(f"<li>{html_text(m)}</li>" for m in exp["method"]) + "</ol>")
                     + term("exp.duration", html_text(exp["duration"])) + term("exp.cost", html_text(exp["cost"]))
                     + term("exp.success", html_text(exp["success"])) + term("exp.failure", html_text(exp["failure"]))
                     + "</dl>", True),
        html_section(_t("section.kill_criteria"), bullets(data["kill_criteria"]), True),
        html_section(_t("section.demand_trends"), f"<h3>{escape(_t('report.demand'))}</h3>{bullets(data['demand'])}"
                     f"<h3>{escape(_t('report.trends'))}</h3>{bullets(data['trends'])}", False),
        html_section(_t("section.considerations"), "<dl>" + "".join(
            f"<dt>{escape(i['topic'])}</dt><dd>{html_text(i['note'])}</dd>" for i in data["considerations"]) + "</dl>", False),
        html_section(_t("section.gaps"), "<dl>" + "".join(
            f"<dt>{escape(g['category'])}</dt><dd>{html_text(g['reason'])}</dd>" for g in gaps) + "</dl>"
            if gaps else f'<p class="muted">{escape(_t("report.no_gaps"))}</p>', False),
        html_section(_t("section.sources"), f"<ol>{sources}</ol>", False),
    ]
    title = escape(data["idea"])
    return (
        "<!doctype html>\n"
        f'<html lang="{_t("html.lang")}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{HTML_STYLE}</style></head><body><main>"
        f"<header><div><h1>{title}</h1><p>{escape(_t('report.subtitle', date=data['date']))}</p></div>"
        f"{html_theme_switch(theme)}</header>"
        f'<section class="card verdict" style="--v:var(--{verdict})"><div class="label">{escape(_t(VERDICTS[verdict]))}</div>'
        f"<p>{html_text(data['verdict_reason'])}</p>"
        f'<div class="extremes"><span>{extreme("report.strongest", strong)}</span>'
        f'<span>{extreme("report.weakest", weak)}</span></div></section>'
        f'<section class="card">{html_bars(data)}</section>'
        + "".join(sections)
        + "</main></body></html>\n"
    )


def md_cell(text: str) -> str:
    return re.sub(r"([\\`*_<>|!])", r"\\\1", " ".join(text.split()))


def render_markdown(data: dict[str, Any]) -> str:
    low = data.get("axis_low_label", _t("report.axis_low"))
    high = data.get("axis_high_label", _t("report.axis_high"))
    strong, weak = strongest_and_weakest(data)
    join = _t("list.separator").join
    item = lambda label, value: "- " + _t("md.item", label=label, value=value)
    row = lambda *keys: "| " + " | ".join(_t(key) for key in keys) + " |"
    out = [
        f"# {md_cell(data['idea'])}{_t('title.separator')}{_t(VERDICTS[data['verdict']])}", "",
        _t("md.date", date=data["date"]), "",
        md_cell(data["verdict_reason"]), "",
        _t("md.extremes", strong=md_cell(join(strong)), weak=md_cell(join(weak))), "",
        f"## {_t('section.chart')}", "", f"![{_t('report.bars_label')}](chart.svg)", "",
        _t("md.axis", low=md_cell(low), high=md_cell(high), maximum=data["scale_max"]), "",
        row("col.dimension", "col.bar", "col.score", "col.confidence", "col.rationale"), "| --- | --- | --- | --- | --- |",
    ]
    for d in data["dimensions"]:
        bar = "█" * (d["score"] * 2) + "░" * ((data["scale_max"] - d["score"]) * 2)
        out.append(f"| {md_cell(d['label'])} | `{bar}` | {d['score']}/{data['scale_max']} | "
                   f"{_t(CONFIDENCE[d['confidence']])} | {md_cell(d['summary'])} |")
    heading = lambda key: ["", f"## {_t(key)}", ""]
    out += heading("section.context")
    out += [item(md_cell(c["label"]), md_cell(c["value"])) + (_t("report.assumed") if c["assumed"] else "") for c in data["context"]]
    out += heading("section.competitors")
    out += [row("col.name", "col.kind", "col.status", "col.price", "col.difference", "col.complaints"), "| --- | --- | --- | --- | --- | --- |"]
    for c in data["competitors"]:
        name = md_cell(c["name"]) + (_t("md.url", url=c["url"]) if "url" in c else "")
        out.append(f"| {name} | {_t(KINDS[c['kind']])} | {_t(STATUSES[c['status']])} | {md_cell(c['price'])} | "
                   f"{md_cell(c['difference'])} | {md_cell(c['complaints'])} |")
    risk, exp = data["ai_risk"], data["experiment"]
    out += heading("section.ai_risk")
    out += [item(_t("risk.general_agent"), md_cell(risk["general_agent"])),
            item(_t("risk.platform"), md_cell(risk["platform"])), item(_t("risk.value"), md_cell(risk["value"]))]
    out += heading("section.experiment") + [item(_t("exp.hypothesis"), md_cell(exp["hypothesis"]))]
    out += [item(_t("exp.method_step", number=i), md_cell(m)) for i, m in enumerate(exp["method"], 1)]
    out += [item(_t("exp.duration"), md_cell(exp["duration"])), item(_t("exp.cost"), md_cell(exp["cost"])),
            item(_t("exp.success"), md_cell(exp["success"])), item(_t("exp.failure"), md_cell(exp["failure"]))]
    out += heading("section.kill_criteria") + [f"- {md_cell(k)}" for k in data["kill_criteria"]]
    out += (heading("section.demand_trends") + [item(_t("report.demand"), md_cell(t)) for t in data["demand"]]
            + [item(_t("report.trends"), md_cell(t)) for t in data["trends"]])
    out += heading("section.considerations") + [item(md_cell(i["topic"]), md_cell(i["note"])) for i in data["considerations"]]
    out += heading("section.gaps") + ([item(md_cell(g["category"]), md_cell(g["reason"])) for g in data["research_gaps"]]
                                      or ["- " + _t("report.no_gaps")])
    out += heading("section.sources") + [
        f"{s['id']}. {md_cell(s['title'])}{_t('report.source_separator')}{s['url']}{_t('report.accessed', date=s['accessed'])}"
        for s in sorted(data["sources"], key=lambda s: s["id"])]
    return "\n".join(out) + "\n"


def cmd_render(args: argparse.Namespace) -> dict[str, Any]:
    source = Path(args.assessment).expanduser().resolve()
    data = read_json(source, _t("file.assessment"))
    errors = validate_assessment(data)
    if errors:
        raise CliError("INVALID_ASSESSMENT", _t("error.invalid_assessment", errors=_t("list.problems").join(errors)))
    out = Path(args.output_dir).expanduser().resolve() if args.output_dir else source.parent
    theme, theme_source = resolve_theme(args.theme)
    out.mkdir(parents=True, exist_ok=True)
    svg_text = render_svg(data, theme)
    files = {"svg": out / "chart.svg", "html": out / "report.html", "markdown": out / "report.md"}
    files["svg"].write_text(svg_text, encoding="utf-8", newline="\n")
    files["html"].write_text(render_html(data, theme), encoding="utf-8", newline="\n")
    files["markdown"].write_text(render_markdown(data), encoding="utf-8", newline="\n")
    return {"schema_version": SCHEMA_VERSION, **{key: str(path) for key, path in files.items()},
            "theme": theme, "theme_source": theme_source}


def cmd_capabilities(args: argparse.Namespace) -> dict[str, Any]:
    """Stable, offline description of this CLI for Skills that depend on it."""
    return {
        "skill_name": "idea-assessment",
        "skill_version": SKILL_VERSION,
        "cli_contract_version": CLI_CONTRACT_VERSION,
        "assessment_schema_versions": [str(SCHEMA_VERSION)],
        "commands": ["capabilities", "path", "init", "render"],
        "locales": MESSAGES.available(),
        "default_locale": DEFAULT_LOCALE,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="idea_assessment.py", description=__doc__)
    # main() removes --locale before parsing; it is listed here only for --help.
    parser.add_argument("--locale", help=_t("help.locale"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("capabilities", help=_t("help.capabilities")).set_defaults(func=cmd_capabilities)
    path = sub.add_parser("path", help=_t("help.path"))
    path.add_argument("--output-dir", help=_t("help.output_root"))
    path.set_defaults(func=cmd_path)
    init = sub.add_parser("init", help=_t("help.init"))
    init.add_argument("--slug", required=True, help=_t("help.slug"))
    init.add_argument("--date", help=_t("help.date"))
    init.add_argument("--output-dir", help=_t("help.output_root"))
    init.set_defaults(func=cmd_init)
    render = sub.add_parser("render", help=_t("help.render"))
    render.add_argument("assessment", help=_t("help.assessment"))
    render.add_argument("--output-dir", help=_t("help.render_output"))
    render.add_argument("--theme", choices=THEMES, help=_t("help.theme"))
    render.set_defaults(func=cmd_render)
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
