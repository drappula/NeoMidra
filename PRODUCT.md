# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Operating Context

NeoMidra is a desktop application for Windows 11 and Linux. Its PyQt6 shell embeds a QWebEngine view that renders a local HTML/CSS/JS interface from `sff/webui/`. A CLI entry point (`Main.py`) shares the same `sff/` core. Typical sessions are short and task-driven: install or update LumaCore, add a game, fix a broken launch, adjust a setting, then return when a Steam update breaks an injected build.

## Users

People maintaining a personal Steam library for offline play. They know what they want to do (get a game running, install LumaCore, change a setting) and should not have to understand manifests, depot keys, or injection internals to do it.

## Product Purpose

Make Steam game setup, manifest acquisition, and game fixes reliable and repeatable. Success is a game that launches offline with its DLC and fixes intact, with a first-time user reaching the one action they need in a single glance.

## Capabilities and Constraints

- Two UI modes: **Simple UI** (default) and **Advanced UI** (the existing full web UI). The classic Qt widget UI is removed from the codebase.
- Windows uses LumaCore DLL injection; Linux uses SLSsteam and native downloaders. LumaCore installation is a required setup step on Windows.
- Preferences persist in `settings.bin` via `sff/core/storage/settings.py`.
- JS calls Python through `window.bridge` over QWebChannel; slots live in `sff/gui/web_bridge.py` and delegate to `sff/gui/bridges/*`.
- `DownloadManager` must be initialized at GUI startup — web-mode download tracking depends on `ui.download_manager`.
- No test suite or linter config; verification is `py_compile` plus a manual run.

## Brand Commitments

- Name: NeoMidra. Logo assets: `NeoMidra.png`, `NeoMidra.ico`, `sff/webui/assets/NeoMidra.png`.
- Advanced UI ships 37 selectable themes (Gold is the default for new installs) and must keep them intact.
- GPL-3.0-or-later. Every new source file starts with the project GPL header block.
- Prose that ships must read naturally; comments are sparse and war-story comments are preserved.

## Evidence on Hand

- `README.md`, `docs/USER_GUIDE.md`, and `CHANGELOG.md` document current behavior.
- `sff/webui/` is the shipped visual implementation; `sff/gui/main_window.py` owns the Qt shell and mode selection.
- Bridge entry points for the three Simple UI actions already exist: `install_lumacore`, `search_games`, `set_setting`/`get_setting`.

## Product Principles

- The default view shows only the actions a user needs now; advanced capability stays one click away.
- New shell work must not regress existing download, fix, or settings workflows.
- Mode changes are instant and reversible, with the choice persisted across launches.

## Accessibility & Inclusion

- Fixed set of shipped locales (`sff/locales/webui_*.json`); new Simple UI copy should use existing i18n keys where available and remain English-safe otherwise.
