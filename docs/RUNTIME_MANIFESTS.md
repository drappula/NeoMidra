# Runtime manifest acquisition

On Windows, open Auto LC Setup and expand Runtime manifest acquisition. Choose
sources in order, choose the Ryuu key type if used, and save. Manage provider
keys through the existing Settings controls. New installations start disabled.

LumaCore acquires the exact depot/GID selected by Steam. Steam downloads game
chunks and commits installed state. Per-game update choices remain in Auto Update
Games. Enabling acquisition does not remove a pinned version.

LuaTools, ManifestDeX, steam.run and wudrm are not separate choices. **Free
Sources** is one source that walks them in a fixed order — LuaTools first, then
ManifestDeX, steam.run and wudrm — and stops at the first manifest whose depot/GID
identity verifies. The mirrors only return a request code, which LumaCore redeems
on Valve's CDN. The status line names the route that answered (`free/<route>`).
Hubcap generates an exact manifest from an API key. Ryuu downloads an app/branch
ZIP and extracts only the requested manifest. DepotBox remains a Lua/build-metadata
source; its standalone manifest-download capability has not been established.

SteaMidra exports DPAPI CurrentUser-protected keys to
`<Steam>/lumacore/provider_credentials.dat` before enabling sources. LumaCore
refreshes credentials and configuration while Steam runs. SteaMidra can then be
closed. Clearing or changing keys updates the export. Hidden setting values are
redacted in logs.

Hubcap usage lives in `<Steam>/lumacore/state/provider_usage.toml`. SteaMidra and
LumaCore lock byte zero of `provider_usage.lock` with the same Windows lock
protocol. Reservations survive crashes and uncertain timeouts. Only requests
known not to have been sent can be refunded; completed requests reconcile with
later usage probes.

Status distinguishes missing content, missing/rejected credentials, quota,
unsupported capabilities, and absent hooks. Retry last manifest asks LumaCore to
retry that exact known request; it does not mark the game installed or change its
pins. LumaCore's Steam UI companion can resume an unpaused failed update after
late publication. Unsupported Steam builds and pending-cache paths can still
require manual recovery.

Manifest validation and publication are shared by sequential/parallel downloads,
local promotion, and provider ZIP extraction. Wrong identity, malformed sections,
oversized bodies, ZIP traversal/duplicates, and failed CRCs are rejected before a
root-cache file is replaced.

Run the isolated contracts with the project venv:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p test_manifest_contracts.py -v
```

Native interop checks run when sibling `LumaCore/build/Debug/ManifestContracts.exe`
exists. They use temporary credentials and loopback fixtures, not production quota.
