# Gemini Instructions

Read `AGENTS.md` first. It is the canonical Supervaizer agent guide: working rules, Studio compatibility contract, learned repo facts, security rules, and GitNexus workflow.

Quick facts:

- Python 3.12+, FastAPI, Pydantic v2, Typer. Package lives in `src/supervaizer/`.
- Supervaizer is public and packaged on PyPI. Preserve API compatibility unless the task explicitly requires a breaking change.
- Use `just` recipes (`just test`, `just precommit`, `just mypy`) and `uv` for local development.
- Use GitButler (`but`) for branch, commit, and push operations when available.
- **Exception: agent clones.** In a checkout whose main repository is under `RUNWAIZE-agents/` (for example `supervaizer-agents`), and in every Orca workspace made from it, use plain git, not `but`: one named branch for each task, fast-forward pushes only, no force-push, no rebase of a pushed branch (bring the base in with a merge commit), and `gh` for the pull request. Never run a `but` command there and never add the clone to GitButler: one `but` command can make it a GitButler project. To see which case applies, run `git rev-parse --git-common-dir`: it prints the path of the main repository.
- User-facing docs start at `README.md`; the v2 contract is in `docs/2026_05_SUPERVAIZER_v2.md`.
