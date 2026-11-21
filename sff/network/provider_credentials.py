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
    "luatools": {"manifest_bytes": True, "credential": False},
    "hubcap": {"manifest_bytes": True, "credential": True},
    "ryuu": {"manifest_bytes": True, "credential": True, "bundle": True},
    "depotbox": {"manifest_bytes": False, "credential": True,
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
    settings = dict(document.get("manifest_update", {}))
    settings.update(changes)
    section = "[manifest_update]\n" + "\n".join(
        f"{json.dumps(key)} = {_toml_value(value)}" for key, value in settings.items()
    ) + "\n"
    heading = re.search(r"(?m)^\s*\[manifest_update\]\s*(?:#[^\n]*)?\n", text)
    if heading:
        following = re.search(r"(?m)^\s*\[", text[heading.end():])
        end = heading.end() + following.start() if following else len(text)
        result = text[:heading.start()] + section + "\n" + text[end:]
    elif "manifest_update" in document:
        raise ValueError("Use a [manifest_update] table for managed configuration")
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
        "ryuu_reseller_key": Settings.RYUU_KEY,
        "depotbox_api_key": Settings.DEPOTBOX_KEY,
    }
    values = {}
    for name, setting in mapping.items():
        value = get_setting(setting) or ""
        if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 or ord(c) >= 127 for c in value):
            raise ValueError(f"Invalid credential format for {name}")
        values[name] = value
    return values


def export_credentials(root: Path, values=None):
    if sys.platform != "win32":
        return False
    import win32crypt
    values = _keys() if values is None else values
    if set(values) - {"hubcap_api_key", "ryuu_premium_key", "ryuu_reseller_key", "depotbox_api_key"}:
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
            key_type = get_setting(Settings.MANIFEST_RYUU_CREDENTIAL_TYPE)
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
                    raise ValueError("Manifest sources must be unique names from luatools, hubcap, ryuu, depotbox")
                changes["sources"] = selected
            if key_type is not None:
                if key_type not in ("premium", "reseller"):
                    raise ValueError("Ryuu credential type must be premium or reseller")
                changes["ryuu_credential_type"] = key_type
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
    relevant = {Settings.HUBCAP_KEY, Settings.RYUU_KEY, Settings.RYUU_API_KEY, Settings.DEPOTBOX_KEY,
                Settings.STEAM_PATH, Settings.MANIFEST_UPDATE_ENABLED, Settings.MANIFEST_UPDATE_SOURCES,
                Settings.MANIFEST_RYUU_CREDENTIAL_TYPE}
    if key in relevant:
        sync_runtime_configuration()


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
                        "sources": config.get("sources", ["luatools", "hubcap", "ryuu"]),
                        "ryuu_credential_type": config.get("ryuu_credential_type", "premium")}
    status["credentials"] = {
        "hubcap": bool(get_setting(Settings.HUBCAP_KEY)),
        "ryuu_premium": bool(get_setting(Settings.RYUU_API_KEY)),
        "ryuu_reseller": bool(get_setting(Settings.RYUU_KEY)),
        "depotbox": bool(get_setting(Settings.DEPOTBOX_KEY)),
    }
    return status


def save_runtime_settings(root, enabled, sources, key_type):
    from sff.core.storage.settings import set_setting
    from sff.core.structs import Settings
    if not isinstance(enabled, bool) or not isinstance(sources, list) or len(sources) > 4:
        raise ValueError("Invalid runtime manifest settings")
    if len(sources) != len(set(sources)) or any(s not in CAPABILITIES for s in sources):
        raise ValueError("Choose each manifest source at most once")
    if "depotbox" in sources:
        raise ValueError(CAPABILITIES["depotbox"]["reason"])
    if enabled and not sources:
        raise ValueError("Choose at least one manifest source")
    if key_type not in ("premium", "reseller"):
        raise ValueError("Choose premium or reseller for Ryuu")
    # Disable first when requested; enable only after credential publication.
    if not enabled:
        set_setting(Settings.MANIFEST_UPDATE_ENABLED, False)
    export_credentials(Path(root))
    set_setting(Settings.MANIFEST_UPDATE_SOURCES, ",".join(sources))
    set_setting(Settings.MANIFEST_RYUU_CREDENTIAL_TYPE, key_type)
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
