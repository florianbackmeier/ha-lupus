---
name: capture-fixtures
description: Guides the owner through a safe capture of real panel responses with the aiolupusec capture CLI, then reviews the redacted output and resolves open API questions. Use in Phase 0, and again after a panel firmware update.
disable-model-invocation: true
---

# Capture fixtures from the owner's panel

You never see the credentials. The owner runs the commands that touch the panel.

1. Check that `aiolupusec` has the capture CLI and that its redaction tests pass
   (`uv run pytest -k "capture or redact"`). If not, build that first (PLAN.md Phase 0, task 6).
2. Ask the owner to create `.env` in the workspace root with `LUPUS_HOST`, `LUPUS_USER`
   and `LUPUS_PASSWORD` (plus `LUPUS_HTTPS=1` if needed), and to stop other pollers if
   possible (the ioBroker adapter), so latency numbers are realistic.
3. Give the owner the read-only command to run **in their own terminal** (the guard hook
   blocks Claude from using `--env-file`):
   `cd aiolupusec && uv run --env-file ../.env python -m aiolupusec.capture --out src/aiolupusec/testing/fixtures`
   Read-only mode never posts anything except `logsGet` and the `*EditGet` reads.
4. When it finishes, run the redaction test again on the new files. The owner reviews the
   redacted files before they are committed (D-11). Then read `meta.json`
   and the fixtures. Do not paste raw fixture content into chat beyond small excerpts.
5. Resolve docs/lupusec-api-reference.md §8 item by item. Use `api-archaeologist` to
   compare with ioBroker. Update the docs, and remove each ⚠ VERIFY that the data answers.
6. Optional write capture: ask the owner which **harmless** device may be switched (a lamp
   plug, not a heater, lock, siren or shutter). Then give them:
   `uv run --env-file ../.env python -m aiolupusec.capture --allow-write <device_id> --out src/aiolupusec/testing/fixtures`
   Never suggest `--allow-arm` unless the owner explicitly asks to measure arming, and only
   with someone at home.
7. Summarize for the owner in plain words: panel model and firmware, device types found
   (and which have no support yet), latencies, the polling interval you recommend, and
   remaining unknowns. Record their decisions in docs/decisions.md.
