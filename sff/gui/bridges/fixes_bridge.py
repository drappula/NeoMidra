# NeoMidra - Steam game setup and manifest tool
# Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
#
# This file is part of NeoMidra.
#
# NeoMidra is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# NeoMidra is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with NeoMidra.  If not, see <https://www.gnu.org/licenses/>.

"""Community fix flow for games that NeoMidra added to Steam.

A fix only replaces files that already exist inside a fully downloaded game,
so every step here refuses to move on until Steam's ACF reports the game
complete. The order is: full download -> manifests that match the fix ->
fix archive extracted over the install folder.
"""

from __future__ import annotations

import io
import json
import logging
import shutil
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import httpx

from sff.core.storage.acf import AppState
from sff.core.utils import manifests_staging_dir

logger = logging.getLogger(__name__)

FIXES_INDEX_URL = (
    "https://raw.githubusercontent.com/waylayers/game-fixes/refs/heads/main/fixes.json"
)
_INDEX_TTL_S = 600
_POLL_S = 3.0
_WAIT_TIMEOUT_S = 6 * 3600
_MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024
# catbox drops connections from library default agents, so downloads identify
# themselves as a browser.
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_PARTIAL_SUFFIXES = {".crdownload", ".part", ".tmp", ".download", ".opdownload"}

_BUSY_FLAGS = (
    AppState.StateDownloading
    | AppState.StateUpdateRunning
    | AppState.StateUpdatePaused
    | AppState.StateUpdateStarted
    | AppState.StateValidating
    | AppState.StateReconfiguring
    | AppState.StateAddingFiles
    | AppState.StatePreallocating
    | AppState.StateStaging
    | AppState.StateCommitting
    | AppState.StateUninstalling
)

_REASON_TEXT = {
    "not_downloaded": "Waiting for Steam to start the download",
    "downloading": "Steam is downloading the game",
    "update_required": "Steam needs to update the game",
    "busy": "Steam is working on the game files",
    "incomplete": "The game files are incomplete",
    "manifests_pending": "Steam is fetching the new manifests",
}

_ARCHIVE_MAGIC = (
    (b"PK\x03\x04", ".zip"),
    (b"Rar!", ".rar"),
    (b"7z\xbc\xaf", ".7z"),
)


# ── ACF readiness ─────────────────────────────────────────────────


def _library_roots(steam_path) -> list[Path]:
    roots: list[Path] = []
    try:
        from sff.core.storage.vdf import get_steam_libs

        if steam_path:
            roots = [Path(p) for p in get_steam_libs(steam_path)]
    except Exception as exc:
        logger.debug("fixes: steam library lookup failed: %s", exc)
    if steam_path and Path(steam_path) not in roots:
        roots.append(Path(steam_path))
    return roots


def _read_acf(steam_path, app_id: str):
    """Return (library_root, acf_path, AppState dict) or (None, None, None)."""
    from sff.core.storage.vdf import vdf_load

    for lib in _library_roots(steam_path):
        acf = lib / "steamapps" / f"appmanifest_{app_id}.acf"
        if not acf.is_file():
            continue
        try:
            data = vdf_load(acf) or {}
        except Exception as exc:
            logger.debug("fixes: ACF parse failed for %s: %s", acf, exc)
            continue
        return lib, acf, (data.get("AppState") or {})
    return None, None, None


def _as_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _readiness(app_state) -> tuple[bool, str, int, int]:
    """(ready, reason, bytes_done, bytes_total) for one AppState block."""
    if not app_state:
        return False, "not_downloaded", 0, 0
    flags = _as_int(app_state.get("StateFlags"))
    done = _as_int(app_state.get("BytesDownloaded"))
    total = _as_int(app_state.get("BytesToDownload"))
    if flags & int(AppState.StateUninstalled):
        return False, "not_downloaded", done, total
    if flags & int(AppState.StateUpdateRequired):
        return False, "update_required", done, total
    if flags & int(_BUSY_FLAGS):
        return False, "busy", done, total
    if flags & int(AppState.StateFilesMissing | AppState.StateFilesCorrupt):
        return False, "incomplete", done, total
    if not flags & int(AppState.StateFullyInstalled):
        return False, "incomplete", done, total
    if total and done < total:
        return False, "incomplete", done, total
    return True, "ready", done, total


def _percent(done: int, total: int) -> int:
    if total <= 0:
        return 0
    return max(0, min(100, int(done * 100 / total)))


# ── Fixes index ───────────────────────────────────────────────────


def _fixes_index_disk_path():
    from sff.core.utils import sff_data_dir

    return sff_data_dir() / "fixes_index.json"


def _load_disk_index():
    try:
        path = _fixes_index_disk_path()
        if not path.is_file():
            return None
        parsed = json.loads(path.read_text(encoding="utf-8"))
        data = parsed.get("entries")
        if not isinstance(data, dict):
            return None
        clean = {str(k): v for k, v in data.items() if isinstance(v, dict)}
        return float(parsed.get("fetched_at") or 0), clean
    except Exception as exc:
        logger.debug("fixes: disk index cache unreadable: %s", exc)
        return None


def _save_disk_index(data) -> None:
    try:
        path = _fixes_index_disk_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"fetched_at": time.time(), "entries": data}),
            encoding="utf-8",
        )
        tmp.replace(path)
    except Exception as exc:
        logger.debug("fixes: could not save disk index cache: %s", exc)


def _fetch_fixes_index():
    try:
        with httpx.Client(follow_redirects=True, headers={"User-Agent": _UA}, timeout=20.0) as client:
            response = client.get(FIXES_INDEX_URL)
            response.raise_for_status()
            parsed = response.json()
    except Exception as exc:
        logger.debug("fixes: index fetch failed (%s)", type(exc).__name__)
        return None
    if isinstance(parsed, dict):
        return {
            str(key): value
            for key, value in parsed.items()
            if isinstance(value, dict)
        }
    return {}


def _refresh_fixes_index_async(bridge) -> None:
    if getattr(bridge, "_fixes_index_refreshing", False):
        return
    bridge._fixes_index_refreshing = True

    def _bg():
        try:
            data = _fetch_fixes_index()
            if data is not None:
                bridge._fixes_index_cache = (time.time(), data)
                _save_disk_index(data)
                logger.debug("fixes: index refreshed with %d entries", len(data))
        finally:
            bridge._fixes_index_refreshing = False

    threading.Thread(target=_bg, name="fixes-index-refresh", daemon=True).start()


def _fixes_index(bridge, force: bool = False) -> dict:
    # Stale-while-revalidate: the fetch can take 20s+ on a slow DNS day, so
    # serve the disk copy instantly and refresh it in the background.
    now = time.time()
    cached = getattr(bridge, "_fixes_index_cache", None)
    if cached and not force and (now - cached[0]) < _INDEX_TTL_S:
        return cached[1]
    if not force:
        disk = _load_disk_index()
        if disk:
            ts, data = disk
            bridge._fixes_index_cache = (now, data)
            if (now - ts) > _INDEX_TTL_S:
                _refresh_fixes_index_async(bridge)
            return data
    data = _fetch_fixes_index()
    if data is None:
        return cached[1] if cached else {}
    bridge._fixes_index_cache = (time.time(), data)
    _save_disk_index(data)
    logger.debug("fixes: index refreshed with %d entries", len(data))
    return data


def _fix_entry_urls(entry: dict, key: str) -> list[str]:
    raw = entry.get(key)
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [str(url) for url in raw if isinstance(url, str) and url.startswith("http")]


# ── Listing ───────────────────────────────────────────────────────


def _bridge_library_list_games(bridge):
    """Every game NeoMidra manages, with the state its ACF reports."""
    # Opening the Simple UI library is its refresh. Drop the cached scan
    # (primed at startup, valid for an hour) so a game added since launch
    # shows up now instead of when the cache expires.
    bridge._installed_games_cache = None
    logger.debug("library: rescanning installed games for library list")
    try:
        games = json.loads(bridge.get_installed_games() or "[]")
    except Exception as exc:
        logger.warning("library: installed game scan failed: %s", exc)
        games = []
    # One localconfig read for the whole list; the per-row button needs a state.
    try:
        from sff.game.launch_options import online_fix_map
        online_fix = online_fix_map(bridge._steam_path)
    except Exception as exc:
        logger.debug("library: online fix state unavailable: %s", exc)
        online_fix = set()
    rows = []
    for game in games:
        app_id = str(game.get("app_id") or "").strip()
        if not app_id.isdigit():
            continue
        _, acf_path, app_state = _read_acf(bridge._steam_path, app_id)
        ready, reason, done, total = _readiness(app_state)
        rows.append({
            "app_id": app_id,
            "name": game.get("name") or f"App {app_id}",
            "installed": bool(game.get("installed")),
            "online_fix": app_id in online_fix,
            "ready": ready,
            "reason": reason,
            "bytes_done": done,
            "bytes_total": total,
            "path": game.get("path") or "",
            "added_at": int(_added_ts(bridge, app_id, acf_path)),
        })
    # Finished games stay on top; within each group the most recently added
    # comes first. Name order only breaks ties (same add time, or no stamp).
    rows.sort(key=lambda row: (
        0 if row["ready"] else 1, -row["added_at"], str(row["name"]).lower()))
    return json.dumps(rows)


def _fixes_list_games_data(bridge):
    """Managed games that have a fix, with the state their ACF reports."""
    try:
        games = json.loads(bridge.get_installed_games() or "[]")
    except Exception as exc:
        logger.warning("fixes: installed game scan failed: %s", exc)
        games = []
    index = _fixes_index(bridge)
    rows = []
    for game in games:
        app_id = str(game.get("app_id") or "").strip()
        if not app_id.isdigit() or app_id not in index:
            continue
        _, _, app_state = _read_acf(bridge._steam_path, app_id)
        ready, reason, done, total = _readiness(app_state)
        rows.append({
            "app_id": app_id,
            "name": game.get("name") or f"App {app_id}",
            "installed": bool(game.get("installed")),
            "ready": ready,
            "reason": reason,
            "bytes_done": done,
            "bytes_total": total,
            "path": game.get("path") or "",
            "has_fix": True,
        })
    rows.sort(key=lambda row: (0 if row["ready"] else 1, str(row["name"]).lower()))
    return rows


def _bridge_fixes_list_games(bridge):
    """Async list for the Fixes screen: the index fetch and install scan
    must not run on the GUI thread, or opening Fixes freezes the window."""
    def _do():
        return _fixes_list_games_data(bridge)

    def _on_done(rows):
        bridge.task_finished.emit(json.dumps({
            "task": "fixes_list", "success": True, "games": rows or [],
        }))

    bridge._run_async(_do, on_done=_on_done)


# ── HTTP ──────────────────────────────────────────────────────────


def _get_bytes(bridge, url: str, cancel: threading.Event, on_progress=None):
    """Stream a URL into memory, or None when cancelled / over the size cap."""
    try:
        with httpx.Client(
            follow_redirects=True,
            headers={"User-Agent": _UA},
            timeout=httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=20.0),
        ) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                total = _as_int(response.headers.get("Content-Length"))
                buffer = bytearray()
                for chunk in response.iter_bytes(256 * 1024):
                    if cancel.is_set():
                        return None
                    buffer.extend(chunk)
                    if len(buffer) > _MAX_DOWNLOAD_BYTES:
                        raise ValueError("file exceeds the size cap")
                    if on_progress:
                        on_progress(len(buffer), total)
                return bytes(buffer)
    except Exception as exc:
        logger.debug("fixes: download failed for %s (%s)", url, type(exc).__name__)
        return None


def _download_to_temp(bridge, url: str, cancel: threading.Event, on_progress):
    data = _get_bytes(bridge, url, cancel, on_progress)
    if not data:
        return None, None
    suffix = _guess_suffix(data, url)
    handle = tempfile.NamedTemporaryFile(prefix="neomidra-fix-", suffix=suffix, delete=False)
    with handle:
        handle.write(data)
    return Path(handle.name), suffix


def _guess_suffix(data: bytes, url: str) -> str:
    for magic, suffix in _ARCHIVE_MAGIC:
        if data.startswith(magic):
            return suffix
    suffix = Path(str(url).split("?")[0]).suffix.lower()
    return suffix if suffix in (".zip", ".rar", ".7z") else ".zip"


# ── Manifests ─────────────────────────────────────────────────────


def _collect_manifests(bridge, urls: list[str], cancel: threading.Event, emit) -> dict:
    """(depot, gid) -> raw manifest bytes for every manifest in the bundles."""
    from sff.manifest.identity import inspect_manifest

    raws: dict[tuple[str, str], bytes] = {}
    for url in urls:
        if cancel.is_set():
            return raws
        label = "Downloading manifests"
        data = _get_bytes(
            bridge, url, cancel,
            lambda done, total: emit(label, "manifests", pct=_percent(done, total),
                                     bytes_done=done, bytes_total=total),
        )
        if not data:
            logger.debug("fixes: manifest bundle unreachable: %s", url)
            continue
        members: list[bytes] = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if info.filename.lower().endswith(".manifest"):
                        members.append(archive.read(info))
        except zipfile.BadZipFile:
            members = [data]
        for raw in members:
            try:
                depot, gid = inspect_manifest(raw)
            except ValueError:
                continue
            raws[(str(depot), str(gid))] = raw
    return raws


def _installed_manifest_map(app_state) -> dict[str, str]:
    installed = (app_state or {}).get("InstalledDepots") or {}
    out: dict[str, str] = {}
    for depot, entry in installed.items():
        if isinstance(entry, dict) and str(depot).isdigit():
            gid = str(entry.get("manifest") or "")
            if gid.isdigit():
                out[str(depot)] = gid
    return out


def _manifests_differ(app_state, manifest_map: dict) -> bool:
    """True when Steam's installed depots are not already on the fix gids."""
    installed = _installed_manifest_map(app_state)
    return any(installed.get(str(depot)) != str(gid) for depot, gid in manifest_map.items())


def _install_manifests(bridge, raws: dict) -> dict:
    """Publish the manifests Steam has to read, then pin them in the Lua."""
    from sff.manifest.identity import publish_manifest

    depotcache = Path(bridge._steam_path) / "depotcache"
    depotcache.mkdir(parents=True, exist_ok=True)
    staging = manifests_staging_dir()
    staging.mkdir(parents=True, exist_ok=True)
    manifest_map: dict[str, str] = {}
    for (depot, gid), raw in raws.items():
        try:
            publish_manifest(depotcache, raw, int(depot), int(gid))
            publish_manifest(staging, raw, int(depot), int(gid))
            manifest_map[depot] = gid
        except Exception as exc:
            logger.warning("fixes: could not publish manifest %s_%s: %s", depot, gid, exc)
    return manifest_map


def _lua_paths(bridge, app_id: str) -> list[Path]:
    from sff.core.utils import root_folder

    steam_path = Path(bridge._steam_path)
    candidates = [steam_path / "config" / "stplug-in" / f"{app_id}.lua"]
    try:
        candidates.append(root_folder(outside_internal=True) / "saved_lua" / f"{app_id}.lua")
    except Exception:
        pass
    candidates.append(Path.cwd() / "saved_lua" / f"{app_id}.lua")
    return candidates


def _added_ts(bridge, app_id: str, acf_path) -> float:
    # The Lua is copied into Steam when the game is registered, before Steam
    # writes an ACF, and its mtime stays put while an ACF's churns with
    # download progress. Fall back to the ACF, then to 0 (sorts last).
    for path in _lua_paths(bridge, app_id):
        try:
            if path.is_file():
                return path.stat().st_mtime
        except OSError as exc:
            logger.debug("library: add-time stat failed for %s: %s", path, exc)
    if acf_path:
        try:
            return Path(acf_path).stat().st_mtime
        except OSError as exc:
            logger.debug("library: ACF stat failed for %s: %s", acf_path, exc)
    return 0.0


def _apply_pins(bridge, app_id: str, manifest_map: dict) -> int:
    from sff.lua.manager import write_manifest_pins_to_lua
    from sff.steam_tools_compat import install_lua_to_steam

    for path in _lua_paths(bridge, app_id):
        if not path.is_file():
            continue
        try:
            pinned = write_manifest_pins_to_lua(path, manifest_map)
        except Exception as exc:
            logger.warning("fixes: pinning %s failed: %s", path, exc)
            continue
        if pinned:
            install_lua_to_steam(bridge._steam_path, app_id, path)
        return pinned
    logger.debug("fixes: no Lua found to pin for %s", app_id)
    return 0


def _clear_acf_error_state(bridge, app_id: str) -> None:
    # Only the error counters: rewriting InstalledDepots to the fix gids
    # before Steam downloads would make the wait below pass on our own
    # patch instead of Steam's finished download.
    from sff.lua.writer import ACFWriter

    lib, acf, _ = _read_acf(bridge._steam_path, app_id)
    if not acf:
        return
    try:
        ACFWriter(lib)._patch_acf_error_state(acf)
    except Exception as exc:
        logger.warning("fixes: ACF error-state clear failed for %s: %s", app_id, exc)


def _lock_manifests(bridge, app_id: str, manifest_map: dict) -> int:
    """Pin the fix manifests in the Lua and switch this game's updates off,
    so Steam cannot drift the depots away from the fix afterwards."""
    pinned = _apply_pins(bridge, app_id, manifest_map)
    try:
        from sff.lua.update_pins import set_game_allow_update

        result = set_game_allow_update(bridge._steam_path, app_id, False)
        logger.debug("fixes: update lock for %s: ok=%s pinned=%s", app_id, result.get("ok"), pinned)
    except Exception as exc:
        logger.warning("fixes: could not lock updates for %s: %s", app_id, exc)
    return pinned


# ── Waiting on Steam ──────────────────────────────────────────────


def _wait_ready(bridge, app_id: str, cancel: threading.Event, emit, expect=None) -> str:
    """Block until the ACF reports the game fully downloaded.

    Returns "ready", "cancelled" or "timeout". When `expect` holds
    depot->gid pins, Steam also has to report those manifests as installed
    before the caller may continue.
    """
    deadline = time.time() + _WAIT_TIMEOUT_S
    last_reason = None
    while not cancel.is_set():
        _, _, app_state = _read_acf(bridge._steam_path, app_id)
        ready, reason, done, total = _readiness(app_state)
        if ready and expect and app_state:
            installed = app_state.get("InstalledDepots") or {}
            for depot, gid in expect.items():
                entry = installed.get(str(depot))
                if not isinstance(entry, dict) or str(entry.get("manifest")) != str(gid):
                    ready, reason = False, "manifests_pending"
                    break
        if ready:
            return "ready"
        if time.time() > deadline:
            logger.info("fixes: gave up waiting on %s (%s)", app_id, reason)
            return "timeout"
        emit(
            _REASON_TEXT.get(reason, "Waiting for Steam"),
            "waiting_download",
            pct=_percent(done, total),
            reason=reason,
            bytes_done=done,
            bytes_total=total,
        )
        last_reason = reason
        time.sleep(_POLL_S)
    logger.debug("fixes: wait cancelled for %s (last reason %s)", app_id, last_reason)
    return "cancelled"


def _downloads_dir() -> Path:
    return Path.home() / "Downloads"


def _find_downloaded(name: str):
    downloads = _downloads_dir()
    if not downloads.is_dir():
        return None
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    try:
        entries = [item for item in downloads.iterdir() if item.is_file()]
    except OSError:
        return None
    for item in entries:
        if item.suffix.lower() in _PARTIAL_SUFFIXES:
            continue
        if item.name.lower() == wanted:
            return item
    stem = Path(wanted).stem
    for item in entries:
        if item.suffix.lower() in _PARTIAL_SUFFIXES:
            continue
        if item.stem.lower() == stem:
            return item
    return None


def _wait_for_manual_file(bridge, app_id: str, name: str, cancel: threading.Event, emit):
    """Wait for a browser download the user has to start themselves."""
    while not cancel.is_set():
        supplied = getattr(bridge, "_fixes_supplied", {}).pop(app_id, None)
        if supplied:
            path = Path(supplied)
            if path.is_file():
                logger.info("fixes: user supplied %s", path)
                return path
        found = _find_downloaded(name)
        if found is not None:
            logger.info("fixes: found browser download %s", found)
            return found
        emit("Waiting for the fix file to finish downloading", "waiting_file", name=name)
        time.sleep(_POLL_S)
    return None


# ── Extraction ────────────────────────────────────────────────────


def _extract_into(archive: Path, target: Path) -> None:
    from sff.zip import safe_extract_7z, safe_extract_rar, safe_extract_zip

    with archive.open("rb") as handle:
        head = handle.read(8)
    suffix = _guess_suffix(head, archive.name)
    if suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            safe_extract_zip(zf, target)
    elif suffix == ".rar":
        import rarfile

        with rarfile.RarFile(archive) as rf:
            safe_extract_rar(rf, target)
    elif suffix == ".7z":
        import py7zr

        with py7zr.SevenZipFile(archive, mode="r") as zf:
            safe_extract_7z(zf, target)
    else:
        raise ValueError(f"Unsupported archive type: {suffix}")


def _merge_tree(source: Path, destination: Path) -> int:
    """Copy the archive payload over the install folder, merging folders."""
    entries = list(source.iterdir())
    root = entries[0] if len(entries) == 1 and entries[0].is_dir() else source
    written = 0
    for item in root.iterdir():
        target = destination / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
        written += 1
    return written


def _extract_over_game(archive: Path, game_dir: Path) -> int:
    staging = Path(tempfile.mkdtemp(prefix="neomidra-fix-extract-"))
    try:
        _extract_into(archive, staging)
        return _merge_tree(staging, game_dir)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# ── Flow ──────────────────────────────────────────────────────────


def _bridge_fixes_start(bridge, app_id):
    app_id = str(app_id or "").strip()
    if not app_id.isdigit():
        logger.warning("fixes_start: invalid app_id %r", app_id)
        return
    running = getattr(bridge, "_fixes_running", None)
    if running is None:
        running = bridge._fixes_running = set()
    if app_id in running:
        logger.debug("fixes_start: %s already running", app_id)
        return
    running.add(app_id)

    def _do():
        try:
            _run_fix_flow(bridge, app_id)
        finally:
            running.discard(app_id)
            bridge._fixes_cancel.pop(app_id, None)

    bridge._run_async(_do)


def _run_fix_flow(bridge, app_id: str) -> None:
    cancel = threading.Event()
    bridge._fixes_cancel[app_id] = cancel

    def emit(message, stage="working", **extra):
        payload = {"app_id": app_id, "stage": stage, "message": message}
        payload.update(extra)
        try:
            bridge.fixes_progress.emit(json.dumps(payload))
        except Exception:
            logger.debug("fixes: progress emit failed", exc_info=True)

    archive = None
    try:
        entry = _fixes_index(bridge).get(app_id)
        if not entry:
            emit("No fix is available for this game", "error", success=False)
            return
        game_name = str(entry.get("name") or "")

        emit("Checking game files", "start")
        _, _, app_state = _read_acf(bridge._steam_path, app_id)
        ready, reason, done, total = _readiness(app_state)
        if not ready:
            emit(
                "Download the game in Steam before applying a fix",
                "download_required",
                reason=reason,
                bytes_done=done,
                bytes_total=total,
            )
        state = _wait_ready(bridge, app_id, cancel, emit)
        if state == "cancelled":
            emit("Cancelled", "cancelled", success=False)
            return
        if state == "timeout":
            emit("Steam never finished the download", "error", success=False)
            return

        manifests = _collect_manifests(
            bridge, _fix_entry_urls(entry, "manifests") or _fix_entry_urls(entry, "manifest"),
            cancel, emit,
        )
        if cancel.is_set():
            emit("Cancelled", "cancelled", success=False)
            return
        if manifests:
            fix_map = {str(depot): str(gid) for depot, gid in manifests}
            _, _, app_state = _read_acf(bridge._steam_path, app_id)
            if _manifests_differ(app_state, fix_map):
                # Steam is on different manifests than the fix needs: seed
                # the fix manifests, pin them in the Lua, then let Steam
                # download the game onto them and wait until its own ACF
                # reports those exact gids installed.
                emit("Installing the manifests this fix needs", "manifests")
                manifest_map = _install_manifests(bridge, manifests)
                _apply_pins(bridge, app_id, manifest_map)
                _clear_acf_error_state(bridge, app_id)
                emit(
                    "Download the game again in Steam so the fixed files match",
                    "download_required",
                    reason="manifests",
                    depots=len(manifest_map),
                )
                state = _wait_ready(bridge, app_id, cancel, emit, expect=manifest_map)
                if state == "cancelled":
                    emit("Cancelled", "cancelled", success=False)
                    return
                if state == "timeout":
                    emit("Steam never finished downloading the new manifests", "error", success=False)
                    return
            else:
                logger.debug("fixes: %s already on the fix manifests", app_id)
                manifest_map = _install_manifests(bridge, manifests)
            # Lock before applying: active pins + updates off for this game,
            # so Steam cannot move the depots away from the fix afterwards.
            _lock_manifests(bridge, app_id, manifest_map)

        fix_urls = _fix_entry_urls(entry, "fix")
        direct = [url for url in fix_urls if "catbox.moe" in url]
        manual = [url for url in fix_urls if url not in direct]
        for url in direct:
            emit("Downloading the fix", "downloading", pct=0)
            archive, _ = _download_to_temp(
                bridge, url, cancel,
                lambda done, total: emit("Downloading the fix", "downloading", pct=_percent(done, total),
                                         bytes_done=done, bytes_total=total),
            )
            if archive:
                break
            logger.debug("fixes: fix download failed for %s, trying the next link", url)
        if archive is None and manual:
            emit(
                "Download the fix in your browser",
                "manual_download",
                url=manual[0],
                name=game_name,
                downloads=str(_downloads_dir()),
            )
            archive = _wait_for_manual_file(bridge, app_id, game_name, cancel, emit)
        if cancel.is_set():
            emit("Cancelled", "cancelled", success=False)
            return
        if archive is None:
            emit("Could not obtain the fix file", "error", success=False)
            return

        game_dir = bridge._find_installed_game_dir(app_id)
        if not game_dir or not Path(game_dir).is_dir():
            emit("The game folder could not be found", "error", success=False)
            return
        emit(f"Extracting the fix into {Path(game_dir).name}", "extracting")
        written = _extract_over_game(Path(archive), Path(game_dir))
        emit(
            f"Fix applied to {written} file(s). Start the game from Steam.",
            "done",
            success=True,
            written=written,
            path=str(game_dir),
        )
        logger.info("fixes: applied fix for %s into %s (%d entries)", app_id, game_dir, written)
    except Exception as exc:
        logger.exception("fixes: flow failed for %s: %s", app_id, exc)
        emit(f"Fix failed: {exc}", "error", success=False)
    finally:
        if archive is not None:
            try:
                Path(archive).unlink(missing_ok=True)
            except OSError:
                pass


def _bridge_fixes_supply_file(bridge, app_id, path):
    app_id = str(app_id or "").strip()
    path = str(path or "").strip()
    if not app_id or not path:
        return ""
    supplied = getattr(bridge, "_fixes_supplied", None)
    if supplied is None:
        supplied = bridge._fixes_supplied = {}
    supplied[app_id] = path
    logger.info("fixes: user picked %s for %s", path, app_id)
    return path


def _bridge_fixes_cancel(bridge, app_id):
    app_id = str(app_id or "").strip()
    cancel = getattr(bridge, "_fixes_cancel", {}).get(app_id)
    if cancel is not None:
        cancel.set()
        logger.debug("fixes: cancel requested for %s", app_id)


def _bridge_fixes_open_download(bridge, app_id):
    """Hand Steam the download: install when new, validate when installed."""
    app_id = str(app_id or "").strip()
    if not app_id.isdigit():
        return
    _, acf, _ = _read_acf(bridge._steam_path, app_id)
    verb = "validate" if acf else "install"
    try:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        opened = QDesktopServices.openUrl(QUrl(f"steam://{verb}/{app_id}"))
        logger.info("fixes: opened steam://%s/%s (%s)", verb, app_id, opened)
    except Exception as exc:
        logger.warning("fixes: could not open steam://%s/%s: %s", verb, app_id, exc)
