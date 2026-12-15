# ha-lupus: Lupus XT for Home Assistant

One repository with two packages:
- `custom_components/lupus/` (+ `tests/`): the Home Assistant integration for Lupus Electronics XT alarm panels.
- `lupus/`: the async Python library it uses (published on PyPI).

The functional model is the ioBroker.lupusec adapter. The project is built by a Claude Code
orchestrator following `PLAN.md`.

## What's inside
| Path | Purpose |
|---|---|
| `CLAUDE.md` | Project brief loaded in every session: goals, hard rules, commands, agents |
| `PLAN.md` | Phases 0-6 with tasks, the slice loop, the gate and owner checkpoints |
| `docs/` | API reference, device mapping, testing strategy, HA standards, decisions |
| `.claude/agents/` | `orchestrator` plus `api-archaeologist`, `test-designer`, `reviewer` |
| `.claude/settings.json` | Permissions: denies `.env` reads, force-push, tags, publishing, PR and release creation |
| `scripts/` | `check-all.sh` (all local checks), `check_coverage.py` (HA per-module coverage rule) |
| `work/STATUS.md` | Progress memory between sessions |

## How to start
1. Install `uv`, Python 3.14, Docker (optional, local hassfest) and `gh` (optional).
2. Answer the questions at the end of `docs/decisions.md`; create the GitHub repo.
3. Run `claude --agent orchestrator "Do Phase 0"`. Later: "Do Phase N".
4. When it asks, create `.env` with the panel's host, user and password and run the capture
   command it prints **in your own terminal**. Claude never reads that file.
5. Claude pushes `main`. Tags, releases, PyPI publishing and PRs are yours.

Use a dedicated panel user for Home Assistant if your panel supports more than one, so you
can revoke it separately.
