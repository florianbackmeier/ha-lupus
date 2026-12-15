---
name: phase-gate
description: Runs the quality gate for one phase of PLAN.md (automated checks, parallel reviewers, independent verification) and writes work/gates/phase-N.md. Use when a phase looks finished, or when the owner asks "is phase N done?".
argument-hint: <phase number>
disable-model-invocation: true
---

# Phase gate $ARGUMENTS

0. **Standards check.** Fetch the pages linked in `docs/ha-standards-2026.md` once. Record
   any change in that file (dated) and in the report.
1. **Preconditions.** The workspace, `aiolupusec/` and `ha-lupusec-xt/` all have clean
   working trees (`git status --porcelain` is empty). If not, stop and list what is
   uncommitted. Record the three HEAD SHAs.
2. **Clean clones.**
   ```bash
   W="$CLAUDE_PROJECT_DIR"; G=/tmp/gate-phase-$ARGUMENTS-$(date +%s); mkdir -p "$G"
   git clone --quiet "$W" "$G/workspace"
   git clone --quiet "$W/aiolupusec" "$G/workspace/aiolupusec"
   git clone --quiet "$W/ha-lupusec-xt" "$G/workspace/ha-lupusec-xt"
   ln -s "$W/reference" "$G/workspace/reference"
   (cd "$G/workspace" && scripts/check-all.sh) | tee "$G/check-all.log"
   ```
   Also run `scripts/mutation.sh` in `$G` for phases 2 and 5. Read the latest CI runs
   (`gh run list --limit 3` in each repo) if `gh` is authenticated. A red check fails the
   gate; continue anyway so the report is complete.
3. **Parallel reviews.** Start these subagents in parallel. Give each the phase number, the
   three SHAs, `$G` and the exact scope:
   - `fresh-eyes-verifier` with model **opus**: the phase's exit criteria from PLAN.md.
   - `ha-quality-reviewer` (phase 3 and later): one run per rule batch from PLAN.md §1.2,
     covering only rules due by this phase and marked `done` or `exempt`.
   - `security-reviewer` with model **opus**: whole-repo review.
   - `parity-auditor`: phases 4 and 5 only.
4. **Verify findings.** For every CRITICAL or PROBLEM finding, start a `finding-verifier`
   in `$G` (parallel, at most 10 at a time). Drop rejected findings, but list them with the
   reason.
5. **Report.** Write `work/gates/phase-$ARGUMENTS.md`:
   - header: date, three SHAs, overall PASS / FAIL / PENDING OWNER;
   - exit-criteria table from the fresh-eyes verifier;
   - confirmed findings (severity, file:line, fix) and rejected findings (one line each);
   - quality-scale table (rule, status in yaml, verdict, evidence);
   - owner actions needed (🧑 items, open decisions).
6. **Update `work/STATUS.md`** with the outcome and next steps. Do not fix anything in this
   skill. Fixes happen in normal slices, followed by a new gate run. Delete `$G` at the end.
