<!--
Vendored from home-assistant/core (Apache-2.0), .claude/skills/ha-review.
Adapted for this repository (see NOTICE in this folder). Copyright Home Assistant Authors.
-->


# Review Code Changes

## Scope:
- Unless instructed otherwise, review the full changes (the ones from the branch plus uncommitted ones) against the target branch. Resolve the base to an available ref (prefer `origin/<base>`, then local `<base>`) and review `git diff "$(git merge-base "$BASE_REF" HEAD)"`; use `main` as the default base.

## Analyze the code changes for:
- Code quality and style consistency
- Potential bugs or issues
- Performance implications
- Security concerns
- Test coverage
- Documentation updates if needed
- Values that reach new code from existing code. Read the producing side, including its fallbacks and defaults, not only the diff.
- State added to an entity or coordinator. Check where it is reset, for example on reconnect or reload.

## Quality scale:
- If the changes include a `quality_scale.yaml` file, verify all the added or modified rules, following `quality-scale-verify.md`.
- Include the verification results in the final review comments.

## Verification:
- Double-check each finding before reporting it. When a finding suggests a change, also check that the suggested change is valid, for example that it does not violate one of the Home Assistant pylint plugin rules.

## IMPORTANT:
- Just review. DO NOT make any changes.
- Be constructive and specific in your comments.
- Suggest improvements where appropriate.
- No need to run tests or linters, just review the code changes.
- No need to highlight things that are already good.

## Output format:
- List specific comments for each file/line that needs attention.
- In the end, summarize with an overall assessment (approve, request changes, or comment) and bullet point list of changes suggested, if any.
  - Example output:
    ```
    Overall assessment: request changes.
    1. [CRITICAL] sensor.py:143 - Memory leak
    2. [PROBLEM] data_processing.py:87 - Inefficient algorithm
    3. [SUGGESTION] test_init.py:45 - Improve x variable name
    4. [NIT][PRE-EXISTING] const.py:12 - Unused constant
    ```
  - Make sure to include the file and line number when possible in the bullet points.
  - Flag findings with `[PRE-EXISTING]` after the category when the issue already exists on the base branch and the change only touches, moves or sits next to that code. Confirm against the base branch before flagging. Pre-existing findings should not on their own make the overall assessment "request changes".
