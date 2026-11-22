# Ryuu provider availability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a free-provider miss in Simple UI, check Ryuu once and show its availability and freshness on the provider-choice screen.

**Architecture:** A Python bridge slot fetches Ryuu's public manifestinfo endpoint off the UI thread, a pure helper classifies the response, and a Qt signal carries the result to `simple.js`, which re-renders the choice screen with Ryuu first and a status badge.

**Tech Stack:** Python 3 / PyQt6 QWebChannel bridge / httpx; vanilla JS and CSS in `sff/webui/`.

**Spec:** `docs/superpowers/specs/2026-11-22-ryuu-provider-availability-design.md`

## Global Constraints

- Use the project venv (`uv run python`); no system Python.
- Every new source file starts with the GPL header block.
- Silent decisions and swallowed exceptions leave `logger.debug` breadcrumbs.
- Simple UI uses its own fixed palette; no theme-dependent colours.
- Changelog entry is mandatory for this user-visible change.

## Review Focus

- `5359980` (no branches) — Ryuu row red and disabled; with Hubcap already tried the flow shows "Not available".
- `2701720` (three stale manifests) — row red, warning shown, row still clickable.
- `5196330` (manifests current) — row green.
- Network failure or `warming` response — row stays neutral and clickable.
- Stale result from an earlier app id or after the provider flow closed — ignored.

---

### Task 1: Classify Ryuu manifestinfo responses

**Files:**
- Create: `sff/network/ryuu_availability.py`

**Interfaces:**
- Produces: `evaluate_manifest_info(data) -> str`, returning `current`, `outdated`, `missing`, or `unknown`.

- [ ] **Step 1: Create the pure evaluator with the GPL header**

Implement `evaluate_manifest_info(data)`: reject non-dict / warming / error-only responses as `unknown`; empty or missing `branch_manifests` as `missing`; pick `default_branch` (or first key) from `branch_manifests`; compare each `files` entry matching `^(\d+)_(\d+)\.manifest$` against `depots[depot_id]`; any mismatch returns `outdated`, otherwise `current`. No files returns `missing`.

- [ ] **Step 2: Verify against the three known responses**

Run `uv run python -c` with the recorded manifestinfo JSON for `5196330`, `2701720`, and `5359980` (or live `httpx.get`), asserting `current`, `outdated`, `missing` respectively, plus an empty dict returning `unknown`.

- [ ] **Step 3: Compile check**

Run: `uv run python -m py_compile sff/network/ryuu_availability.py`
Expected: no output.

---

### Task 2: Bridge slot and signal

**Files:**
- Modify: `sff/gui/bridges/misc_bridge.py`
- Modify: `sff/gui/web_bridge.py`
- Modify: `sff/webui/js/bridge.js`

**Interfaces:**
- Consumes: `evaluate_manifest_info(data)` from Task 1.
- Produces: Python slot `simple_check_ryuu(app_id)` emitting Qt signal `ryuu_availability_ready(str)` with JSON `{app_id, status}`; JS signal name `ryuu_availability_ready`.

- [ ] **Step 1: Add `_bridge_simple_check_ryuu(bridge, app_id)` to `misc_bridge.py`**

Validate `app_id.isdigit()`; use `bridge._run_async` with an `httpx.get` to `https://generator.ryuu.lol/manifestinfo/<app_id>` (12s timeout, follow redirects); map non-200, JSON errors, and exceptions to `unknown` with `logger.debug` breadcrumbs; emit the signal on done.

- [ ] **Step 2: Add the signal and slot in `web_bridge.py`**

Declare `ryuu_availability_ready = pyqtSignal(str)` beside the other signals; import `_bridge_simple_check_ryuu` with the other bridge functions; add `@pyqtSlot(str) def simple_check_ryuu(self, app_id)`.

- [ ] **Step 3: Wire the signal in `bridge.js`**

Add `'ryuu_availability_ready'` to the `signalNames` array in `_connectSignals`.

- [ ] **Step 4: Compile check**

Run: `uv run python -m py_compile sff/gui/bridges/misc_bridge.py sff/gui/web_bridge.py`
Expected: no output.

---

### Task 3: Simple UI choice screen

**Files:**
- Modify: `sff/webui/js/simple.js`
- Modify: `sff/webui/css/simple.css`

**Interfaces:**
- Consumes: `ryuu_availability_ready` signal from Task 2.
- Produces: `showProviderChoices()` renders Ryuu above Hubcap with status badge; `onRyuuAvailability(raw)` re-renders in place.

- [ ] **Step 1: Extend provider state**

In `beginProviderFlow`, add `ryuuStatus: null` and `ryuuCheckSent: false` to `_provider`.

- [ ] **Step 2: Trigger the check on free-provider miss**

At the top of `showProviderChoices`, when `ryuuCheckSent` is false and Ryuu has not been attempted, set it true and call `Bridge.call('simple_check_ryuu', _provider.appId)`. Add a matching stub to `bridge.js` simulation mode so preview mode can exercise the flow.

- [ ] **Step 3: Extend `choiceRow`**

Add an optional `extra` argument supporting `cls`, `badge`, and `disabled`; emit `disabled aria-disabled="true"` on the button and insert the badge after the description.

- [ ] **Step 4: Reorder and style choices**

In `showProviderChoices`, list Ryuu before Hubcap; apply `available`, `outdated`, `missing` classes and badges from `ryuuStatus`; disable Ryuu when `missing`; when no enabled choice remains, call `showUnavailable`. In the click handler, drop Ryuu from the chain when it is `missing`.

- [ ] **Step 5: Handle the result**

Add `onRyuuAvailability(raw)` that ignores results for a different app id or an inactive flow, maps unknown statuses to `unknown`, stores the status, and re-renders `showProviderChoices()` when that is the current screen. Register it in `init()` with `Bridge.on('ryuu_availability_ready', ...)`.

- [ ] **Step 6: Style the states in `simple.css`**

Add `--simple-success` / `--simple-success-soft` tokens, green/red row and badge styles, and a disabled row style with `pointer-events: none`.

- [ ] **Step 7: Syntax check**

Run: `node --check sff/webui/js/simple.js` and `node --check sff/webui/js/bridge.js`
Expected: no output.

---

### Task 4: Provider list and settings keys

**Files:**
- Modify: `sff/webui/js/simple.js`
- Modify: `sff/webui/css/simple.css`
- Modify: `sff/webui/index.html`
- Modify: `sff/gui/bridges/misc_bridge.py`
- Modify: `sff/gui/web_bridge.py`

- [ ] **Step 1: Render all three providers in order**

`showProviderChoices` renders Ryuu, Hubcap, Free Providers in that order. Exhausted providers get the `exhausted` class (red, strikethrough, disabled) instead of being filtered out. Free Providers uses the `free` class. The message reads "No available provider has found this game yet. Pick where to look next."

- [ ] **Step 2: Add settings key controls**

Add password inputs plus Add/Remove buttons for Hubcap and Ryuu to the Simple UI settings panel; wire Add to `connect_store` / `save_ryuu_key` and Remove to a new `simple_remove_provider_key` slot that clears the matching settings. Show Saved / Not set state from `get_all_settings` and refresh on the matching `task_finished` events.

- [ ] **Step 3: Verify**

Run the one-off Node harness for both the saved-key and no-key cases, and a fake-bridge check of `simple_remove_provider_key`. Expected: Ryuu row always present, Free Providers last, exhausted rows strikethrough, key removal clears the right settings.

---

### Task 5: Changelog

**Files:**
- Modify: `CHANGELOG.md`

- [ ] **Step 1: Add one entry under `## Unreleased` → `### Added`**

Describe the Ryuu availability check and the three row states in one or two sentences, without session narrative.

- [ ] **Step 2: Verify**

Run: `git diff --check`
Expected: no output.
