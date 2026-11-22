# Ryuu provider availability in Simple UI — design

## Intent

When free providers fail to find a game, Simple UI should tell the user whether Ryuu has it and whether Ryuu's copy is current, before they commit to a provider. The choice screen currently lists Hubcap and Ryuu with no availability information.

## Goals

- After a free-provider miss, check Ryuu automatically using the public `https://generator.ryuu.lol/manifestinfo/<app_id>` endpoint (no key needed).
- Search with a saved keyed provider first; if it doesn't have the game, fall back to Free Providers. Without a saved key, try Free Providers first and check Ryuu after a miss.
- Show Ryuu above Hubcap when available, and just above Free Providers when the game is absent.
- Colour the Ryuu row: green when its manifests are current, red when outdated, red and disabled when the game is absent.
- Keep the outdated row clickable with a warning that the game will be outdated.
- Show already-tried providers in red with a strikethrough; they stay visible instead of being filtered out.
- Let the Simple UI settings add and remove Hubcap and Ryuu API keys.

## Non-goals

- No Hubcap availability check (its `/api/games` endpoint requires a key).
- No change to the provider download cascade, key prompts, or the rest of Simple UI.

## Constraints

- One HTTP request supplies both availability and freshness.
- Freshness follows Ryuu's own logic: a stored file `<depot>_<manifest>.manifest` is outdated when its manifest ID differs from `branch_manifests[branch].depots[depot]`.
- A network failure or a `warming` response must never disable the Ryuu row.
- Simple UI keeps its fixed palette; status colours come from tokens in `simple.css`.

## Approach

Add a Python bridge slot `simple_check_ryuu(app_id)` that fetches manifestinfo off the UI thread and emits `ryuu_availability_ready` with `{app_id, status}`. A pure helper turns the response into `current`, `outdated`, `missing`, or `unknown`. `simple.js` starts the check when a free-provider attempt fails, then re-renders the choice screen with Ryuu first and a status badge. Direct browser `fetch` is rejected because cross-origin requests from QWebEngine are unreliable.

## Files

- `sff/network/ryuu_availability.py` (new): pure response evaluator.
- `sff/gui/bridges/misc_bridge.py`: async bridge helper.
- `sff/gui/web_bridge.py`: signals and slots, including provider-key removal.
- `sff/webui/js/bridge.js`: signal wiring.
- `sff/webui/js/simple.js`: check trigger, choice ordering, badges, result handler.
- `sff/webui/css/simple.css`: status colours and disabled row.
- `sff/webui/index.html`: bump the asset cache-bust token.
- `CHANGELOG.md`: Unreleased entry.
