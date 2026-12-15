# Home Assistant standards that apply (state: 15 December 2026)

Home Assistant changes monthly. Agents re-check the linked pages at the start of each phase
and update this file when something changed.

## Distribution: the Marketplace (since 2026.11)
- HACS is built into HA as **Settings → Marketplace** and reads the same catalog
  (`hacs/default`) and the same `hacs.json`.
  https://contributors.home-assistant.io/marketplace/
- HA Core no longer accepts new integrations; new integrations start in the Marketplace.
- Publishing a custom integration
  (https://contributors.home-assistant.io/marketplace/guides/integrations/):
  - one integration per repository, in `custom_components/<domain>/`
  - `manifest.json` needs `version` (must match the release tag) and `issue_tracker`;
    `categories` and `connectivity` are optional but validated
  - **do not use `strings.json`**; ship a finished `translations/en.json`
  - brand images in `custom_components/<domain>/brand/` (`icon.png`, `logo.png`, `dark_*`,
    `@2x`). Do not use HA-branded images
  - pick a domain no core integration uses (**`lupusec` is taken by core**)
  - CI: `home-assistant/actions/hassfest` and `hacs/action` with `category: "integration"`
- Getting into the catalog (https://contributors.home-assistant.io/marketplace/guides/catalog/):
  repository description, topics, issues enabled, README; both actions passing without
  `ignore`; a full GitHub release (a tag alone is not enough); PR to `hacs/default` from a
  personal account. Integrations that **"replace a core integration"** are refused. The page
  does not define this, so see decisions.md D-2.

## Testing
- `pytest-homeassistant-custom-component` is **retired** (last release pins 2026.10.4 and
  does not work with 2026.11).
- Use the official **`pytest-homeassistant`** (published from HA core, versioned like HA,
  Python ≥ 3.14.2): `uv pip install pytest-homeassistant==<HA version>`.
  - pyproject: `asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`,
    `addopts = "-p no:respx"`, `testpaths = ["tests"]`.
  - Imports come from `pytest_homeassistant.common` (`MockConfigEntry`,
    `load_json_object_fixture`), `pytest_homeassistant.components.diagnostics`, and
    `pytest_homeassistant.syrupy`.
  - The `hass` fixture enables custom integrations by default (no wrapper fixture).
  - Never install it together with the old package.
- HA core's agent guidance for tests (AGENTS.md, `ha-integration-knowledge`): typed test
  parameters, no branching in tests, parametrize instead of duplicating, syrupy snapshots
  instead of manual asserts, shared fixtures and `mock_config_entry` in `conftest.py`, JSON
  fixtures via `load_json_object_fixture`, patch where an object is used.

## Integration Quality Scale
Rules: https://contributors.home-assistant.io/core/quality-scale/rules/ (Bronze → Platinum).
The Marketplace does not grade custom integrations, but this project targets **Platinum**
and tracks every rule in `quality_scale.yaml` (template from core
`script/scaffold/templates/integration/integration/quality_scale.yaml`).
Rules that are hard here:
- `discovery` / `discovery-update-info`: press reports from December 2026 say Marketplace
  integrations do not get discovery suggestions yet, while custom-integration manifests
  still accept `dhcp` matchers. ⚠ VERIFY on a real install. Implement DHCP matching (and
  then also `discovery-update-info`) only if the panel's MAC prefix is known from Phase 0;
  otherwise mark both `exempt` with the reason.
- `async-dependency`, `inject-websession`: the protocol code lives in an async PyPI library
  (`aiolupusec`) that accepts an `aiohttp.ClientSession`. HA's own guideline: integrations
  are thin wrappers, and parsing belongs in the library.
- `strict-typing`: mypy strict in both packages; `py.typed` in the library.
- `brands`: local `brand/` folder.

## Rules from HA core's agent skills worth enforcing
(from `home-assistant/core` `.claude/skills/ha-integration-knowledge` and `AGENTS.md`)
- **Polling intervals are not user-configurable.** No scan-interval option.
- **No entry title field** in the config flow.
- Known config-flow failures map to standard errors without logging; unexpected ones are
  logged with `_LOGGER.exception` and mapped to `unknown`.
- Options flows read `self.config_entry` (do not assign it).
- Action names and fields are `StrEnum`s (`LupusService`, `LupusServiceArgument`).
  Security-relevant actions are registered with `async_register_admin_service`.
- Translated exceptions; never put `str(err)` into translation placeholders.
- `_attr_*` for static values; `available` overrides call `super().available`.
- Keep try blocks minimal; handle results in `else`.
- Comments explain *why*, never *what*; no divider comments.

## Recent API changes to respect
- **Entity naming (2026.11):** HA composes display names from area, device and entity. Name
  entities for what they are ("Power", "Battery"). The main entity of a device uses
  `name=None`. Do not prefix entity names with the device name.
- **Devices belong to a single config entry (2026.8);** `DeviceEntry.config_entries` is
  deprecated (enforced since 2026.9).
- **Probatio replaced voluptuous (2026.9).** `import voluptuous as vol` still works.
- **`UpdateFailed(retry_after=…)`** for backoff (2025.11).
- **Event entities:** standard `ButtonEventType` (`PRESS_END`, `LONG_PRESS_END`, …) and
  `DoorbellEventType.RING`.
- **Entity lifecycle (2026.10/11):** `async_prepare_to_add_to_hass`; entity-ID changes update
  in place (`async_entity_id_changed`).
- **Config-flow abort reasons** shared across integrations are translated centrally (2026.9).
  Check before adding your own text for `already_configured` and similar.
- **Minimum versions for this project:** HA 2026.11.0, Python 3.14.

## Claude Code conventions used here
- Subagents: `.claude/agents/*.md` with frontmatter `name`, `description`, `tools`, `model`
  (and optional `skills`, `isolation: worktree`, `effort`).
  https://code.claude.com/docs/en/sub-agents
- Skills: `.claude/skills/<name>/SKILL.md`, invoked as `/<name>`.
  https://code.claude.com/docs/en/skills
- HA core ships reusable skills: `ha-integration-knowledge`, `ha-quality-scale-verify`,
  `ha-review` (Apache-2.0). Phase 0 vendors them with attribution and adapts the paths
  (`homeassistant/components/<domain>` → `custom_components/<domain>`; core's `script.hassfest`
  → the hassfest GitHub action or its container).
