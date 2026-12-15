# Lupus XT for Home Assistant — Claude Code starter package

This folder is the starting point for building a new, standalone Home Assistant
integration for Lupus Electronics XT alarm panels with Claude Code. The functional model is
the ioBroker.lupusec adapter.

## What's inside
| File | Purpose |
|---|---|
| `CLAUDE.md` | Project brief Claude Code loads in every session: goals, hard rules, commands, agents |
| `PLAN.md` | Phases 0–6 with tasks, the slice loop, quality gates and owner checkpoints |
| `docs/lupusec-api-reference.md` | Panel API reverse-engineered from ioBroker (with line numbers), plus open questions |
| `docs/device-mapping.md` | Every Lupus device type and data point → HA entity design |
| `docs/testing-strategy.md` | Test layers, FakePanel simulator, fixture capture, coverage gates, polling budget |
| `docs/ha-standards-2026.md` | Current HA rules: Marketplace, `pytest-homeassistant`, naming, quality scale |
| `docs/decisions.md` | Architecture decisions and the questions you need to answer |
| `.claude/agents/` | 8 subagents: API expert, test designer, 4 reviewers, finding verifier, docs writer |
| `.claude/skills/` | `/phase-gate`, `/add-device-type`, `/capture-fixtures` |
| `.claude/settings.json` + `.claude/hooks/` | Guard hook blocks `.env` access, pushing, publishing and opening PRs; Python is auto-formatted after edits |
| `scripts/check-all.sh`, `scripts/check_coverage.py` | All local checks for both repos; HA's per-module coverage rule |
| `work/STATUS.md` | Progress memory between sessions |

## How to start
1. Create an empty folder, copy this package into it, and run `git init`. Make the hook and
   script executable: `chmod +x .claude/hooks/*.sh scripts/*.sh`.
2. Install `uv`, Python 3.14, Docker (optional, for local hassfest) and `gh` (optional).
3. Answer the questions at the end of `docs/decisions.md` (you can also do this in the first session).
4. Start Claude Code in the folder and say:
   > Read CLAUDE.md and PLAN.md, then do Phase 0.
5. When Claude asks, create `.env` with your panel's host, user and password, and run the
   capture command it gives you **in your own terminal**. Claude never reads that file.
6. Push the two repos whenever Claude says commits are ready. Claude cannot push.
7. At the end of each phase, run `/phase-gate <n>`, read `work/gates/phase-<n>.md`, and
   start a new session for the next phase.

Use a dedicated panel user for Home Assistant if your panel supports more than one, so you
can revoke it separately.
