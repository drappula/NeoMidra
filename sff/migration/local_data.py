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

"""Selective copy of user data from an old SteaMidra install."""

import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

LOCAL_ALLOWLIST = (
    "settings.bin",
    ".sff_encryption_key",
    "gdrive_token.json",
    "gdrive_client.json",
    "download_history.json",
    "download_queue.json",
    "download_queue_paused",
    "acf_pending_queue.json",
    "save_backups",
    "_internal/sff/lua/fallback_depotkeys.json",
    "_internal/sff/lua/fallback_depotkeys.json.gz",
    "image_cache",
    "api_cache.json",
    "all_games.txt",
    "provider_cache",
    "store_metadata",
    "fix_game_cache",
    "icons",
    "webui_custom",
    "sac_config",
    "sac_runtime",
    "manifests",
    "saved_lua",
    "cache",
    ".bulk_import_drop",
    "flat_file_repair_last_check",
    "debug.log",
    "crash.log",
    "lumacore_diag.txt",
)

NEVER_COPY = (
    "SteaMidra_GUI.exe",
    "NeoMidra_GUI.exe",
    "Uninstall.exe",
    "SteaMidra.ico",
    "third_party",
)

settings_pair_ids = frozenset({"settings.bin", ".sff_encryption_key"})


def copy_local_item(source: Path, destination: Path, *, replace: bool) -> tuple[bool, str]:
    """Copy one allowlisted file or directory tree. Never overwrites unless asked."""
    if not source.exists():
        return False, f"missing source: {source.name}"
    if destination.exists() and not replace:
        return False, f"{destination.name} already exists"
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            if destination.exists():
                staging = destination.with_name(destination.name + ".migration-tmp")
                if staging.exists():
                    shutil.rmtree(staging)
                shutil.copytree(source, staging)
                shutil.rmtree(destination)
                staging.rename(destination)
            else:
                shutil.copytree(source, destination)
        else:
            shutil.copy2(source, destination)
    except OSError as exc:
        logger.warning("Could not migrate %s: %s", source.name, exc)
        return False, f"copy failed: {exc}"
    logger.info("Migrated %s -> %s", source, destination)
    return True, f"copied {destination.name}"
