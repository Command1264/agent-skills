from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path

from scripts.validate_repository import parse_frontmatter

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"

# 橋接 Skill → pstack 根目錄下的原檔相對路徑。
PSTACK_BRIDGES = {
    "pstack-interrogate": "skills/interrogate/SKILL.md",
    "pstack-show-me-your-work": "skills/show-me-your-work/SKILL.md",
    "pstack-correct": "skills/correct/SKILL.md",
    "pstack-reflect": "skills/reflect/SKILL.md",
    "pstack-pause-safely": "skills/poteto-mode/playbooks/pause-safely.md",
    "pstack-session-pickup": "skills/poteto-mode/playbooks/session-pickup.md",
    "pstack-why": "skills/why/SKILL.md",
    "pstack-ketchup": "skills/ketchup/SKILL.md",
    "pstack-blast-radius": "skills/blast-radius/SKILL.md",
}
SEPIA_BRIDGE = "outbound-prose"
# 成本高、與本機 Skill 衝突或會改寫全域設定，刻意不橋接。
EXCLUDED_PSTACK_SKILLS = ("arena", "swarm", "poteto-mode", "make-bot-ui", "setup-pstack")
# 描述每個對話都會載入，保持精簡。
MAX_DESCRIPTION_CHARS = 160


def _skill_text(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def _version_key(path: Path) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", path.name))


def _installed_pstack_root() -> Path | None:
    """依橋接 Skill 寫的順序找本機 pstack；CI 沒有安裝時回傳 None。"""
    plugins = Path(os.path.expanduser("~/.claude/plugins"))
    registry = plugins / "installed_plugins.json"
    if registry.is_file():
        data = json.loads(registry.read_text(encoding="utf-8"))
        for key, entries in data.get("plugins", {}).items():
            if key.startswith("pstack@") and entries:
                return Path(entries[0]["installPath"])
    candidates = [p for p in plugins.glob("cache/*/pstack/*") if p.is_dir()]
    return max(candidates, key=_version_key) if candidates else None


class BridgeSkillContractTests(unittest.TestCase):
    def test_bridges_are_model_invocable_with_short_descriptions(self) -> None:
        for name in (*PSTACK_BRIDGES, SEPIA_BRIDGE):
            with self.subTest(skill=name):
                text = _skill_text(name)
                fields = parse_frontmatter(text)
                self.assertIsNotNone(fields)
                self.assertEqual(fields["name"], name)
                self.assertNotIn("disable-model-invocation", text)
                self.assertLessEqual(len(fields["description"]), MAX_DESCRIPTION_CHARS)

    def test_pstack_bridges_resolve_the_installed_version_and_fail_closed(self) -> None:
        for name, target in PSTACK_BRIDGES.items():
            with self.subTest(skill=name):
                text = _skill_text(name)
                self.assertIn("installed_plugins.json", text)
                self.assertIn("~/.claude/plugins/cache/*/pstack/*/", text)
                self.assertIn("數值比較取最新", text)
                self.assertIn(f"`<pstack>/{target}`", text)
                self.assertIn("回報缺少", text)
                self.assertIn("不憑記憶重建原檔內容", text)
                self.assertIn("本橋接不新增授權", text)

    def test_sepia_bridge_reads_local_sepia_and_fails_closed(self) -> None:
        text = _skill_text(SEPIA_BRIDGE)
        self.assertIn("~/.claude/skills/sepia/SKILL.md", text)
        self.assertIn("~/.agents/skills/sepia/SKILL.md", text)
        self.assertIn("回報缺少", text)
        self.assertIn("不憑記憶重建原檔內容", text)

    def test_excluded_pstack_skills_have_no_bridge(self) -> None:
        targets = " ".join(PSTACK_BRIDGES.values())
        for excluded in EXCLUDED_PSTACK_SKILLS:
            with self.subTest(skill=excluded):
                self.assertFalse((SKILLS / f"pstack-{excluded}").exists())
                self.assertNotIn(f"skills/{excluded}/SKILL.md", targets)

    def test_bridge_targets_exist_in_installed_pstack(self) -> None:
        root = _installed_pstack_root()
        if root is None or not root.is_dir():
            self.skipTest("本機未安裝 pstack")
        for name, target in PSTACK_BRIDGES.items():
            with self.subTest(skill=name):
                self.assertTrue((root / target).is_file(), f"{root / target} 不存在")
        self.assertTrue((root / "docs/harness/claude-code.md").is_file())

