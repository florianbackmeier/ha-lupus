# Lupus XT for Home Assistant — project brief

You build two things in this one repository:
- **`lupus/`**: an async, fully typed Python library for the Lupus Electronics XT
  panel web API (XT1 Plus, XT2, XT2 Plus, XT3; XT4 best-effort).
- **`custom_components/lupus/`** (with `tests/` at the root): a Home Assistant custom
  integration (domain `lupus`) published through the HA Marketplace. It is a thin wrapper around the library.

The functional reference is the ioBroker adapter in `reference/ioBroker.lupusec` (MIT).
The goal is feature parity with it plus current HA practice: Platinum quality-scale rules,
everything tested.

## Read before working
- `PLAN.md`: phases, slice loop, gates. Do only the phase you were asked to do.
- `work/STATUS.md`: where the last session stopped. Update it before you end a session.
- `docs/lupusec-api-reference.md`: endpoints, auth, parsing, commands.
- `docs/device-mapping.md`: which entity each data point becomes.
- `docs/testing-strategy.md`: test layers, FakePanel, fixtures, gates.
- `docs/ha-standards-2026.md`: Marketplace, `pytest-homeassistant`, naming, IQS rules.
- `docs/decisions.md`: accepted decisions; add new ones, never rewrite accepted ones.

## Hard rules
1. **Safety:** this is an alarm system. Never arm, disarm, switch, open a lock or send an
   SMS on real hardware. The only exception is the capture CLI's explicit write flags while
   the owner is present. Tests use FakePanel.
2. **Secrets:** never read `.env`, never print credentials, tokens, phone numbers or camera
   URLs. Diagnostics and fixtures are redacted, and tests enforce it.
3. **Truth order:** captured fixtures > API reference > ioBroker code > assumptions. Mark
   anything unconfirmed with ⚠ VERIFY and list it in `STATUS.md`.
4. **Tests first:** behaviour starts as a failing test written from the docs
   (`test-designer`). Never weaken or delete a test to make code pass. If a test is wrong,
   say why in the commit message.
5. **Library vs integration:** protocol, parsing, command building, debounce and the
   pending-state/hold window live in `lupus`. The integration maps models to entities
   and handles HA concerns only. Never work around a library limitation in the
   integration; fix the library.
6. **HA conventions** (details in the vendored `docs/ha-core/`):
   `runtime_data`; `has_entity_name` with `translation_key`; main entity `name=None`; no
   user-configurable polling; no title field in the config flow; translated exceptions;
   `PARALLEL_UPDATES` set per platform; action enums in `services.py`; admin-only for
   security-relevant actions; translations shipped as `translations/*.json` (no
   `strings.json`); minimum HA 2026.11, Python 3.14.
7. **One request in flight** to the panel at any time.
8. **Git:** small Conventional Commits per slice. Claude may `git push` (including `main`),
   but never force-pushes, tags, releases, publishes or opens a PR. The owner does those, and
   the deny list in `.claude/settings.json` enforces it. Never open issues or PRs on other people's repositories.

9. **Library pin:** `custom_components/lupus/manifest.json` pins `lupus` to a commit sha
   (`requirements`). Whenever a commit changes anything under `lupus/`, make a follow-up
   commit that updates that sha to the library commit (the latest one touching `lupus/`,
   not the follow-up itself) and touches nothing else. Push the library commit first so
   the sha resolves. Use `git log -1 --format=%H -- lupus/` to get it.

## Commands
```bash
scripts/check-all.sh            # both packages: ruff, mypy strict, tests, coverage gates, hassfest (Docker)
scripts/check-all.sh --lib      # library only
scripts/check-all.sh --int      # integration only
scripts/mutation.sh             # mutation testing on parsers and commands (created in Phase 0)
scripts/run-ha.sh               # real HA + FakePanel, dumps states to work/gates/ (created in Phase 0)
```
The HACS action needs the GitHub repo and a token, so it runs in CI only. Thresholds live in
pyproject (`fail_under`) and `scripts/check_coverage.py`, nowhere else.

## Agents
Run the project with `claude --agent orchestrator "Do Phase N"`. The orchestrator is the main
session and does all orchestration, because subagents cannot spawn subagents. It follows
PLAN.md and uses these subagents:

| Name | Use it for |
|---|---|
| `api-archaeologist` | "How does ioBroker/the panel do X?" Returns facts with file:line and fixture references |
| `test-designer` | Writing failing tests from the docs before implementation |
| `reviewer` | Read-only review; scope in the prompt: `ha`, `security` or `parity` |

Run independent reviewers **in parallel**. Give every subagent the exact files and question
it needs; subagents do not see this conversation. Subagents default to Sonnet. At phase
gates, and for security reviews of auth or command code, spawn them with the Opus model.
Reviewers never modify files.

## Style
Python 3.14 syntax (PEP 649 annotations, `except A, B:` allowed). ruff defaults plus HA's
rule set. Comments explain why, never what; no divider comments. Minimal try blocks.
`_attr_*` for static values. Typed test parameters, parametrize instead of branching, syrupy
snapshots instead of manual asserts.
