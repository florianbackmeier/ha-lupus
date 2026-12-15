---
name: add-device-type
description: Vertical slice that adds or completes support for one Lupus device type, from API facts to library parser and commands, HA entities, tests and docs. Use in Phase 4, or when a user reports an unsupported type.
argument-hint: <lupus type number, e.g. 48>
disable-model-invocation: true
---

# Add Lupus device type $ARGUMENTS

Follow PLAN.md §1.1 (slice loop). The concrete steps for a device type:

1. **Facts.** Ask `api-archaeologist`: "For type $ARGUMENTS: which list rows, fields,
   `{WEB_MSG_*}` tokens, edit forms and write commands are involved? Show fixtures if any."
   Fix docs/lupusec-api-reference.md and docs/device-mapping.md first if the answer differs.
2. **Fixtures.** Make sure a recorded fixture contains this type. If none exists, create a
   synthetic one from the facts, marked `synthetic: true`, and note "untested on hardware"
   in STATUS.md.
3. **Library tests first** (`test-designer`): parser cases for every field; command builder
   tests asserting the exact request; FakePanel round trip (write → read reflects it, with
   `apply_delay`); pending-state behaviour.
4. **Library implementation** until green. Run `scripts/check-all.sh`.
5. **Integration tests first** (`test-designer`): platform snapshot including this type;
   service calls for each command with the exact FakePanel request; availability;
   enabled-by-default and entity category as in the device mapping.
6. **Integration implementation:** entity descriptions (translation keys, device class,
   units, state class, category, `entity_registry_enabled_default`) and platform code;
   `translations/en.json` + `de.json`; `icons.json`.
7. **Reviews in parallel:** `ha-quality-reviewer` (diff), `security-reviewer` (if it has
   commands), `parity-auditor` (this type only). Then `finding-verifier` per finding. Fix
   only confirmed findings.
8. **Docs:** supported-devices table in the integration README (tested vs. untested).
9. **Commit** both repos: `feat(<repo>): support type $ARGUMENTS <device name>`. Update
   STATUS.md.
