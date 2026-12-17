# SteaMidra - Steam game setup and manifest tool (SFF)
# Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
#
# This file is part of SteaMidra.
#
# SteaMidra is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# SteaMidra is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with SteaMidra. If not, see <https://www.gnu.org/licenses/>.

import json
import logging
import os
import re
import sys
import tempfile
import threading
import tomllib
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)
_sync_lock = threading.RLock()
CAPABILITIES = {
    # "free" is the only credential-free choice in the UI. LumaCore walks it in
    # order — LuaTools, ManifestDeX, steam.run, wudrm — and stops at the first
    # manifest whose depot/GID identity verifies. The individual routes stay
    # accepted here so a config written for one of them still validates, and
    # "luatools" stays valid for configurations written before Free Sources.
    "free": {"manifest_bytes": True, "credential": False, "label": "Free Sources",
             "includes": ["luatools", "manifestdex", "steamrun", "wudrm"],
             "reason": "LuaTools first, then the ManifestDeX, steam.run and wudrm request-code mirrors."},
    "luatools": {"manifest_bytes": True, "credential": False, "label": "LuaTools",
                 "hidden": True},
    "manifestdex": {"manifest_bytes": True, "credential": False, "label": "ManifestDeX",
                    "hidden": True},
    "steamrun": {"manifest_bytes": True, "credential": False, "label": "steam.run",
                 "hidden": True},
    "wudrm": {"manifest_bytes": True, "credential": False, "label": "wudrm",
              "hidden": True},
    "hubcap": {"manifest_bytes": True, "credential": True, "label": "Hubcap"},
    "ryuu": {"manifest_bytes": True, "credential": True, "bundle": True, "label": "Ryuu"},
    "depotbox": {"manifest_bytes": False, "credential": True, "label": "DepotBox",
                 "reason": "DepotBox provides Lua and build metadata. No manifest-download endpoint is verified."},
}


def atomic_write(path: Path, data: bytes, private=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if private and sys.platform == "win32":
        import win32api
        import win32con
        import win32file
        import win32security
        import pywintypes
        import ntsecuritycon

        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
        acl = win32security.ACL()
        acl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, sid)
        acl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS,
                                win32security.CreateWellKnownSid(win32security.WinLocalSystemSid))
        sd = win32security.SECURITY_DESCRIPTOR()
        sd.SetSecurityDescriptorDacl(1, acl, 0)
        sd.SetSecurityDescriptorControl(win32security.SE_DACL_PROTECTED, win32security.SE_DACL_PROTECTED)
        attributes = pywintypes.SECURITY_ATTRIBUTES()
        attributes.SECURITY_DESCRIPTOR = sd
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            handle = win32file.CreateFile(str(temporary), win32con.GENERIC_WRITE, 0, attributes,
                                          win32con.CREATE_NEW, win32con.FILE_ATTRIBUTE_NORMAL, None)
            try:
                win32file.WriteFile(handle, data)
                win32file.FlushFileBuffers(handle)
            finally:
                handle.Close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise ValueError("Unsupported manifest setting type")


def _read_config(path):
    if not path.exists():
        return "", {}
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("LumaCore config exceeds size limit")
    text = path.read_text(encoding="utf-8-sig")
    return text, tomllib.loads(text)


def _merge_manifest_config(text, document, changes):
    return _merge_table_section(text, document, "manifest_update", changes)


def _merge_table_section(text, document, table, changes):
    settings = dict(document.get(table, {}))
    settings.update(changes)
    section = f"[{table}]\n" + "\n".join(
        f"{json.dumps(key)} = {_toml_value(value)}" for key, value in settings.items()
    ) + "\n"
    heading = re.search(rf"(?m)^\s*\[{re.escape(table)}\]\s*(?:#[^\n]*)?\n", text)
    if heading:
        following = re.search(r"(?m)^\s*\[", text[heading.end():])
        end = heading.end() + following.start() if following else len(text)
        result = text[:heading.start()] + section + "\n" + text[end:]
    elif table in document:
        raise ValueError(f"Use a [{table}] table for managed configuration")
    else:
        result = text.rstrip() + "\n\n" + section
    tomllib.loads(result)
    return result.encode("utf-8")


def _keys():
    from sff.core.storage.settings import get_setting
    from sff.core.structs import Settings
    mapping = {
        "hubcap_api_key": Settings.HUBCAP_KEY,
        "ryuu_premium_key": Settings.RYUU_API_KEY,
        "depotbox_api_key": Settings.DEPOTBOX_KEY,
    }
    values = {}
    for name, setting in mapping.items():
        value = get_setting(setting) or ""
        if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 or ord(c) >= 127 for c in value):
            raise ValueError(f"Invalid credential format for {name}")
        values[name] = value
    if not values["ryuu_premium_key"]:
        # Pre-consolidation keys live in the legacy slot; export them as the
        # single premium key this schema now carries.
        legacy = get_setting(Settings.RYUU_KEY) or ""
        if not isinstance(legacy, str) or len(legacy) > 4096 or any(ord(c) < 32 or ord(c) >= 127 for c in legacy):
            raise ValueError("Invalid credential format for ryuu_premium_key")
        values["ryuu_premium_key"] = legacy
    return values


def export_credentials(root: Path, values=None):
    if sys.platform != "win32":
        return False
    import win32crypt
    values = _keys() if values is None else values
    if set(values) - {"hubcap_api_key", "ryuu_premium_key", "depotbox_api_key"}:
        raise ValueError("Unknown provider credential field")
    for value in values.values():
        if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 or ord(c) >= 127 for c in value):
            raise ValueError("Invalid credential format")
    plaintext = bytearray(("schema_version = 1\n" + "\n".join(
        f"{name} = {_toml_value(value)}" for name, value in values.items()
    ) + "\n").encode("utf-8"))
    target = Path(root) / "lumacore/provider_credentials.dat"
    try:
        if target.exists() and target.stat().st_size <= 65536:
            try:
                previous = bytearray(win32crypt.CryptUnprotectData(target.read_bytes(), None, None, None, 1)[1])
                try:
                    if previous == plaintext:
                        return True
                finally:
                    previous[:] = b"\0" * len(previous)
            except Exception:
                logger.debug("Replacing undecryptable LumaCore credential export")
        encrypted = win32crypt.CryptProtectData(bytes(plaintext), "LumaCore provider credentials v1", None, None, None, 1)
        atomic_write(target, encrypted, private=True)
        return True
    finally:
        plaintext[:] = b"\0" * len(plaintext)


def sync_runtime_configuration(steam_path=None):
    if sys.platform != "win32":
        return False
    from sff.core.storage.settings import get_setting
    from sff.core.structs import Settings
    raw = steam_path or get_setting(Settings.STEAM_PATH)
    if not raw:
        return False
    root = Path(raw)
    if not (root / "steam.exe").is_file() or not (root / "steamclient64.dll").is_file():
        logger.debug("LumaCore configuration skipped for invalid Steam installation")
        return False
    with _sync_lock:
        try:
            logger.debug("Synchronizing LumaCore provider configuration")
            text, document = _read_config(root / "lumacore.toml")
            changes = {"credentials_file": "lumacore/provider_credentials.dat"}
            enabled = get_setting(Settings.MANIFEST_UPDATE_ENABLED)
            sources = get_setting(Settings.MANIFEST_UPDATE_SOURCES)
            if enabled is not None:
                changes["enabled"] = enabled is True
            elif "manifest_update" not in document:
                legacy = document.get("manifest_fetch", {})
                changes["enabled"] = bool(legacy.get("archive_enabled", True)) if any(k in legacy for k in ("archive_enabled", "archive_url", "archive_dir")) else False
                if any(k in legacy for k in ("archive_enabled", "archive_url", "archive_dir")):
                    changes["sources"] = ["custom"]
                    changes["archive_url"] = legacy.get("archive_url", "https://manifest.luastools.xyz/m/{depotid}/{gid}")
                    if legacy.get("archive_dir"):
                        changes["local_sources"] = [legacy["archive_dir"]]
            if sources is not None:
                selected = [s.strip().lower() for s in sources.split(",") if s.strip()]
                if len(selected) != len(set(selected)) or any(s not in CAPABILITIES for s in selected):
                    raise ValueError(f"Manifest sources must be unique names from {', '.join(CAPABILITIES)}")
                changes["sources"] = selected
            changes["ryuu_credential_type"] = "premium"
            output = _merge_manifest_config(text, document, changes)
            export_credentials(root)
            if output.decode("utf-8") != text:
                atomic_write(root / "lumacore.toml", output)
            return True
        except Exception:
            logger.warning("LumaCore provider configuration could not be synchronized", exc_info=False)
            return False


def setting_changed(key):
    from sff.core.structs import Settings
    if key == Settings.ONLINEFIX_SHOW_PRESENCE:
        sync_onlinefix_settings()
        return
    relevant = {Settings.HUBCAP_KEY, Settings.RYUU_KEY, Settings.RYUU_API_KEY, Settings.DEPOTBOX_KEY,
                Settings.STEAM_PATH, Settings.MANIFEST_UPDATE_ENABLED, Settings.MANIFEST_UPDATE_SOURCES}
    if key in relevant:
        sync_runtime_configuration()


def sync_onlinefix_settings(steam_path=None):
    """Write the online-fix presence preference into LumaCore's lumacore.toml.

    Only the show_presence key is touched; comments and the per-app lists stay
    exactly as the user wrote them. LumaCore reads the file at boot, so a running
    Steam keeps the old value until the next start.
    """
    if sys.platform != "win32":
        return False
    from sff.core.storage.settings import get_setting
    from sff.core.structs import Settings
    raw = steam_path or get_setting(Settings.STEAM_PATH)
    if not raw:
        return False
    root = Path(raw)
    if not (root / "steamclient64.dll").is_file():
        logger.debug("Online-fix configuration skipped for invalid Steam installation")
        return False
    value = get_setting(Settings.ONLINEFIX_SHOW_PRESENCE)
    if value is None:
        return False
    with _sync_lock:
        try:
            text, _ = _read_config(root / "lumacore.toml")
            output = _set_table_key(text, "onlinefix", "show_presence", value is True).encode("utf-8")
            tomllib.loads(output.decode("utf-8"))
            if output.decode("utf-8") != text:
                atomic_write(root / "lumacore.toml", output)
            logger.debug("Synchronized LumaCore online-fix presence=%s", value is True)
            return True
        except Exception:
            logger.warning("LumaCore online-fix configuration could not be synchronized", exc_info=False)
            return False


def _set_table_key(text, table, key, value):
    """Set one key inside one table, leaving every other line untouched.

    Rewriting a whole table drops the user's comments on other keys in it, which
    is acceptable for provider settings but not for a file people hand-edit.
    """
    literal = _toml_value(value)
    line_re = re.compile(rf'(?m)^[ \t]*"?{re.escape(key)}"?[ \t]*=[^\n]*$')
    heading = re.search(rf"(?m)^[ \t]*\[{re.escape(table)}\][ \t]*(?:#[^\n]*)?$", text)
    if heading is None:
        return text.rstrip() + f"\n\n[{table}]\n{key} = {literal}\n"

    following = re.search(r"(?m)^[ \t]*\[", text[heading.end():])
    section_end = heading.end() + following.start() if following else len(text)
    section = text[heading.end():section_end]
    existing = line_re.search(section)
    if existing:
        start = heading.end() + existing.start()
        end = heading.end() + existing.end()
        return text[:start] + f"{key} = {literal}" + text[end:]
    return text[:heading.end()] + f"\n{key} = {literal}" + text[heading.end():]


def runtime_status(root):
    path = Path(root) / "lumacore/status.json"
    try:
        if path.stat().st_size > 1024 * 1024:
            raise ValueError("Status too large")
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"acquisition": data.get("manifest_update", {}), "hook": data.get("manifest_hook", {}),
                "recovery": data.get("manifest_recovery", {}),
                "capabilities": CAPABILITIES}
    except (OSError, ValueError):
        return {"acquisition": {"state": "unavailable", "reason": "status-missing"}, "capabilities": CAPABILITIES}


def runtime_settings(root):
    from sff.core.storage.settings import get_setting
    from sff.core.structs import Settings
    status = runtime_status(root)
    _, document = _read_config(Path(root) / "lumacore.toml")
    config = document.get("manifest_update", {})
    status["config"] = {"enabled": config.get("enabled", False),
                        "sources": config.get("sources", ["free", "hubcap", "ryuu"])}
    status["credentials"] = {
        "hubcap": bool(get_setting(Settings.HUBCAP_KEY)),
        "ryuu_premium": bool(get_setting(Settings.RYUU_API_KEY) or get_setting(Settings.RYUU_KEY)),
        "depotbox": bool(get_setting(Settings.DEPOTBOX_KEY)),
    }
    return status


def source_label(name):
    """Display name for a manifest source, so the UI never shows a bare key."""
    return CAPABILITIES.get(name, {}).get("label", name)


def free_source_names():
    """Sources merged behind the credential-free "free" source."""
    return list(CAPABILITIES["free"]["includes"])


def save_runtime_settings(root, enabled, sources):
    from sff.core.storage.settings import set_setting
    from sff.core.structs import Settings
    if not isinstance(enabled, bool) or not isinstance(sources, list) or len(sources) > 4:
        raise ValueError("Invalid runtime manifest settings")
    if len(sources) != len(set(sources)) or any(s not in CAPABILITIES for s in sources):
        raise ValueError("Choose each manifest source at most once")
    if "depotbox" in sources:
        raise ValueError(CAPABILITIES["depotbox"]["reason"])
    if "free" in sources and any(s in free_source_names() for s in sources):
        raise ValueError("Free Sources already includes LuaTools, wudrm, ManifestDeX and steam.run")
    if enabled and not sources:
        raise ValueError("Choose at least one manifest source")
    # Disable first when requested; enable only after credential publication.
    if not enabled:
        set_setting(Settings.MANIFEST_UPDATE_ENABLED, False)
    export_credentials(Path(root))
    set_setting(Settings.MANIFEST_UPDATE_SOURCES, ",".join(sources))
    set_setting(Settings.MANIFEST_UPDATE_ENABLED, enabled)
    if not sync_runtime_configuration(root):
        raise RuntimeError("Provider configuration could not be written. Check Steam path and folder access.")
    return runtime_settings(root)


def retry_manifest(root, depot_id, gid):
    depot, manifest = int(depot_id), int(gid)
    if not 0 < depot < 2**32 or not 0 < manifest < 2**64:
        raise ValueError("Invalid depot or manifest ID")
    atomic_write(Path(root) / "lumacore/state/manifest_retry.toml",
                 f'schema_version = 1\ndepot_id = {depot}\ngid = "{manifest}"\nnonce = "{uuid.uuid4().hex}"\n'.encode())
