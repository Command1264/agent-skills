# Skills

每個可獨立安裝的 Skill 使用 `skills/<skill-name>/SKILL.md` 作為入口。正式 Skill
必須完成對應 GitHub Issue 的驗收後才可從 `main` 發布。`develop` 與 task branch
可以包含尚待驗收的 Skill。目前 `google-routes` 穩定版為 v2.1.0，
`commute-analyzer` 為 v2.0.0，[`new-project-worktree`](new-project-worktree/SKILL.md) 為 v1.1.0，
[`next-step`](next-step/SKILL.md) 為 v1.0.0。[`idea-assessment`](idea-assessment/SKILL.md) 為 v1.1.0，
[`idea-refinement`](idea-refinement/SKILL.md) 為 v1.0.1，[`skill-scan`](skill-scan/SKILL.md) 為 v1.0.0。
`pstack-*` 與 `outbound-prose` 是橋接 Skill，版本見各自的 `CHANGELOG.md`，需要另外安裝 pstack 或 sepia。

撰寫規則請見 [`docs/agents/skill-authoring.md`](../docs/agents/skill-authoring.md)。
