# Simple UI / Advanced UI — design

Date: 2026-11-21

## Intent

Replace the two UI-mode concept ("classic" Qt widgets vs "modern" web UI) with two web UI modes: **Simple UI** (new default for everyone) and **Advanced UI** (today's web UI, unchanged). Delete the classic Qt widget UI from the codebase. Simple UI is a calm, minimalist landing view that exposes exactly three jobs — set up LumaCore, add a game, change a setting — plus a way to switch to Advanced UI.

## Goals

- First launch lands in Simple UI for every user, including existing installs.
- Advanced UI is reachable in one click and keeps all current features and themes.
- Classic Qt tabs, menus, and their modules are gone; nothing in the repo references them.
- All three Simple UI actions use existing bridge entry points — no new backend capabilities.

## Non-goals

- Redesigning Advanced UI or changing any of its 37 themes.
- Adding features beyond the three Simple UI actions and the mode switch.
- Changing the CLI (`Main.py`) or the shared `sff/` core.

## Approaches

1. **Separate `simple.html` entry point** — load a second document when mode is simple. Rejected: duplicates bridge init, CSS, and assets; two documents to keep in sync.
2. **One `index.html`, two mode layers** (chosen) — a Simple UI layer sits alongside the existing sidebar/content layer; `data-ui-mode` on `<html>` switches which is visible. One bridge, one asset set, instant reversible switching with no page reload.
3. **Keep classic as a hidden mode** — rejected by explicit decision: remove classic UI code completely.

## Design

### Mode state

- Replace `Settings.USE_MODERN_UI` (`use_modern_ui`, bool) with `Settings.UI_MODE` (`ui_mode`, str) with values `simple` / `advanced` and default `simple`.
- On startup, ignore any stale `use_modern_ui` value; everyone starts in Simple UI. Persist `ui_mode` on first launch.
- New bridge slots `get_ui_mode` and `set_ui_mode(mode)`. `set_ui_mode` validates the value, persists it, and pushes it into the page with `runJavaScript("App.applyUIMode(...)")` — no reload.
- Remove `toggle_ui` / `_toggle_web_ui` and the `#home-toggle-ui` button from Advanced UI Home.

### Qt shell (`sff/gui/main_window.py`)

- Always load `sff/webui/index.html`. No `QTabWidget`, no menubar, no classic tabs, no classic game picker or classic LumaCore/settings dialogs.
- Initialize `DownloadManager` in `__init__` (it was previously created only in `_build_classic_ui`, and web-mode downloads depend on it).
- Keep the QWebChannel, `WebBridge`, log window, tray, splash, theme, and updater paths unchanged.
- Delete modules: `store_tab.py`, `downloads_tab.py`, `fix_game_tab.py`, `cloud_saves_tab.py`, `help_buttons.py`. Keep shared modules (`log_window.py`, `themes.py`, `title_bar.py`, `gui_prompts.py`, `bulk_import.py`, `gen_web_bridge.py`).

### Simple UI layer (`sff/webui/`)

- `index.html`: add `<div id="simple-ui">` with a single centered shell — brand mark, one line of copy, and four large actions:
  - **Setup** — primary when LumaCore is missing; reuses the existing `#lc-setup-modal` after `lumacore_check_update` detection. When installed it collapses to a quiet "LumaCore ready" status line.
  - **Search** — opens a focused search panel; calls `search_games` and renders results. A result's Add button opens the existing `Components.showDownloadModal()` so the full download flow is reused.
  - **Settings** — opens a focused panel with the most common toggles via `get_all_settings` / `set_setting`, with an "All settings" link that jumps to Advanced UI settings.
  - **Switch to Advanced UI** — a quiet text button that calls `set_ui_mode('advanced')`.
- `css/simple.css`: new file loaded after `modern.css`, scoped to `[data-ui-mode="simple"]` and `.simple-*` classes so Advanced UI visuals are untouched. Quiet dark palette — near-neutral surfaces, hairline borders, one restrained accent, system type stack, generous spacing, subtle focus/interaction motion. Honors `prefers-reduced-motion`.
- `js/simple.js`: new file that owns mode detection, the three panels, and their bridge calls.
- `js/app.js`: bootstrap `ui_mode` from the bridge, call `App.applyUIMode(mode)`, export it; leave all Advanced UI page logic intact.

### Constraints on the visual build

- Operate surface, code-led. The world contributes type, palette, density, and one signature move only — never the navigation model or controls.
- The signature move is a gentle focus transition: the four actions settle into place on entry, and opening a panel lifts it over a dimmed shell. No decorative motion that hides state.
- Every control is a standard button, input, or link with visible focus rings; target sizes ≥44px; text contrast ≥4.5:1.

## Verification

- `py_compile` every changed Python file.
- Confirm no remaining references to removed modules or `use_modern_ui` outside settings migration.
- Run the mechanical impeccable detector once over the changed web UI targets.
- Manual launch of the GUI to confirm both modes render and all three Simple UI actions reach their existing flows (startup warnings about the Qt portal are harmless).
- `CHANGELOG.md` entry under `## Unreleased`.
