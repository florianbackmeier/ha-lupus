<!--
Vendored from home-assistant/core (Apache-2.0), .claude/skills/ha-quality-scale-verify.
Adapted for this repository (see NOTICE in this folder). Copyright Home Assistant Authors.
-->


# Verify Quality Scale Rule

You are verifying whether a Home Assistant integration follows a quality scale rule. Verify one rule at a time; to check a full tier, verify each of that tier's rules (in parallel when possible; the caller starts the parallel runs).

Reading the code is not enough. Many rules have an objective threshold or a validator that CI enforces — run the tool and read its result instead of inferring from the source. Report the measured number or the tool's verdict; when a rule is a judgment from reading code, say so; when you could not check it, mark it **unverified** rather than implying a pass.

## 1. Understand the rule
Fetch the rule doc from `https://raw.githubusercontent.com/home-assistant/developers.home-assistant/refs/heads/master/docs/core/integration-quality-scale/rules/{rule_name}.md` and read the exact requirement — the wording matters (e.g. test-coverage is "Above 95% test coverage for all integration modules": per module, strictly above 95%). Note the tier the rule belongs to, its required patterns, and its exemption criteria.

## 2. Inspect the integration
Verify the code as it currently is (local working tree, or a checked-out PR head), not the base branch. In `custom_components/lupus`, read `manifest.json` (declared `quality_scale` tier), `quality_scale.yaml` (each rule's `done`/`todo`/`exempt`), and the modules and `tests` relevant to the rule.

Other sources: the library on PyPI (`https://pypi.org/pypi/lupus/json`) and the integration docs, which are this repository's `README.md`.

## 3. Which rules to verify
- **Tier bump** (the `quality_scale` value in `manifest.json` changes): verify every rule from Bronze up to the target tier, from scratch — do not trust the existing `done`/`exempt` marks.
- **Rule status changes, same tier** (flips in `quality_scale.yaml`, or a new scorecard): verify every rule whose status the diff changes, in any direction. A revert to `todo` at or below the declared tier breaks the tier claim.
- **Code change only** (no `quality_scale.yaml` or tier change): verify the changed code still satisfies the rules in force at the integration's current tier. Map the diff to the rules it implicates and check those — the bar is no regression.
- **A single requested rule**: verify just that rule.

## 4. How to prove each rule
Run checks in the project's environment (`uv sync --all-packages`). Match the versions the change pins (`ruff`, `syrupy` and `pytest-homeassistant` from `pyproject.toml` / `uv.lock`, the library from `manifest.json`) — version drift gives false passes and false failures. A missing or stale dependency (ModuleNotFoundError, mypy flagging library symbols) is a build-environment gap to fix, not a rule violation; don't assume an unfamiliar imported package is a mistake without confirming it is absent from the project's requirements.

- **hassfest** (`docker run --rm -v "$PWD:/github/workspace" ghcr.io/home-assistant/hassfest`, also run by `scripts/check-all.sh` and CI) — validates `manifest.json`, `quality_scale.yaml` and the validator-backed rules: `config-flow`, `runtime-data`, `test-before-setup`, `unique-config-entry`, `discovery`, `reconfiguration-flow`. A rule's validator runs only when that rule is `done`, so a clean run does not prove a `todo`/`exempt` rule — check those directly.
- **strict-typing** (platinum) — `[tool.mypy] strict = true` in the root `pyproject.toml`; run `uv run mypy custom_components tests`. The library carries `py.typed` and is checked by its own mypy strict run.
- **test-coverage** (silver+) — run `scripts/check-all.sh --int`, which writes `coverage.json` and runs `scripts/check_coverage.py`. The rule is strictly above 95% **per module**; report every module not above 95% by exact covered/total (a rounded "95%" can be 94.7%), with missing lines. Translations ship as `translations/*.json` (no `strings.json`, nothing to regenerate).
- **config-flow-test-coverage** (bronze) — `config_flow.py` fully covered, and every supported flow tested through error recovery to its correct terminal result: `CREATE_ENTRY` for user/discovery/import setup, `ABORT` + `reauth_successful`/`reconfigure_successful` for reauth/reconfigure, plus proof that a duplicate or otherwise-disallowed second entry is rejected — require the test to assert that the flow aborts, but accept the integration's reason (e.g. `already_configured`, `single_instance_allowed`, `already_configured_as_subentry`). Options flows count and live in `config_flow.py`, so they are already in scope. 100% line coverage without these scenarios still fails.
- **docs-*** — confirm the required sections exist in the docs (resolved as in §2). A section absent from readable sources is a finding; mark unverified only when the docs could not be reached.
- **brands** (bronze) — hassfest does not check the image assets. Verify that `custom_components/lupus/brand/` holds `icon.png` and `logo.png` (plus `dark_*` and `@2x` variants where used), and that no Home Assistant branded image is used.
- **Everything else** — verify by reading the code against the rule doc.

Rules are cumulative and enforced at or above their own tier (e.g. `test-coverage` is Silver — it does not fail a Bronze claim). A `done` rule whose check fails is a finding; so is an `exempt` reason that masks an implementation gap rather than genuine non-applicability.

## 5. Report findings
Report the rules with issues and the rules you could not check. For each issue: the rule and the problem (non-compliance, over-claimed `done`, or invalid `exempt`), the evidence (measured result / tool output / file location), and the fix. For each unchecked rule: mark it unverified and say what is needed. State which checks you ran. If every rule you could check passes and nothing is left unverified, say so in one line.
