# Codex skill mechanics

Repository skills live under `.agents/skills/<name>/SKILL.md`. Use `name`
and `description` in the frontmatter. The description tells Codex when to
consider the skill. The body supplies the procedure and links to supporting
references for specific modes.

Users can invoke a skill with `$name` or pick it from `/skills`. To preserve
an explicit-only invocation policy, add `agents/openai.yaml` under the skill
with `policy.allow_implicit_invocation: false`. Use project or session config
for the main model and `.codex/agents/*.toml` for a custom review agent.

Keep shared policy in `AGENTS.md` or the area docs. A thin entry point can
link to the same procedure as another skill when only the model, scope or
handoff differs. Review guides and schemas belong in supporting references
that the skill reads only for the relevant mode.
